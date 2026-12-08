#!/usr/bin/env python3
"""
Plot progression of periodic spectra saved as csv/spectrum_{i}.csv.

Inputs
------
Directory of CSV files produced by the periodic running-average exporter:
  csv/spectrum_0.csv, csv/spectrum_1.csv, ...
Each CSV has a commented header (lines starting with '#') including:
  # timestamp=2025-09-30T18:24:58.452421
  # columns=pixel,wavelength_nm,intensity_raw,intensity_corrected,intensity_norm
  # calibration_degree=1, rms_nm=n/a
  # calibration_coeffs_highest_first=[a, b]
Data columns (comma-separated):
  pixel, wavelength_nm, intensity_raw, intensity_corrected, intensity_norm

Outputs
-------
PNG plots saved to <csv_dir>/plots/ by default:
  - spectrum_surface.png   (3D surface)
  - spectrum_heatmap.png   (2D heatmap)
  - spectrum_waterfall.png (stacked lines)

Usage
-----
python plot_spectra_progression.py \
    --csv_dir csv \
    --pattern "spectrum_*.csv" \
    --plots all \
    --wl_points 1024 \
    --percentile_clip 1 99 \
    --flip_spectrum \
    --use_fixed_calibration

Notes
-----
- If wavelength_nm in files is NaN, the script will try to compute it from header
  calibration_coeffs_highest_first (e.g., linear mapping). If still unavailable,
  it falls back to pixel indices.
- Files are ordered by numeric index extracted from their names (spectrum_{i}.csv).
  If no index is found, they are ordered by modification time.
"""

import argparse
import ast
import glob
import os
import re
from datetime import datetime
from pathlib import Path

import numpy as np
import matplotlib
matplotlib.use("Agg")  # Safe for headless; remove if you want interactive windows
import matplotlib.pyplot as plt
from matplotlib import cm
from matplotlib.ticker import MaxNLocator

# Fixed calibration mapping
FIXED_CALIBRATION_POINTS = [(123.4, 435.833), (256.7, 546.074), (345.2, 611.650)]
FIXED_CALIBRATION_COEFFS = np.polyfit(*zip(*FIXED_CALIBRATION_POINTS), deg=2)

def ensure_wavelength(series, use_fixed_calibration=False, flip_spectrum=False):
    pixel = series["pixel"]
    wl = series["wavelength_nm"]
    coeffs = series["coeffs"]

    if use_fixed_calibration:
        wl = np.polyval(FIXED_CALIBRATION_COEFFS, pixel.astype(float))
    elif wl.size and np.isfinite(wl).any():
        if np.isfinite(wl).sum() < wl.size and coeffs is not None and pixel.size == wl.size:
            wl_filled = wl.copy()
            missing = ~np.isfinite(wl_filled)
            wl_filled[missing] = np.polyval(coeffs, pixel[missing].astype(float))
            wl = wl_filled
    elif coeffs is not None and pixel.size > 0:
        wl = np.polyval(coeffs, pixel.astype(float))
    else:
        wl = pixel.astype(float)

    if flip_spectrum:
        wl = wl[::-1]
        series["intensity_norm"] = series["intensity_norm"][::-1]

    return wl, False
def parse_header_and_data(path):
    """
    Parse one spectrum CSV.
    Returns:
        dict with keys:
          - path: Path
          - timestamp: datetime or None
          - coeffs: np.ndarray or None  (highest power first)
          - wavelength_nm: np.ndarray (float)  -- may contain NaN
          - pixel: np.ndarray (int)
          - intensity_norm: np.ndarray (float)
    """
    timestamp = None
    coeffs = None

    header_lines = []
    data_lines = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.lstrip().startswith("#"):
                header_lines.append(line.strip())
            else:
                data_lines.append(line)

    # Parse timestamp
    for hl in header_lines:
        m = re.search(r"\btimestamp\s*=\s*([0-9T:\.\-]+)", hl)
        if m:
            tstr = m.group(1)
            try:
                timestamp = datetime.fromisoformat(tstr)
            except Exception:
                timestamp = None

    # Parse calibration coeffs (highest power first)
    for hl in header_lines:
        m = re.search(r"calibration_coeffs_highest_first\s*=\s*(\[.*\])", hl)
        if m:
            try:
                coeff_list = ast.literal_eval(m.group(1))
                coeffs = np.array([float(x) for x in coeff_list], dtype=float)
            except Exception:
                coeffs = None
            break

    # Load numeric columns (ignore commented lines)
    pixel = []
    wl = []
    i_norm = []
    for ln in data_lines:
        ln = ln.strip()
        if not ln:
            continue
        parts = ln.split(",")
        if len(parts) < 5:
            continue
        try:
            p = int(parts[0])
            w = float(parts[1]) if parts[1].lower() != "nan" else np.nan
            n = float(parts[4]) if parts[4].lower() != "nan" else np.nan
        except Exception:
            continue
        pixel.append(p)
        wl.append(w)
        i_norm.append(n)

    pixel = np.array(pixel, dtype=int) if pixel else np.array([], dtype=int)
    wl = np.array(wl, dtype=float) if wl else np.array([], dtype=float)
    i_norm = np.array(i_norm, dtype=float) if i_norm else np.array([], dtype=float)

    return {
        "path": Path(path),
        "timestamp": timestamp,
        "coeffs": coeffs,
        "pixel": pixel,
        "wavelength_nm": wl,
        "intensity_norm": i_norm,
    }
def build_uniform_grid(series_list, wl_points=1024):
    """
    Build a uniform wavelength grid and resample all intensity curves onto it.
    Returns:
        wl_grid: (P,)
        times_min: (N,) minutes from first timestamp (or index if no timestamps)
        Z: (N, P) intensity matrix
        meta: dict with helpful info
    """
    wl_all_min = []
    wl_all_max = []
    for s in series_list:
        wl, _ = ensure_wavelength(s, use_fixed_calibration=args.use_fixed_calibration, flip_spectrum=args.flip_spectrum)
        s["wl_final"] = wl
        if wl.size:
            wl_all_min.append(np.nanmin(wl))
            wl_all_max.append(np.nanmax(wl))
    if not wl_all_min or not wl_all_max:
        raise ValueError("No wavelength data found in any file.")

    wl_min = float(np.nanmin(wl_all_min))
    wl_max = float(np.nanmax(wl_all_max))
    if not np.isfinite(wl_min) or not np.isfinite(wl_max) or wl_max == wl_min:
        raise ValueError("Invalid wavelength range computed.")

    wl_grid = np.linspace(wl_min, wl_max, int(wl_points))

    timestamps = [s["timestamp"] for s in series_list]
    if all(t is not None for t in timestamps):
        t0 = timestamps[0]
        times_min = np.array([(t - t0).total_seconds() / 60.0 for t in timestamps], dtype=float)
    else:
        times_min = np.arange(len(series_list), dtype=float)

    Z = np.full((len(series_list), wl_grid.size), np.nan, dtype=float)
    for i, s in enumerate(series_list):
        wl = s["wl_final"]
        y = s["intensity_norm"].astype(float)
        if wl.size == 0 or y.size == 0 or wl.size != y.size:
            continue
        order = np.argsort(wl)
        wl_sorted = wl[order]
        y_sorted = y[order]
        mask = np.isfinite(wl_sorted) & np.isfinite(y_sorted)
        if mask.sum() < 2:
            continue
        wl_sorted = wl_sorted[mask]
        y_sorted = y_sorted[mask]
        z = np.interp(wl_grid, wl_sorted, y_sorted, left=np.nan, right=np.nan)
        Z[i, :] = z

    meta = {
        "wl_min": wl_min,
        "wl_max": wl_max,
        "n_series": len(series_list),
        "have_timestamps": all(t is not None for t in timestamps),
    }
    return wl_grid, times_min, Z, meta


def robust_vmin_vmax(Z, p_lo=1, p_hi=99):
    """Compute robust color scale limits from percentiles, ignoring NaN."""
    finite_vals = Z[np.isfinite(Z)]
    if finite_vals.size == 0:
        return 0.0, 1.0
    vmin = np.percentile(finite_vals, p_lo)
    vmax = np.percentile(finite_vals, p_hi)
    if not np.isfinite(vmin) or not np.isfinite(vmax) or vmax <= vmin:
        return float(np.nanmin(finite_vals)), float(np.nanmax(finite_vals))
    return float(vmin), float(vmax)


def plot_surface(wl_grid, times_min, Z, out_path, title="Spectrum progression (surface)"):
    from mpl_toolkits.mplot3d import Axes3D  # noqa: F401
    X, Y = np.meshgrid(wl_grid, times_min)
    Z_plot = np.nan_to_num(Z, nan=np.nanmin(Z[np.isfinite(Z)]) if np.isfinite(Z).any() else 0.0)
    fig = plt.figure(figsize=(12, 7))
    ax = fig.add_subplot(111, projection="3d")
    rstride = max(1, Z_plot.shape[0] // 100)
    cstride = max(1, Z_plot.shape[1] // 200)
    surf = ax.plot_surface(X, Y, Z_plot, cmap=cm.viridis, rstride=rstride, cstride=cstride,
                           linewidth=0, antialiased=True)
    ax.set_xlabel("Wavelength (nm)")
    ax.set_ylabel("Time (min)")
    ax.set_zlabel("Intensity (norm)")
    ax.set_title(title)
    fig.colorbar(surf, shrink=0.6, aspect=15, pad=0.1, label="Intensity (norm)")
    ax.view_init(elev=30, azim=-60)
    plt.tight_layout()
    fig.savefig(out_path, dpi=200)
    plt.close(fig)


def plot_heatmap(wl_grid, times_min, Z, out_path, title="Spectrum progression (heatmap)", vmin=None, vmax=None):
    fig, ax = plt.subplots(figsize=(12, 6))
    if vmin is None or vmax is None:
        vmin, vmax = robust_vmin_vmax(Z)
    im = ax.imshow(
        Z,
        origin="lower",
        aspect="auto",
        extent=[wl_grid[0], wl_grid[-1], times_min[0], times_min[-1]],
        cmap="viridis",
        vmin=vmin,
        vmax=vmax,
        interpolation="nearest",
    )
    ax.set_xlabel("Wavelength (nm)")
    ax.set_ylabel("Time (min)")
    ax.set_title(title)
    cbar = fig.colorbar(im, ax=ax)
    cbar.set_label("Intensity (norm)")
    ax.xaxis.set_major_locator(MaxNLocator(nbins=8))
    ax.yaxis.set_major_locator(MaxNLocator(nbins=8))
    plt.tight_layout()
    fig.savefig(out_path, dpi=200)
    plt.close(fig)


def plot_waterfall(wl_grid, times_min, Z, out_path, title="Spectrum progression (waterfall)"):
    """Stacked 2D lines with vertical offset; missing values are skipped."""
    fig, ax = plt.subplots(figsize=(12, 7))
    vmin, vmax = robust_vmin_vmax(Z)
    amp = (vmax - vmin) if np.isfinite(vmax - vmin) and (vmax - vmin) > 0 else 1.0
    offset = amp * 0.8
    n = Z.shape[0]
    for i in range(n):
        z = Z[i, :]
        mask = np.isfinite(z)
        if mask.sum() < 2:
            continue
        y_offset = i * offset
        ax.plot(wl_grid[mask], z[mask] + y_offset, lw=1)
    ax.set_xlabel("Wavelength (nm)")
    ax.set_ylabel("Offset (∝ time)")
    ax.set_title(title)
    plt.tight_layout()
    fig.savefig(out_path, dpi=200)
    plt.close(fig)
