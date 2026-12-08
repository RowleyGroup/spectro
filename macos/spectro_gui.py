#!/usr/bin/env python3
"""
Spectro Demo — live spectrometer GUI for demonstrating blackbody radiation.

Point a USB (webcam-type) spectrometer at different light bulbs and watch:
  * the live spectrum, filled with the colours of the rainbow,
  * a best-fit Planck (blackbody) curve and its temperature,
  * a verdict on whether the light is thermal (incandescent / halogen) or
    line / band emission (fluorescent / LED),
  * Wien's peak wavelength and how much of the radiated power is visible.

Saved spectra can be overlaid for side-by-side comparison, and exported as
CSV files compatible with plot_progression3.py.

Run:   python spectro_gui.py
Keys:  L lesson mode (Enter reveal, ←/→ steps) · Space freeze
       1-4 save as Incandescent/Halogen/LED/Fluorescent
       B auto-fit · I show infrared · D dark frame · S save CSV
       E auto-set exposure (Ubuntu) · F full screen · H hide control panel
       Ctrl (Cmd on a Mac) +/- text size
"""

import json
import sys
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import numpy as np
import cv2
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

import camera  # platform-specific: camera.py differs between the macos and ubuntu folders
from camera import CameraSource

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "spectro_config.json"
CSV_DIR = APP_DIR / "csv"

# The Little Garden Spectrometer (Theremino-style, AliExpress) is a UVC camera with a
# 1920×1080 monochrome sensor covering roughly 340–1050 nm. The starting calibration was
# measured with a CFL on the unit this app was tested with: the spectrum runs right to
# left (blue at high pixel numbers) at 0.52 nm per pixel. Units differ (Gough Lui's ran
# the other way), so run Auto-calibrate with the supplied CFL.
DEFAULT_CAL_POINTS = [[1511.5, 435.833], [1413.1, 487.7], [1299.6, 546.074], [1241.1, 576.96], [1175.8, 611.65]]  # CFL, 29 Oct 2026
DEFAULT_CAL_WIDTH = 1920
# Fixed calibration from plot_progression3.py
SCRIPT_CAL_POINTS = [[123.4, 435.833], [256.7, 546.074], [345.2, 611.650]]
VIEW_MIN, VIEW_MAX = 340.0, 1050.0
NM_PER_PIXEL_1920 = 0.523  # grating dispersion at full width (measured with a CFL)
SATURATION = 250  # pixel value treated as clipped

DEFAULT_CONFIG = {
    "source": "",
    "resolution": "1920x1080",
    "format": camera.FORMATS[0] if camera.FORMATS else "",
    "exposure": None,  # camera units (0.1 ms on Linux); None = camera auto-exposure
    "cal_points": DEFAULT_CAL_POINTS,
    "cal_width": DEFAULT_CAL_WIDTH,
    "flip": False,
    "roi_center": 0.5,
    "roi_height": 0.06,
    "average": 5,
    # Fit only where this spectrometer is trustworthy: below ~450 nm the reference lamp
    # gives little signal, and beyond ~800 nm second-order light (λ/2 from the blue)
    # adds a false excess. On the tested unit this range also fits best.
    "fit_min": 450.0,
    "fit_max": 800.0,
    "ref_temp": 2700.0,
    "response": None,  # {"wl": [...], "r": [...], "temp": T}
    "sim_lamp": "Incandescent (2700 K)",
    "ui_scale": 1.0,
    "wavenumber": True,  # x-axis in cm⁻¹ instead of nm
}

# Bright lines of a tri-phosphor fluorescent lamp, used for wavelength calibration
KNOWN_LINES = [
    ("Hg 404.7 nm  (violet, faint)", 404.656),
    ("Hg 435.8 nm  (blue)", 435.833),
    ("Tb 487.7 nm  (cyan)", 487.7),
    ("Hg 546.1 nm  (green, bright)", 546.074),
    ("Hg 577.0 nm  (yellow pair, left)", 576.96),
    ("Hg 579.1 nm  (yellow pair, right)", 579.07),
    ("Eu 611.6 nm  (red, bright)", 611.65),
    ("Ar 763.5 nm  (near-IR, faint)", 763.51),
    ("Ar 811.5 nm  (near-IR, faint)", 811.53),
]

REF_COLORS = {
    "Incandescent": "#ff9f43",
    "Halogen": "#ffe066",
    "LED": "#4fc3f7",
    "Fluorescent": "#c39bff",
}
EXTRA_COLORS = ["#7bed9f", "#ff6b81", "#eccc68", "#70a1ff", "#ffffff"]
LESSON_COLORS = {"Dimmed": "#e8590c", "Sunlight": "#fffbe6",
                 "UV torch": "#b197fc", "IR torch": "#c92a2a"}

# Lines that show up in fluorescent lamps, for labelling peaks on the plot
EMISSION_LINES = [
    (404.7, "mercury"), (435.8, "mercury"), (487.7, "terbium"), (546.1, "mercury"),
    (578.0, "mercury"), (587.6, "europium"), (611.6, "europium"), (631.0, "europium"),
    (365.0, "mercury (UV)"), (707.0, "europium"), (750.4, "argon"), (763.5, "argon"),
    (801.5, "argon"), (811.5, "argon"), (826.5, "argon"), (842.5, "argon"), (852.1, "argon"),
    (866.8, "argon"), (912.3, "argon"), (1014.0, "mercury"),
    # a grating also sends light to twice its wavelength ("second order")
    (871.7, "2nd-order ghost\nof 436 nm"), (975.0, "2nd-order ghost\nof 488 nm"),
]

# Lesson mode: one entry per step. "capture" steps hide the answer until revealed.
LESSON = [
    dict(title="Every hot thing glows",
         manual=True, ir=True, family=True, T=3000,
         do="No bulb needed yet. Drag the temperature slider below.",
         ask="A candle flame is about 1900 K and the Sun about 5800 K. "
             "Where does each one's curve peak? Which looks bluer?",
         notice="<b>Planck's law:</b> the light from a hot object depends <b>only on its "
                "temperature</b>, not on what it is made of. Hotter means much brighter, and "
                "the peak moves to shorter, bluer wavelengths (<b>Wien's law</b>: "
                "λ<sub>peak</sub> = 2.9 mm·K ÷ T). You glow too, at about 10 µm in the infrared."),
    dict(title="Incandescent bulb", capture="Incandescent",
         do="Point the spectrometer at the ordinary incandescent bulb.",
         ask="Is this light coming from something hot? "
             "Guess the filament's temperature.",
         notice="A smooth, unbroken rainbow that matches Planck's curve, so this is "
                "<b>thermal light</b>. The tungsten filament is about 2700 K. Our spectrometer "
                "sees past red into the <b>infrared</b> (to about 1000 nm), and the curve is still "
                "climbing there. Press <b>I</b> to see the peak near 1070 nm: most of the energy "
                "comes out as heat, not light."),
    dict(title="Halogen bulb", capture="Halogen",
         do="Now point at the halogen bulb.",
         ask="Halogen light looks whiter. Is the filament hotter or cooler?",
         notice="<b>Hotter</b>, about 3000 K or more. The curve tilts more towards blue and "
                "the peak moves left. The halogen gas lets the filament run hotter without "
                "burning out quickly."),
    dict(title="Dim it down", capture="Dimmed", optional=True,
         do="Put the incandescent bulb on a dimmer and turn it down. "
            "Watch the temperature history at the bottom. (Skip with → if you have no dimmer.)",
         ask="What happens to the temperature, the colour and the peak?",
         notice="Less current means a <b>cooler</b> filament, so the light is redder and "
                "the peak moves further into the infrared. Even less of the energy is "
                "visible light. Same physics, different temperature."),
    dict(title="Fluorescent lamp", capture="Fluorescent",
         do="Point at the fluorescent tube or CFL.",
         ask="Will this match a blackbody curve?",
         notice="<b>No.</b> We see sharp spikes, not a smooth curve. Excited "
                "<b>mercury atoms</b> give off only specific wavelengths (see the 577/579 nm "
                "pair), and phosphors "
                "containing <b>europium</b> and <b>terbium</b> turn mercury's UV into a few "
                "chosen colours. Every element has its own fingerprint of lines: quantum "
                "physics, not heat."),
    dict(title="White LED", capture="LED",
         do="Point at the white LED bulb. For a bare LED or a torch, put the "
            "diffuser paper over the slit so it doesn't saturate.",
         ask="LED boxes say \"2700 K warm white\" or \"6500 K daylight\". "
             "Is the LED really that hot?",
         notice="<b>No.</b> A narrow <b>blue</b> peak from the LED chip plus a broad "
                "<b>yellow</b> hump from a phosphor coating that absorbs some of the blue. "
                "Together they look white. The \"K\" on the box only says which blackbody "
                "it looks like (its <i>correlated colour temperature</i>, shown in the readout). "
                "There's almost no real infrared: the LED itself is cool to the touch. "
                "(A bump near 900 nm is a <i>second-order ghost</i> of the blue peak: the "
                "grating also sends some 450 nm light to 2 × 450 = 900 nm.)"),
    dict(title="Ultraviolet torch", capture="UV torch", optional=True,
         do="Shine the UV torch at the paper over the slit. Never look into it. "
            "(Skip with → if you have no UV torch.)",
         ask="It looks dim violet to us. Is it really dim? Where is its light?",
         notice="A narrow peak past the violet end of the rainbow, around 365–395 nm: "
                "<b>ultraviolet</b>. Our eyes barely respond there, so the torch looks dim "
                "even though it's bright. The smaller bump at twice the wavelength (about "
                "740 nm) is a <i>second-order ghost</i> from the grating, not real red light. "
                "Shine the torch on a white T-shirt or a banknote: the blue or green glow is "
                "<b>fluorescence</b>, UV turned into visible light, the same trick the "
                "phosphors in the fluorescent lamp and the LED use."),
    dict(title="Infrared torch", capture="IR torch", optional=True,
         do="Shine the infrared torch at the slit. (Skip with → if you have none.)",
         ask="Is it even on? We see nothing, or at most a faint red glow.",
         notice="A strong peak at about 850 or 940 nm: <b>near-infrared</b>. It's "
                "invisible to us, but the camera's silicon sensor sees it, just as a phone "
                "camera sees a TV remote flash. Most of an incandescent bulb's output is "
                "this same kind of light, plus longer-wavelength infrared we can't measure "
                "here: heat. (This spectrometer is less accurate past about 930 nm.)"),
    dict(title="Summary", summary=True,
         do="Compare everything we measured.",
         ask="Which bulbs make light from heat? Which waste the most energy?",
         notice="<b>Thermal light</b> (incandescent, halogen, the Sun) is smooth and set by "
                "temperature alone, and mostly infrared at bulb temperatures. "
                "<b>Non-thermal light</b> (fluorescent, LED) comes from specific atomic and "
                "electronic transitions, which can put the energy into visible wavelengths "
                "instead of heat. That's why they're so much more efficient."),
]

VIS_MIN, VIS_MAX = 380.0, 750.0
# Wien's law per unit wavenumber: the peak of B_ν̃(T) is at 1.96 cm⁻¹ per kelvin
# (λ = 5.10 mm·K / T), not at the per-wavelength peak (2.90 mm·K / T).
WN_PEAK = 1.96099


# --------------------------------------------------------------------------
# Physics
# --------------------------------------------------------------------------
H = 6.62607015e-34
C = 2.99792458e8
KB = 1.380649e-23
WIEN_B = 2.897771955e-3  # m·K


def planck(wl_nm, T):
    """Spectral radiance B_λ(T) in W·sr⁻¹·m⁻³."""
    lam = np.asarray(wl_nm, dtype=float) * 1e-9
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        return (2 * H * C**2 / lam**5) / np.expm1(H * C / (lam * KB * T))


def wien_peak_nm(T):
    return WIEN_B / T * 1e9


def visible_fraction(T):
    """Fraction of a blackbody's radiated power that falls in 380–750 nm."""
    total = 2 * np.pi**4 * KB**4 * T**4 / (15 * H**3 * C**2)  # ∫B_λ dλ
    wl = np.linspace(VIS_MIN, VIS_MAX, 400)
    vis = np.sum(planck(wl, T)) * (wl[1] - wl[0]) * 1e-9
    return float(vis / total)


def energy_split(T):
    """Fractions of a blackbody's power in (UV < 380 nm, visible, infrared > 750 nm)."""
    total = 2 * np.pi**4 * KB**4 * T**4 / (15 * H**3 * C**2)
    wl = np.linspace(10, VIS_MIN, 800)
    uv = np.sum(planck(wl, T)) * (wl[1] - wl[0]) * 1e-9 / total
    vis = visible_fraction(T)
    return float(uv), float(vis), float(max(0.0, 1 - uv - vis))


def colour_name(wl):
    for limit, name in ((VIS_MIN, "ultraviolet (invisible)"), (450, "violet"), (485, "blue"),
                        (500, "cyan"), (565, "green"), (590, "yellow"), (625, "orange"),
                        (VIS_MAX, "red")):
        if wl < limit:
            return name
    return "infrared (invisible)"


def _local_peaks(s, half_win, prom_win, min_prom):
    """Local maxima of s whose prominence over ±prom_win samples exceeds min_prom."""
    n = len(s)
    if n < 3:
        return []
    swv = np.lib.stride_tricks.sliding_window_view
    wmax = swv(np.pad(s, half_win, mode="edge"), 2 * half_win + 1).max(axis=1)
    mins = swv(np.pad(s, prom_win, mode="edge"), prom_win + 1).min(axis=1)
    left, right = mins[:n], mins[prom_win:prom_win + n]
    cand = np.nonzero((s >= wmax) & (s - np.maximum(left, right) >= min_prom))[0]
    out = []
    for i in cand:
        if 0 < i < n - 1 and (not out or i - out[-1] > half_win):
            out.append(int(i))
    return out


def find_features(wl, y):
    """Find and name emission lines and bands in a normalised non-thermal spectrum.

    Returns a list of (wavelength, height, label).
    """
    ok = np.isfinite(wl) & np.isfinite(y)
    w, s = wl[ok], y[ok]
    if w.size < 20:
        return []
    order = np.argsort(w)
    w, s = w[order], s[order]
    step = max(np.median(np.diff(w)), 1e-3)
    px = lambda nm: max(2, int(round(nm / step)))

    def fwhm(i):
        half = s[i] / 2
        l, r = i, i
        while l > 0 and s[l] > half:
            l -= 1
        while r < len(s) - 1 and s[r] > half:
            r += 1
        return w[r] - w[l]

    out = []
    s3 = np.convolve(s, np.ones(3) / 3, mode="same")
    for i in _local_peaks(s3, px(4), px(15), 0.08):
        if s[i] < 0.12 or fwhm(i) >= 12:
            continue
        x = w[i]
        nm, name = min(EMISSION_LINES, key=lambda e: abs(e[0] - x))
        if abs(nm - x) < 6:
            label = f"{x:.0f} nm\n{name}"
        elif x < 400:
            label = f"{x:.0f} nm\nUV LED"
        elif x > 760:
            label = f"{x:.0f} nm\ninfrared LED\n(invisible)"
        else:
            label = f"{x:.0f} nm\nline"
        out.append((x, s[i], label))

    k = px(15)
    sb = np.convolve(s, np.ones(k) / k, mode="same")
    for i in _local_peaks(sb, px(30), px(80), 0.1):
        x = w[i]
        if sb[i] < 0.15 or any(abs(x - o[0]) < 15 for o in out):
            continue
        width = fwhm(i)
        if width < 45 and 420 <= x <= 485:
            label = "blue LED\nchip"
        elif width >= 45 and 500 <= x <= 650:
            label = "yellow\nphosphor"
        elif x < 410:
            label = f"{x:.0f} nm\nUV LED"
        elif x > 760 and width < 90:
            label = f"{x:.0f} nm\ninfrared LED\n(invisible)"
        else:
            label = "broad band"
        out.append((x, float(sb[i]), label))
    # A grating also sends light of wavelength λ to 2λ. Name features that sit at
    # twice the wavelength of a stronger feature, so nobody mistakes them for infrared.
    for k, (x, h, label) in enumerate(out):
        src = [o for o in out if abs(2 * o[0] - x) < 12 and o[1] > h]
        if x > 680 and src:
            out[k] = (x, h, f"{x:.0f} nm: 2nd-order\nghost of {src[0][0]:.0f} nm")
    out.sort(key=lambda o: -o[1])
    kept = []
    for o in out:  # tallest first; drop labels that would sit on top of another
        if all(abs(o[0] - k[0]) > 14 for k in kept):
            kept.append(o)
    return kept[:8]


def _font(px, bold=False):
    f = QtGui.QFont()
    f.setPixelSize(max(6, int(round(px))))
    f.setBold(bold)
    return f


def fit_blackbody(wl, y, wl_min, wl_max):
    """Least-squares fit of A·B_λ(T) to y over [wl_min, wl_max].

    Returns dict(T, A, r2) or None. The amplitude is solved in closed form for
    each T, so only T needs searching (coarse grid, then golden section).
    """
    m = np.isfinite(wl) & np.isfinite(y) & (wl >= wl_min) & (wl <= wl_max)
    if m.sum() < 10:
        return None
    w, s = wl[m], y[m]
    if np.max(s) <= 0:
        return None

    def sse(T):
        b = planck(w, T)
        bb = b @ b
        if not np.isfinite(bb) or bb <= 0:
            return np.inf, 0.0
        a = (s @ b) / bb
        r = s - a * b
        return r @ r, a

    Ts = np.geomspace(800, 25000, 160)
    errs = np.array([sse(T)[0] for T in Ts])
    i = int(np.argmin(errs))
    lo, hi = Ts[max(i - 1, 0)], Ts[min(i + 1, len(Ts) - 1)]
    g = (np.sqrt(5) - 1) / 2
    x1, x2 = hi - g * (hi - lo), lo + g * (hi - lo)
    f1, f2 = sse(x1)[0], sse(x2)[0]
    for _ in range(40):
        if f1 < f2:
            hi, x2, f2 = x2, x1, f1
            x1 = hi - g * (hi - lo)
            f1 = sse(x1)[0]
        else:
            lo, x1, f1 = x1, x2, f2
            x2 = lo + g * (hi - lo)
            f2 = sse(x2)[0]
    T = (lo + hi) / 2
    err, a = sse(T)
    sst = np.sum((s - s.mean()) ** 2)
    r2 = 1 - err / sst if sst > 0 else 0.0
    return {"T": float(T), "A": float(a), "r2": float(r2), "at_limit": i in (0, len(Ts) - 1)}


def amplitude_for(wl, y, T, wl_min, wl_max):
    m = np.isfinite(wl) & np.isfinite(y) & (wl >= wl_min) & (wl <= wl_max)
    if m.sum() < 3:
        return 1.0 / max(planck(wien_peak_nm(T), T), 1e-30)
    b = planck(wl[m], T)
    return float((y[m] @ b) / (b @ b))


def wavelength_to_rgb(wl):
    """Approximate visible colour of a wavelength (Bruton), RGB 0..1."""
    wl = float(wl)
    if 380 <= wl < 440:
        r, g, b = -(wl - 440) / 60, 0.0, 1.0
    elif 440 <= wl < 490:
        r, g, b = 0.0, (wl - 440) / 50, 1.0
    elif 490 <= wl < 510:
        r, g, b = 0.0, 1.0, -(wl - 510) / 20
    elif 510 <= wl < 580:
        r, g, b = (wl - 510) / 70, 1.0, 0.0
    elif 580 <= wl < 645:
        r, g, b = 1.0, -(wl - 645) / 65, 0.0
    elif 645 <= wl <= 780:
        r, g, b = 1.0, 0.0, 0.0
    else:
        r, g, b = 0.0, 0.0, 0.0
    if 380 <= wl < 420:
        f = 0.3 + 0.7 * (wl - 380) / 40
    elif 700 < wl <= 780:
        f = 0.3 + 0.7 * (780 - wl) / 80
    elif 420 <= wl <= 700:
        f = 1.0
    else:
        f = 0.0
    return r * f, g * f, b * f


def _lobe(x, mu, s1, s2):
    t = (x - mu) / np.where(x < mu, s1, s2)
    return np.exp(-0.5 * t * t)


_CMF_WL = np.arange(380.0, 781.0, 2.0)
_CMF = np.array([
    1.056 * _lobe(_CMF_WL, 599.8, 37.9, 31.0) + 0.362 * _lobe(_CMF_WL, 442.0, 16.0, 26.7)
    - 0.065 * _lobe(_CMF_WL, 501.1, 20.4, 26.2),
    0.821 * _lobe(_CMF_WL, 568.8, 46.9, 40.5) + 0.286 * _lobe(_CMF_WL, 530.9, 16.3, 31.1),
    1.217 * _lobe(_CMF_WL, 437.0, 11.8, 36.0) + 0.681 * _lobe(_CMF_WL, 459.0, 26.0, 13.8),
])  # CIE 1931 colour matching functions (Wyman et al. analytic fit)


def spectrum_xyz(wl, s):
    """CIE XYZ of a spectrum, or None if it doesn't cover the visible range."""
    wl, s = np.asarray(wl, float), np.asarray(s, float)
    ok = np.isfinite(wl) & np.isfinite(s)
    if ok.sum() < 10:
        return None
    order = np.argsort(wl[ok])
    y = np.interp(_CMF_WL, wl[ok][order], s[ok][order], left=np.nan, right=np.nan)
    if np.isnan(y).mean() > 0.25:
        return None
    return _CMF @ np.clip(np.nan_to_num(y), 0, None)


def xyz_to_qcolor(xyz):
    rgb = np.array([[3.2406, -1.5372, -0.4986],
                    [-0.9689, 1.8758, 0.0415],
                    [0.0557, -0.2040, 1.0570]]) @ xyz
    rgb = np.clip(rgb, 0, None)
    rgb = rgb / max(rgb.max(), 1e-30)
    rgb = np.where(rgb <= 0.0031308, 12.92 * rgb, 1.055 * rgb ** (1 / 2.4) - 0.055)
    r, g, b = (np.clip(rgb, 0, 1) * 255).astype(int)
    return QtGui.QColor(int(r), int(g), int(b))


def blackbody_srgb(T):
    """Colour of a blackbody at temperature T as an sRGB QColor."""
    return xyz_to_qcolor(spectrum_xyz(_CMF_WL, planck(_CMF_WL, T)))


def mostly_visible(wl, y):
    """False for a UV torch (peak below 410 nm) or an infrared torch (under 10 % of the
    power in 400–700 nm). A colour temperature means nothing for those."""
    m = np.isfinite(wl) & np.isfinite(y)
    w, v = wl[m], np.clip(y[m], 0, None)
    if v.sum() <= 0:
        return False
    if w[np.argmax(np.convolve(v, np.ones(9) / 9, mode="same"))] < 410:
        return False
    return v[(w >= 400) & (w <= 700)].sum() / v.sum() >= 0.1


def cct_mccamy(xyz):
    """Correlated colour temperature (McCamy's approximation): the temperature of the
    blackbody whose colour looks closest. This is the 'K' printed on LED boxes."""
    if xyz is None or xyz.sum() <= 0:
        return None
    x, y = xyz[0] / xyz.sum(), xyz[1] / xyz.sum()
    n = (x - 0.3320) / (0.1858 - y)
    cct = 449 * n**3 + 3525 * n**2 + 6823.3 * n + 5520.33
    return float(cct) if 1500 < cct < 15000 else None


def auto_calibrate(y):
    """Identify fluorescent-lamp lines in a raw (per-pixel) spectrum.

    Only peaks well above the noise are used. Each pair of bright peaks is tried as
    (546 nm, 611 nm) in either direction, with a spacing close to the grating's known
    dispersion; the assignment must also find the 436 nm mercury line. The one that
    explains the most (and brightest) peaks wins. Returns [[pixel, nm], ...] or None.
    """
    y = np.asarray(y, float)
    if y.size < 50:
        return None
    hp = y - np.convolve(y, np.ones(31) / 31, mode="same")
    noise = 1.4826 * np.median(np.abs(hp - np.median(hp))) + 1e-9
    peaks = find_peaks_simple(y, win=4, min_rel=0.02)
    if peaks.size:
        local = np.array([np.median(y[max(0, i - 25):i + 26]) for i in peaks])
        peaks = peaks[(y[peaks] - local) > max(8 * noise, 0.03 * (y.max() - np.median(y)))]
    if peaks.size < 3:
        return None
    pos = np.array([refine_peak(y, int(i)) for i in peaks])
    height = y[peaks] / y[peaks].max()
    top = peaks[np.argsort(y[peaks])[::-1][:8]]
    nominal = NM_PER_PIXEL_1920 * 1920 / len(y)  # expected dispersion at this width
    targets = [404.656, 435.833, 487.7, 546.074, 611.65]
    best = None
    for a in top:
        for b in top:
            if a == b:
                continue
            d = (611.65 - 546.074) / (float(b) - float(a))  # nm per pixel, sign = direction
            if not 0.85 * nominal < abs(d) < 1.15 * nominal:
                continue
            tol = max(3.0, 2.5 / abs(d))
            matched, score = [], 0.0
            for nm in targets:
                pred = a + (nm - 546.074) / d
                j = int(np.argmin(np.abs(pos - pred)))
                if abs(pos[j] - pred) < tol:
                    matched.append([float(pos[j]), nm])
                    score += 1 + height[j]
            if {435.833, 546.074, 611.65} - {nm for _, nm in matched}:
                continue
            if best is None or score > best[0]:
                best = (score, matched)
    if best is None:
        return None
    pts = best[1]
    # with the visible lines fixed, also look for the 577/579 pair
    px, nm = np.array(pts).T
    c = np.polyfit(px, nm, min(2, len(px) - 1))
    for target in (576.96, 579.07):
        j = int(np.argmin(np.abs(np.polyval(c, pos) - target)))
        if abs(np.polyval(c, pos[j]) - target) < 0.8 and all(abs(pos[j] - p) > 1 for p, _ in pts):
            pts.append([float(pos[j]), target])
    return sorted(pts, key=lambda p: p[1])


def find_peaks_simple(y, win=6, min_rel=0.06):
    """Indices of local maxima that stand out from their surroundings."""
    y = np.asarray(y, dtype=float)
    if y.size < 2 * win + 3:
        return np.array([], dtype=int)
    ys = np.convolve(y, np.ones(3) / 3, mode="same")
    span = ys.max() - ys.min()
    if span <= 0:
        return np.array([], dtype=int)
    windows = np.lib.stride_tricks.sliding_window_view(ys, 2 * win + 1)
    centre = ys[win:-win]
    is_max = centre >= windows.max(axis=1)
    prominent = centre - np.median(windows, axis=1) > min_rel * span
    idx = np.nonzero(is_max & prominent)[0] + win
    # collapse plateaus
    keep = []
    for i in idx:
        if not keep or i - keep[-1] > win:
            keep.append(i)
    return np.array(keep, dtype=int)


def refine_peak(y, i):
    """Sub-pixel peak position by parabolic interpolation."""
    if 0 < i < len(y) - 1:
        a, b, c = y[i - 1], y[i], y[i + 1]
        d = a - 2 * b + c
        if d != 0:
            return i + 0.5 * (a - c) / d
    return float(i)


def response_from(wl, sig, T):
    """Instrument response from a thermal lamp at T: smoothed signal ÷ Planck(T).

    Only wavelengths in the instrument's range where the lamp gives a real signal are
    kept. Far into the UV a 2800 K bulb emits almost nothing, and dividing noise by a
    tiny Planck value would produce a huge spike. Normalised to 1 at the most
    sensitive point between 400 and 900 nm."""
    s = np.convolve(np.nan_to_num(sig), np.ones(9) / 9, mode="same")
    m = np.isfinite(wl) & (wl >= VIEW_MIN) & (wl <= VIEW_MAX)
    if m.sum() < 20 or s[m].max() < 5:
        return None
    m &= s > 0.02 * s[m].max()
    wl, r = wl[m], s[m] / planck(wl[m], T)
    core = (wl >= 400) & (wl <= 900)
    r = r / (r[core].max() if core.any() else r.max())
    order = np.argsort(wl)
    return {"wl": wl[order].round(3).tolist(), "r": r[order].round(6).tolist(), "temp": T}


def apply_response(wl, sig, resp):
    """Divide by the instrument response. Returns (corrected, outside).

    If the brightest part of the light lies where the response isn't trusted (a UV
    torch at 365 nm, an infrared LED at 940 nm), the raw signal is returned instead
    with outside=True: its shape is uncorrected, but the peak is where it really is.
    Otherwise correcting would blank out the light being shown."""
    if resp is None:
        return sig.copy(), False
    ss = np.convolve(np.nan_to_num(sig), np.ones(15) / 15, mode="same")
    inview = np.isfinite(wl) & (wl >= VIEW_MIN) & (wl <= VIEW_MAX)
    if inview.any():
        i = int(np.argmax(np.where(inview, ss, -np.inf)))
        if not np.isfinite(resp[i]):
            return sig.copy(), True
    return sig / resp, False


OUTSIDE_MSG = ("Most of this light is outside the calibrated range (ultraviolet or far "
               "infrared): showing the raw camera signal.")


def response_band(cfg):
    """The (centre, height) band the response was measured with, or None."""
    resp = cfg.get("response")
    return tuple(resp["roi"]) if resp and resp.get("roi") else None


def band_moved(cfg):
    """True if the band no longer matches the one the response was measured with.

    Different rows of the band see the spectrum differently (in the near-IR by more
    than 2× on the tested unit), so a response is only valid for its own rows."""
    rb = response_band(cfg)
    return bool(rb) and (abs(cfg["roi_center"] - rb[0]) > 0.004
                         or abs(cfg["roi_height"] - rb[1]) > 0.004)


def stray_fraction(frame, r0, r1):
    """Brightness just above/below the band relative to the band's peak.

    Light that leaks in around the slit (not through it) shows up as a glow outside
    the band and adds a false, mostly blue, excess to the spectrum. Good setups give
    about 0.1; above STRAY_LIMIT the readings can't be trusted."""
    H = frame.shape[0]
    h = r1 - r0
    g, w = max(3, int(0.15 * h)), max(3, int(0.3 * h))
    rows = list(range(max(0, r0 - g - w), max(0, r0 - g))) + list(range(min(H, r1 + g), min(H, r1 + g + w)))
    if not rows:
        return 0.0
    k = np.ones(31) / 31
    side = np.convolve(frame[rows].astype(np.float32).mean(axis=(0, 2)), k, mode="same")
    band = np.convolve(frame[r0:r1].astype(np.float32).mean(axis=(0, 2)), k, mode="same")
    return float(np.percentile(side, 95) / max(band.max(), 1.0))


STRAY_LIMIT = 0.35
STRAY_MSG = ("⚠ Stray light is getting in around the slit: shade the spectrometer body "
             "(dark cloth or foil) so light only enters through the paper.")

BAND_MOVED_MSG = ("⚠ Band moved since Set response: temperatures are unreliable. "
                  "Press Auto-find band to put it back.")


def band_profile(frame, wl):
    """Row brightness profile for finding the spectrum band.

    Uses the median over the columns that should hold visible light, so stray light
    (a bright glow off to one side of the sensor) doesn't win over the real band.
    Returns (profile, threshold, peak row), or None if no band stands out."""
    img = frame.astype(np.float32).mean(axis=2) if frame.ndim == 3 else frame.astype(np.float32)
    cols = np.isfinite(wl) & (wl > 420) & (wl < 850)
    if cols.sum() < img.shape[1] // 10:
        cols = np.ones(img.shape[1], bool)
    prof = np.median(img[:, cols], axis=1)
    k = max(5, img.shape[0] // 40)
    prof = np.convolve(prof, np.ones(k) / k, mode="same")
    i = int(np.argmax(prof))
    base = np.median(prof)
    if prof[i] - base < 2:
        return None
    return prof, base + 0.25 * (prof[i] - base), i


class ExposureScan:
    """Tries each exposure in camera.EXPOSURE_STEPS and picks the best one.

    This camera's exposure setting is repeatable but not monotonic, so every value is
    measured rather than assuming that a longer exposure is brighter. Feed it the
    spectrum band of each new frame; it returns (exposure, message) when finished."""

    def __init__(self, source):
        self.source = source
        self.steps = list(camera.EXPOSURE_STEPS)
        self.results = []
        self._next()

    @property
    def progress(self):
        return (f"Setting exposure… trying {self.current} "
                f"({len(self.results) + 1}/{len(camera.EXPOSURE_STEPS)})")

    def _next(self):
        self.current = self.steps.pop(0)
        self.frames = []
        self.last_seq = -1
        self.source.set_exposure(self.current)
        # The camera needs about 3 frames to settle after a change; wait 5 to be safe.
        self.skip = self.source.seq + 5

    FRAMES = 3  # averaged per setting, so a flickering or hand-held light reads fairly

    def feed(self, band):
        if self.source.seq < self.skip or self.source.seq == self.last_seq:
            return None
        self.last_seq = self.source.seq
        prof = band.astype(np.float32).mean(axis=(0, 2))
        self.frames.append((np.convolve(prof, np.ones(9) / 9, mode="same"),
                            float((band.max(axis=2) >= SATURATION).mean(axis=0).max())))
        if len(self.frames) < self.FRAMES:
            return None
        peak = float(np.mean([f[0] for f in self.frames], axis=0).max())
        clipped = float(np.mean([f[1] for f in self.frames]))
        self.results.append((self.current, peak, clipped))
        if self.steps:
            self._next()
            return None
        # Usable = under ~75 % of full scale, with at most a sliver of clipping (the peak
        # pixel of a bright fluorescent line nearly always clips; that's harmless). Of
        # those, take the shortest exposure that reaches 30 % (long exposures make the
        # display sluggish), else the brightest.
        ok = [r for r in self.results if r[2] < 0.1 and r[1] < 0.75 * SATURATION]
        good = [r for r in ok if r[1] >= 0.3 * SATURATION]
        if good:
            best = min(good, key=lambda r: r[0])
        elif ok:
            best = max(ok, key=lambda r: r[1])
        else:
            best = min(self.results, key=lambda r: r[1])
        level = 100 * best[1] / SATURATION
        msg = f"Exposure set to {best[0]} (spectrum peak at {level:.0f} % of full scale)."
        if not ok:
            msg += " Too bright even at the shortest exposure: move the lamp back or add the diffuser."
        elif level < 15:
            msg += " Still weak: aim the slit straight at the lamp or move closer."
        return best[0], msg


# --------------------------------------------------------------------------
# Frame sources
# --------------------------------------------------------------------------
class SimulatedSource(QtCore.QThread):
    """Synthesises spectrometer camera frames for rehearsing without hardware."""

    LAMPS = [
        "Incandescent (2700 K)",
        "Halogen (3100 K)",
        "Dimmed incandescent (2000 K)",
        "Sunlight (5800 K)",
        "White LED",
        "Fluorescent (CFL)",
        "UV torch (395 nm)",
        "IR torch (850 nm)",
        "IR torch (940 nm)",
        "Darkness",
    ]

    def __init__(self, wl_of_columns, lamp):
        super().__init__()
        self.wl_of_columns = wl_of_columns
        self.lamp = lamp
        self.latest = None
        self.seq = 0
        self._running = True
        self.W, self.H = 1920, 1080
        self.rng = np.random.default_rng()
        sigma = self.H * 0.02
        self.r0, self.r1 = int(self.H / 2 - 4 * sigma), int(self.H / 2 + 4 * sigma)
        rows = np.arange(self.r0, self.r1)
        self.profile = np.exp(-0.5 * ((rows - self.H * 0.5) / sigma) ** 2)
        self.blank = np.full((self.H, self.W, 3), 4, np.uint8)

    @staticmethod
    def sensor_response(wl):
        # Bare silicon CMOS (no colour filters, no IR-cut): broad, peaking in the red,
        # with the pixel-to-pixel "waviness" Gough Lui saw on a halogen lamp.
        r = np.exp(-0.5 * ((wl - 620) / 170) ** 2)
        r = r / (1 + np.exp((350 - wl) / 8)) / (1 + np.exp((wl - 1030) / 15))
        return r * (1 + 0.06 * np.sin(2 * np.pi * wl / 37))

    def spd(self, wl):
        lamp = self.lamp
        g = lambda mu, s: np.exp(-0.5 * ((wl - mu) / s) ** 2)
        if lamp.startswith("Incandescent"):
            return planck(wl, 2700)
        if lamp.startswith("Halogen"):
            return planck(wl, 3100)
        if lamp.startswith("Dimmed"):
            return planck(wl, 2000)
        if lamp.startswith("Sunlight"):
            return planck(wl, 5800)
        if lamp.startswith("White LED"):
            return 1.0 * g(452, 10) + 0.55 * g(565, 55) + 0.15 * g(620, 40)
        if lamp.startswith("Fluorescent"):
            lines = [(404.7, 0.15), (435.8, 0.55), (487.7, 0.3), (544.5, 0.4), (546.1, 0.9),
                     (576.96, 0.1), (579.07, 0.1), (587.6, 0.12), (611.6, 1.0), (625.0, 0.15),
                     (631.0, 0.15), (763.5, 0.04), (811.5, 0.06), (912.3, 0.03)]
            s = 0.03 * g(560, 90)
            for mu, a in lines:
                s = s + a * g(mu, 0.7)
            return s
        if lamp.startswith("UV torch"):  # plus blue fluorescence from the paper diffuser
            return 1.0 * g(395, 6) + 0.08 * g(440, 25)
        if lamp.startswith("IR torch"):
            return g(float(lamp.split("(")[1].split()[0]), 17)
        return np.zeros_like(wl)

    def make_frame(self):
        wl = self.wl_of_columns(self.W)
        wlf = np.nan_to_num(wl, nan=0.0)
        sig = np.nan_to_num(self.spd(wlf) * self.sensor_response(wlf))
        # second diffraction order: light of λ/2 also lands at λ (weaker)
        sig = sig + 0.12 * np.nan_to_num(self.spd(wlf / 2)) * self.sensor_response(wlf)
        if sig.max() > 0:
            sig = sig / sig.max() * 210.0
        band = self.profile[:, None] * sig[None, :]
        band += 4.0 + self.rng.normal(0, 1.6, band.shape)
        img = self.blank.copy()
        img[self.r0:self.r1] = np.clip(band, 0, 255).astype(np.uint8)[:, :, None]
        return img

    def run(self):
        while self._running:
            t0 = time.time()
            self.latest = self.make_frame()
            self.seq += 1
            self.msleep(max(1, int(50 - (time.time() - t0) * 1000)))

    def stop(self):
        self._running = False
        self.wait(2000)


# --------------------------------------------------------------------------
# Widgets
# --------------------------------------------------------------------------
class PreviewLabel(QtWidgets.QLabel):
    """Camera preview; click to move the spectrum band (region of interest)."""

    clicked = QtCore.Signal(float)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(150)
        self.setAlignment(QtCore.Qt.AlignCenter)
        self.setStyleSheet("background:#000; border:1px solid #333;")
        self.setCursor(QtCore.Qt.CrossCursor)
        self.setText("No video")
        self._img_rect = QtCore.QRect()

    def show_frame(self, frame, roi, saturated):
        h, w = frame.shape[:2]
        tw = max(self.width() - 4, 50)
        th = int(h * tw / w)
        if th > self.height() - 4:
            th = max(self.height() - 4, 50)
            tw = int(w * th / h)
        small = cv2.resize(frame, (tw, th), interpolation=cv2.INTER_AREA)
        rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
        img = QtGui.QImage(rgb.data, tw, th, 3 * tw, QtGui.QImage.Format_RGB888).copy()
        p = QtGui.QPainter(img)
        r0, r1 = roi
        y0, y1 = int(r0 / h * th), int(r1 / h * th)
        color = QtGui.QColor("#ff4d4d" if saturated else "#00e5ff")
        p.setPen(QtGui.QPen(color, 1, QtCore.Qt.DashLine))
        p.drawLine(0, y0, tw, y0)
        p.drawLine(0, y1, tw, y1)
        p.end()
        self.setPixmap(QtGui.QPixmap.fromImage(img))
        self._img_rect = QtCore.QRect((self.width() - tw) // 2, (self.height() - th) // 2, tw, th)

    def mousePressEvent(self, ev):
        r = self._img_rect
        if r.height() > 0:
            y = ev.position().y() if hasattr(ev, "position") else ev.y()
            frac = (y - r.top()) / r.height()
            if 0 <= frac <= 1:
                self.clicked.emit(frac)


class EnergyBar(QtWidgets.QWidget):
    """Bar showing how a blackbody's power splits into UV / visible / infrared."""

    def __init__(self):
        super().__init__()
        self.split = None
        self.setMinimumWidth(240)
        self.setFixedHeight(18)

    def set_split(self, split):
        self.split = split
        self.setVisible(split is not None)
        self.update()

    def paintEvent(self, ev):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        r = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QtGui.QPainterPath()
        path.addRoundedRect(r, 5, 5)
        p.setClipPath(path)
        p.fillRect(r, QtGui.QColor("#21262d"))
        if self.split is None:
            return
        x = r.left()
        for frac, kind in zip(self.split, ("uv", "vis", "ir")):
            seg = QtCore.QRectF(x, r.top(), r.width() * frac, r.height())
            if kind == "vis":
                grad = QtGui.QLinearGradient(seg.left(), 0, seg.right(), 0)
                for i in range(11):
                    grad.setColorAt(i / 10, QtGui.QColor.fromRgbF(
                        *wavelength_to_rgb(410 + i * 28)))
                p.fillRect(seg, QtGui.QBrush(grad))
            else:
                p.fillRect(seg, QtGui.QColor("#6a3fb5" if kind == "uv" else "#7a2020"))
            x += seg.width()


class Readout(QtWidgets.QFrame):
    """Large audience-facing readouts above the plot."""

    def __init__(self):
        super().__init__()
        self.wavenumber = False
        self.setStyleSheet("Readout{background:#161b22; border-radius:10px;}")
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(16, 10, 16, 10)
        lay.setSpacing(22)
        self.swatch_color = "#222"

        self.swatch = QtWidgets.QLabel()
        self.swatch.setAlignment(QtCore.Qt.AlignCenter)
        self.swatch.setToolTip("Colour of a blackbody at this temperature")
        lay.addWidget(self.swatch)

        tcol = QtWidgets.QVBoxLayout()
        self.t_caption = QtWidgets.QLabel("Blackbody fit temperature")
        self.t_value = QtWidgets.QLabel("—")
        tcol.addWidget(self.t_caption)
        tcol.addWidget(self.t_value)
        lay.addLayout(tcol)

        vcol = QtWidgets.QVBoxLayout()
        self.verdict = QtWidgets.QLabel("Waiting for light…")
        self.verdict.setWordWrap(True)
        self.verdict_sub = QtWidgets.QLabel("")
        self.verdict_sub.setWordWrap(True)
        self.verdict_sub.setMinimumWidth(180)
        vcol.addWidget(self.verdict)
        vcol.addWidget(self.verdict_sub)
        lay.addLayout(vcol, 1)

        ecol = QtWidgets.QVBoxLayout()
        ecol.setSpacing(4)
        self.peak = QtWidgets.QLabel("")
        self.peak.setWordWrap(True)
        self.ebar = EnergyBar()
        self.ebar.setToolTip("Where the power of a blackbody at this temperature goes")
        self.e_label = QtWidgets.QLabel("")
        self.e_label.setWordWrap(True)
        ecol.addWidget(self.peak)
        ecol.addWidget(self.ebar)
        ecol.addWidget(self.e_label)
        lay.addLayout(ecol)

        self.warn = QtWidgets.QLabel("")
        self.warn.setWordWrap(True)
        lay.addWidget(self.warn)

        for lab, col in ((self.t_caption, "#8b949e"), (self.t_value, "#ffffff"),
                         (self.verdict, "#8b949e"), (self.verdict_sub, "#8b949e"),
                         (self.peak, "#e6edf3"), (self.e_label, "#8b949e"),
                         (self.warn, "#ff6b6b")):
            lab.setStyleSheet(f"color:{col};")
        self.apply_scale(1.0)

    def apply_scale(self, s):
        self.s = s
        self.swatch.setFixedSize(int(64 * s), int(64 * s))
        self.swatch.setFont(_font(34 * s, True))
        self.t_caption.setFont(_font(13 * s))
        self.t_value.setFont(_font(40 * s, True))
        self.t_value.setMinimumWidth(QtGui.QFontMetrics(self.t_value.font())
                                     .horizontalAdvance("10,000 K") + 6)
        self.setMinimumHeight(int(112 * s))
        self.verdict.setFont(_font(21 * s, True))
        self.verdict_sub.setFont(_font(14 * s))
        self.peak.setFont(_font(15 * s))
        self.e_label.setFont(_font(13 * s))
        self.ebar.setFixedHeight(int(18 * s))
        self.ebar.setMinimumWidth(int(200 * min(s, 1.2)))
        for lab in (self.peak, self.e_label):
            lab.setMinimumWidth(int(230 * min(s, 1.3)))
        self.warn.setFont(_font(15 * s, True))
        self.warn.setMaximumWidth(int(220 * s))
        self._paint_swatch()

    def _paint_swatch(self):
        self.swatch.setStyleSheet(
            f"background:{self.swatch_color}; border-radius:{int(32 * self.s)}px;"
            "border:2px solid #30363d; color:#8b949e;")

    def _set_energy(self, T):
        if T is None:
            self.ebar.set_split(None)
            self.e_label.setText("")
            self.peak.setText("")
            return
        uv, vis, ir = energy_split(T)
        self.ebar.set_split((uv, vis, ir))
        self.e_label.setText(
            f"<span style='color:#a98bf0'>UV {uv:.0%}</span> · "
            f"<span style='color:#e6edf3'>visible <b>{vis:.0%}</b></span> · "
            f"<span style='color:#ff7b72'>infrared (heat) <b>{ir:.0%}</b></span>")
        lp = wien_peak_nm(T)
        where = "infrared, invisible!" if lp > VIS_MAX else (
            "ultraviolet" if lp < VIS_MIN else colour_name(lp))
        if self.wavenumber:
            wn = WN_PEAK * T  # the per-cm⁻¹ curve peaks elsewhere than the per-nm one
            self.peak.setText(f"Peak per cm⁻¹: <b>{wn:,.0f} cm⁻¹</b> ({1e7 / wn:,.0f} nm). "
                              f"Per nm: {lp:,.0f} nm ({where})")
        else:
            self.peak.setText(f"Peak (Wien): <b>{lp:,.0f} nm</b> ({where})")

    def set_hidden(self):
        self.t_caption.setText("Your prediction?")
        self.t_value.setText("? K")
        self.t_value.setStyleSheet("color:#79c0ff;")
        self.swatch_color = "#161b22"
        self.swatch.setText("?")
        self._paint_swatch()
        self.verdict.setText("🤔  Predict first!")
        self.verdict.setStyleSheet("color:#79c0ff;")
        self.verdict_sub.setText("Is this light from something hot? What temperature? "
                                 "Press Enter to reveal.")
        self._set_energy(None)

    def set_temperature(self, T, good, manual=False, cct=None, color=None):
        self.swatch.setText("")
        if T is None:
            self.t_value.setText("—")
            self.swatch_color = "#222"
            self._paint_swatch()
            self._set_energy(None)
            return
        self.t_caption.setText("Temperature (slider)" if manual
                               else ("Blackbody temperature" if good
                                     else "Best fit (poor match)"))
        self.t_value.setText(f"{T:,.0f} K")
        self.t_value.setStyleSheet(f"color:{'#ffffff' if good or manual else '#6e7681'};")
        self.swatch_color = (blackbody_srgb(T) if good or manual or color is None else color).name()
        self._paint_swatch()
        if good or manual:
            self._set_energy(T)
        else:
            self._set_energy(None)
            self.peak.setText(f"Looks like a <b>{cct:,.0f} K</b> blackbody to our eyes "
                              "(correlated colour temperature), but isn't one."
                              if cct else "No single temperature describes this light.")

    def set_verdict(self, fit, manual=False):
        if fit is None:
            if manual:
                self.verdict.setText("Planck's law")
                self.verdict.setStyleSheet("color:#ff7b72;")
                self.verdict_sub.setText("The spectrum of an ideal hot object at this temperature.")
            else:
                self.verdict.setText("Waiting for light…")
                self.verdict.setStyleSheet("color:#8b949e;")
                self.verdict_sub.setText("")
            return
        r2 = fit["r2"]
        if r2 >= 0.97:
            txt, col = "✓  Thermal light: a blackbody", "#3fb950"
            sub = "A smooth, continuous rainbow. Its shape is set by temperature alone."
        elif r2 >= 0.85:
            txt, col = "≈  Roughly thermal", "#d29922"
            sub = "A broad spectrum, but not quite Planck's shape."
        else:
            txt, col = "✗  Not thermal light", "#f85149"
            sub = "Spikes and bands from specific atoms and materials, not from heat."
        self.verdict.setText(txt)
        self.verdict.setStyleSheet(f"color:{col};")
        self.verdict_sub.setText(f"{sub}  Match to blackbody curve: <b>{max(r2, 0):.0%}</b>")
        self.verdict_sub.setToolTip(f"Coefficient of determination R² = {r2:.4f}")


class LessonPanel(QtWidgets.QFrame):
    """Step-by-step guided demo shown in place of the control panel."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.scale = 1.0
        self.state = None
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(4, 0, 4, 0)
        self.preview_slot = QtWidgets.QVBoxLayout()
        outer.addLayout(self.preview_slot)

        self.text = QtWidgets.QTextBrowser()
        self.text.setOpenLinks(False)
        self.text.setFocusPolicy(QtCore.Qt.NoFocus)
        self.text.setStyleSheet("QTextBrowser{background:#0d1117; border:none;}")
        outer.addWidget(self.text, 1)

        self.t_box = QtWidgets.QWidget()
        tl = QtWidgets.QVBoxLayout(self.t_box)
        tl.setContentsMargins(0, 0, 0, 6)
        self.t_label = QtWidgets.QLabel()
        self.t_label.setStyleSheet("color:#ff7b72;")
        self.t_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.t_slider.setRange(1000, 10000)
        self.t_slider.setSingleStep(100)
        self.t_slider.setFocusPolicy(QtCore.Qt.NoFocus)
        self.t_slider.valueChanged.connect(self.on_t)
        presets = QtWidgets.QHBoxLayout()
        for name, T in (("Candle", 1900), ("Bulb", 2700), ("Halogen", 3100), ("Sun", 5800)):
            presets.addWidget(win.button(name, lambda _=False, T=T: self.t_slider.setValue(T)))
        tl.addWidget(self.t_label)
        tl.addWidget(self.t_slider)
        tl.addLayout(presets)
        outer.addWidget(self.t_box)

        self.reveal_btn = win.button("", win.lesson_reveal)
        self.reveal_btn.setStyleSheet("QPushButton{background:#238636; border-color:#2ea043;"
                                      "font-weight:700; padding:10px;}"
                                      "QPushButton:hover{background:#2ea043;}")
        outer.addWidget(self.reveal_btn)
        nav = QtWidgets.QHBoxLayout()
        self.back_btn = win.button("◀  Back", win.lesson_back)
        self.next_btn = win.button("Next  ▶", win.lesson_next)
        nav.addWidget(self.back_btn)
        nav.addWidget(self.next_btn)
        outer.addLayout(nav)
        outer.addWidget(win.button("Exit lesson (L)", win.toggle_lesson))
        self.apply_scale(1.0)

    def apply_scale(self, s):
        self.scale = s
        self.t_label.setFont(_font(15 * s))
        self.reveal_btn.setFont(_font(16 * s, True))
        self.render()

    def on_t(self, v):
        self.t_label.setText(f"Temperature: <b>{v:,} K</b>")
        self.win.t_slider.setValue(v)

    def show_step(self, i, revealed, refs):
        st = LESSON[i]
        self.state = (i, revealed, refs)
        self.t_box.setVisible(bool(st.get("manual")))
        if st.get("manual"):
            self.t_slider.setValue(st.get("T", 3000))
            self.on_t(self.t_slider.value())
        if st.get("capture") and not revealed:
            self.reveal_btn.setText("Reveal answer  (Enter)")
        elif i + 1 < len(LESSON):
            self.reveal_btn.setText("Next step  (Enter)")
        else:
            self.reveal_btn.setText("Finish lesson  (Enter)")
        self.back_btn.setEnabled(i > 0)
        self.next_btn.setEnabled(i + 1 < len(LESSON))
        self.render()

    def render(self):
        if self.state is None:
            return
        i, revealed, refs = self.state
        st = LESSON[i]
        px = lambda v: f"{int(round(v * self.scale))}px"
        pad = int(8 * self.scale)

        def box(content, edge, bg):
            return (f"<table width='100%' cellspacing='0' cellpadding='{pad}' "
                    f"style='margin-top:{px(12)}'><tr><td width='3' bgcolor='{edge}'></td>"
                    f"<td bgcolor='{bg}' style='color:#e6edf3; font-size:{px(15)}'>"
                    f"{content}</td></tr></table>")

        h = [f"<div style='color:#8b949e; font-size:{px(13)}'>Step {i + 1} of {len(LESSON)}"
             f"{'  ·  optional' if st.get('optional') else ''}</div>",
             f"<div style='color:#ffffff; font-size:{px(26)}; font-weight:700; "
             f"margin-top:{px(4)}'>{st['title']}</div>",
             f"<p style='color:#c9d1d9; font-size:{px(15)}'>👉 {st['do']}</p>",
             box(f"❓ {st['ask']}", "#79c0ff", "#1c2433")]
        def temp_cell(fit, thermal, cct):
            if thermal:
                return f"{fit['T']:,.0f} K"
            return f"<span style='color:#8b949e'>looks {cct:,.0f} K</span>" if cct else "—"

        if st.get("summary"):
            rows = [f"<tr style='color:#8b949e'><td>Light</td><td>Temp.</td>"
                    f"<td>Thermal?</td></tr>"]
            for name, ref in refs.items():
                fit = ref["fit"]
                thermal = fit is not None and fit["r2"] >= 0.85
                rows.append(
                    f"<tr><td style='color:{ref['color']}'><b>{name}</b></td>"
                    f"<td>{temp_cell(fit, thermal, ref.get('cct'))}</td>"
                    f"<td style='color:{'#3fb950' if thermal else '#f85149'}'>"
                    f"{'✓ yes' if thermal else '✗ no'}</td></tr>")
            if len(rows) == 1:
                rows.append("<tr><td colspan='3' style='color:#6e7681'>Nothing captured yet."
                            "</td></tr>")
            h.append(f"<table width='100%' cellspacing='0' cellpadding='{int(5 * self.scale)}' "
                     f"style='margin-top:{px(12)}; color:#e6edf3; font-size:{px(15)}'>"
                     + "".join(rows) + "</table>")
        if revealed:
            h.append(box(st["notice"], "#3fb950", "#15251b"))
        else:
            h.append(f"<p style='color:#6e7681; font-size:{px(14)}'><i>Ask the audience, "
                     f"then press Enter to reveal the answer.</i></p>")
        self.text.setHtml("".join(h))


class CalibrationDialog(QtWidgets.QDialog):
    """Wavelength calibration from the bright lines of a fluorescent lamp."""

    def __init__(self, parent, get_raw, cal_points):
        super().__init__(parent)
        self.setWindowTitle("Wavelength calibration")
        self.resize(1100, 560)
        self.get_raw = get_raw
        self.peaks = np.array([], dtype=int)
        self.y = None

        lay = QtWidgets.QHBoxLayout(self)
        left = QtWidgets.QVBoxLayout()
        info = QtWidgets.QLabel(
            "<b>1.</b> Point the spectrometer at a <b>fluorescent</b> lamp (CFL or tube).  "
            "<b>2.</b> Select a line in the table.  <b>3.</b> Click its peak in the plot "
            "(pixel 0 = line not used).<br>"
            "Use at least 3 lines; the bright green (546 nm) and red (611 nm) lines are the "
            "easiest to spot, with blue (436 nm) to the left.")
        info.setWordWrap(True)
        left.addWidget(info)
        self.plot = pg.PlotWidget()
        self.plot.setLabel("bottom", "Pixel")
        self.plot.setLabel("left", "Raw intensity")
        self.plot.showGrid(x=True, y=True, alpha=0.2)
        self.curve = self.plot.plot(pen=pg.mkPen("#e6edf3", width=1.5))
        self.peak_pts = pg.ScatterPlotItem(size=9, brush=pg.mkBrush("#ff6b6b"), pen=None)
        self.plot.addItem(self.peak_pts)
        self.assigned_items = []
        self.plot.scene().sigMouseClicked.connect(self.on_click)
        left.addWidget(self.plot, 1)
        self.freeze = QtWidgets.QCheckBox("Freeze")
        left.addWidget(self.freeze)
        lay.addLayout(left, 3)

        right = QtWidgets.QVBoxLayout()
        self.table = QtWidgets.QTableWidget(len(KNOWN_LINES), 2)
        self.table.setHorizontalHeaderLabels(["Line", "Pixel"])
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.spins = []
        for r, (name, nm) in enumerate(KNOWN_LINES):
            item = QtWidgets.QTableWidgetItem(name)
            item.setFlags(item.flags() & ~QtCore.Qt.ItemIsEditable)
            self.table.setItem(r, 0, item)
            sp = QtWidgets.QDoubleSpinBox()
            sp.setRange(0, 10000)
            sp.setDecimals(1)
            for px, wl in cal_points:
                if abs(wl - nm) < 0.5:
                    sp.setValue(px)
            sp.valueChanged.connect(self.update_fit)
            self.table.setCellWidget(r, 1, sp)
            self.spins.append(sp)
        self.table.selectRow(3)
        right.addWidget(self.table)
        self.fit_label = QtWidgets.QLabel("")
        self.fit_label.setWordWrap(True)
        right.addWidget(self.fit_label)
        btns = QtWidgets.QHBoxLayout()
        b_auto = QtWidgets.QPushButton("Auto-detect lines")
        b_auto.clicked.connect(self.auto_detect)
        right.addWidget(b_auto)
        b_def = QtWidgets.QPushButton("Script defaults")
        b_def.clicked.connect(self.load_defaults)
        b_clear = QtWidgets.QPushButton("Clear")
        b_clear.clicked.connect(lambda: [s.setValue(0) for s in self.spins])
        btns.addWidget(b_def)
        btns.addWidget(b_clear)
        right.addLayout(btns)
        box = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Apply |
                                         QtWidgets.QDialogButtonBox.Cancel)
        box.button(QtWidgets.QDialogButtonBox.Apply).clicked.connect(self.accept)
        box.rejected.connect(self.reject)
        right.addWidget(box)
        lay.addLayout(right, 2)

        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(150)
        self.refresh()
        self.update_fit()

    def load_defaults(self):
        for sp, (_, nm) in zip(self.spins, KNOWN_LINES):
            sp.setValue(next((px for px, wl in SCRIPT_CAL_POINTS if abs(wl - nm) < 0.5), 0))

    def auto_detect(self):
        pts = auto_calibrate(self.y) if self.y is not None else None
        if not pts:
            self.fit_label.setText("<b>Couldn't recognise the fluorescent lines.</b> Check the "
                                   "lamp is a fluorescent tube/CFL and nothing is saturated, "
                                   "or click the peaks by hand.")
            return
        for sp, (_, nm) in zip(self.spins, KNOWN_LINES):
            sp.setValue(next((px for px, wl in pts if abs(wl - nm) < 0.5), 0))
        self.fit_label.setText(self.fit_label.text() + f"<br><b>Found {len(pts)} lines.</b> "
                               "Check each dashed marker sits on a peak, then Apply.")

    def refresh(self):
        if self.freeze.isChecked():
            return
        y = self.get_raw()
        if y is None:
            return
        self.y = y
        self.curve.setData(np.arange(len(y)), y)
        self.peaks = find_peaks_simple(y)
        self.peak_pts.setData(self.peaks, y[self.peaks] if self.peaks.size else [])
        self.draw_assigned()

    def draw_assigned(self):
        for it in self.assigned_items:
            self.plot.removeItem(it)
        self.assigned_items = []
        for sp, (name, nm) in zip(self.spins, KNOWN_LINES):
            if sp.value() > 0:
                col = QtGui.QColor.fromRgbF(*wavelength_to_rgb(nm))
                line = pg.InfiniteLine(sp.value(), angle=90,
                                       pen=pg.mkPen(col, width=1, style=QtCore.Qt.DashLine),
                                       label=f"{nm:.0f}", labelOpts={"position": 0.92,
                                                                     "color": col})
                self.plot.addItem(line)
                self.assigned_items.append(line)

    def on_click(self, ev):
        if self.y is None or ev.button() != QtCore.Qt.LeftButton:
            return
        vb = self.plot.getPlotItem().vb
        if not vb.sceneBoundingRect().contains(ev.scenePos()):
            return
        x = vb.mapSceneToView(ev.scenePos()).x()
        if self.peaks.size:
            i = int(self.peaks[np.argmin(np.abs(self.peaks - x))])
            if abs(i - x) > 20:
                i = int(np.clip(round(x), 0, len(self.y) - 1))
        else:
            i = int(np.clip(round(x), 0, len(self.y) - 1))
        px = refine_peak(self.y, i)
        row = max(self.table.currentRow(), 0)
        self.spins[row].setValue(round(px, 1))
        if row + 1 < len(self.spins):
            self.table.selectRow(row + 1)

    def points(self):
        return [[sp.value(), nm] for sp, (_, nm) in zip(self.spins, KNOWN_LINES) if sp.value() > 0]

    def update_fit(self):
        pts = self.points()
        self.draw_assigned()
        if len(pts) < 2:
            self.fit_label.setText("Need at least 2 lines (3+ recommended).")
            return
        px, nm = np.array(pts).T
        deg = min(2, len(px) - 1)
        c = np.polyfit(px, nm, deg)
        rms = np.sqrt(np.mean((np.polyval(c, px) - nm) ** 2)) if len(px) > deg + 1 else float("nan")
        n = len(self.y) if self.y is not None else 640
        lo, hi = np.polyval(c, [0, n - 1])
        self.fit_label.setText(
            f"Polynomial degree {deg}, residual RMS "
            f"{'n/a' if np.isnan(rms) else f'{rms:.2f} nm'}.<br>"
            f"Pixel 0 → {lo:.0f} nm, pixel {n - 1} → {hi:.0f} nm.")

    def done(self, r):
        self.timer.stop()
        super().done(r)


# --------------------------------------------------------------------------
# Main window
# --------------------------------------------------------------------------
class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Spectro Demo — Blackbody Radiation")
        self.resize(1440, 880)
        self.cfg = self.load_config()

        self.source = None
        self.last_seq = -1
        self.frame = None
        self.raw_hist = deque(maxlen=self.cfg["average"])
        self.raw = None          # averaged, flipped raw spectrum (per pixel)
        self.dark = None
        self.wl = None
        self.corr = None
        self.sig = None
        self.norm = None
        self.fit = None
        self.disp_scale = 1.0    # in infrared view, scales data so the Planck peak is 1
        self.cct = None          # correlated colour temperature of the measured light
        self.meas_color = None
        self.weak = True
        self.hidden = False      # lesson mode: answer hidden until revealed
        self.lesson_active = False
        self.lesson_step = 0
        self.lesson_revealed = set()
        self.annot_items = []
        self.frozen = False
        self.saturated = False
        self.stray = 0.0
        self.outside = False
        self.refs = {}           # label -> dict(wl, y, item, fit, color)
        self.t_hist = deque(maxlen=600)
        self.t0 = time.time()
        self.last_fit_time = 0
        self.fps_count, self.fps_time, self.fps = 0, time.time(), 0.0
        self.record_dir = None
        self.record_index = 0
        self._wl_cache = (None, None)

        self.build_ui()
        self.build_shortcuts()
        self.apply_scale(self.cfg.get("ui_scale", 1.0))

        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(30)
        self.record_timer = QtCore.QTimer(self)
        self.record_timer.timeout.connect(self.record_step)

        QtCore.QTimer.singleShot(200, self.start_source)

    # ---------------- config ----------------
    def load_config(self):
        cfg = dict(DEFAULT_CONFIG)
        if CONFIG_PATH.exists():
            try:
                cfg.update(json.loads(CONFIG_PATH.read_text()))
            except Exception as e:
                print("Could not read config:", e)
        return cfg

    def save_config(self):
        try:
            CONFIG_PATH.write_text(json.dumps(self.cfg, indent=2))
        except Exception as e:
            self.status(f"Could not save settings: {e}")

    # ---------------- UI ----------------
    def build_ui(self):
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        outer = QtWidgets.QHBoxLayout(central)
        outer.setContentsMargins(10, 10, 10, 10)

        # left: readouts + plots
        left = QtWidgets.QVBoxLayout()
        self.readout = Readout()
        self.readout.wavenumber = bool(self.cfg.get("wavenumber", True))
        left.addWidget(self.readout)

        self.plot = pg.PlotWidget()
        pi = self.plot.getPlotItem()
        pi.setLabel("bottom", "Wavelength", units="nm")
        pi.setLabel("left", "Relative intensity")
        pi.showGrid(x=True, y=True, alpha=0.15)
        pi.getAxis("bottom").enableAutoSIPrefix(False)
        for ax in ("bottom", "left"):
            pi.getAxis(ax).setStyle(tickFont=QtGui.QFont("", 12))
            pi.getAxis(ax).label.setFont(QtGui.QFont("", 13))
        pi.setMenuEnabled(False)
        self.legend = pi.addLegend(offset=(-10, 10), labelTextSize="14px",
                                   brush=pg.mkBrush("#0d1117d0"), pen=pg.mkPen("#30363d"))

        self.vis_region = pg.LinearRegionItem((VIS_MIN, VIS_MAX), movable=False,
                                              brush=pg.mkBrush(255, 255, 255, 10),
                                              pen=pg.mkPen(None))
        self.vis_region.setZValue(-20)
        self.vis_label = pg.TextItem("visible", color="#6e7681", anchor=(0.5, 0))
        self.ir_label = pg.TextItem("infrared  →", color="#6e7681", anchor=(0, 0))
        self.family_items = []

        grad = QtGui.QLinearGradient(QtCore.QPointF(VIS_MIN, 0), QtCore.QPointF(780, 0))
        for i in range(41):
            w = VIS_MIN + i * (780 - VIS_MIN) / 40
            r, g, b = wavelength_to_rgb(w)
            grad.setColorAt(i / 40, QtGui.QColor.fromRgbF(r, g, b, 0.85))
        self.live_curve = pg.PlotDataItem(pen=pg.mkPen("#ffffff", width=2), fillLevel=0,
                                          brush=QtGui.QBrush(grad), name="Live")
        self.live_curve.setZValue(5)
        self.uncorr_curve = pg.PlotDataItem(pen=pg.mkPen("#8b949e", width=1,
                                                         style=QtCore.Qt.DotLine),
                                            name="Uncorrected")
        self.planck_curve = pg.PlotDataItem(pen=pg.mkPen("#ff7b72", width=3,
                                                         style=QtCore.Qt.DashLine),
                                            name="Planck fit")
        self.planck_curve.setZValue(10)
        self.wien_line = pg.InfiniteLine(angle=90, pen=pg.mkPen("#ff7b72", width=1,
                                                                style=QtCore.Qt.DotLine),
                                         label="", labelOpts={"position": 0.6,
                                                              "color": "#ff7b72"})
        self.fit_region = pg.LinearRegionItem((self.cfg["fit_min"], self.cfg["fit_max"]),
                                              brush=pg.mkBrush(255, 123, 114, 10),
                                              pen=pg.mkPen("#ff7b7255"))
        self.fit_region.setZValue(-10)
        self.fit_region.sigRegionChangeFinished.connect(self.on_fit_region_dragged)
        self.frozen_text = pg.TextItem("", color="#79c0ff", anchor=(0, 0))
        self.frozen_text.setFont(QtGui.QFont("", 16, QtGui.QFont.Bold))

        for it in (self.vis_region, self.fit_region, self.live_curve, self.planck_curve,
                   self.wien_line):
            pi.addItem(it)
        pi.addItem(self.vis_label, ignoreBounds=True)
        pi.addItem(self.ir_label, ignoreBounds=True)
        pi.addItem(self.frozen_text, ignoreBounds=True)

        # Rainbow strip along the bottom: which wavelengths are which colour
        strip_wl = np.arange(300, 2001)
        strip = np.array([wavelength_to_rgb(w) for w in strip_wl])
        strip[strip_wl > 780] = (0.16, 0.06, 0.06)
        strip[strip_wl < VIS_MIN] = (0.12, 0.06, 0.2)
        self.strip = pg.ImageItem((strip[:, None, :] * 255).astype(np.uint8))
        self.strip.setRect(QtCore.QRectF(300, -0.075, 1700, 0.05))
        pi.addItem(self.strip, ignoreBounds=True)
        self.strip_ir = pg.TextItem("infrared: invisible to our eyes", color="#a05050",
                                    anchor=(0, 0.5))
        self.strip_ir.setPos(800, -0.05)
        pi.addItem(self.strip_ir, ignoreBounds=True)

        # Hover readout: wavelength and colour under the mouse
        self.hover_line = pg.InfiniteLine(angle=90, pen=pg.mkPen("#ffffff60", width=1))
        self.hover_text = pg.TextItem("", anchor=(0, 0), fill=pg.mkBrush("#0d1117cc"))
        for it in (self.hover_line, self.hover_text):
            it.setZValue(50)
            it.hide()
            pi.addItem(it, ignoreBounds=True)
        self.plot.scene().sigMouseMoved.connect(self.on_hover)

        pi.setYRange(-0.08, 1.15, padding=0)
        pi.vb.setMouseEnabled(x=False, y=False)
        left.addWidget(self.plot, 1)

        self.tplot = pg.PlotWidget()
        self.tplot.setFixedHeight(130)
        tp = self.tplot.getPlotItem()
        tp.setLabel("left", "T (K)")
        tp.setLabel("bottom", "time", units="s")
        tp.showGrid(x=True, y=True, alpha=0.15)
        tp.setMenuEnabled(False)
        self.t_curve = tp.plot(pen=pg.mkPen("#ff9f43", width=2))
        left.addWidget(self.tplot)

        outer.addLayout(left, 1)

        # right: controls
        self.panel = QtWidgets.QScrollArea()
        self.panel.setWidgetResizable(True)
        self.panel.setFixedWidth(370)
        self.panel.setFrameShape(QtWidgets.QFrame.NoFrame)
        inner = QtWidgets.QWidget()
        self.panel.setWidget(inner)
        pl = QtWidgets.QVBoxLayout(inner)
        pl.setContentsMargins(4, 0, 4, 0)
        outer.addWidget(self.panel)
        self.lesson = LessonPanel(self)
        self.lesson.setFixedWidth(410)
        self.lesson.hide()
        outer.addWidget(self.lesson)

        self.preview = PreviewLabel()
        self.preview.setFixedHeight(200)
        self.preview.clicked.connect(self.on_preview_click)
        self.preview_home = pl
        pl.addWidget(self.preview)

        lesson_btn = self.button("🎓  Start lesson  (L)", self.toggle_lesson)
        lesson_btn.setStyleSheet("QPushButton{background:#238636; border-color:#2ea043;"
                                 "font-weight:700; padding:8px; font-size:15px;}"
                                 "QPushButton:hover{background:#2ea043;}")
        pl.addWidget(lesson_btn)

        self.axis_combo = QtWidgets.QComboBox()
        self.axis_combo.addItems(["Wavelength (nm)", "Wavenumber (cm⁻¹)"])
        self.axis_combo.setCurrentIndex(1 if self.cfg.get("wavenumber") else 0)
        self.axis_combo.setToolTip("Plot against wavenumber (1/λ) instead of wavelength (W). "
                                   "Intensity is then per cm⁻¹, so the blackbody peak moves: "
                                   "Wien's law becomes ν̃ = 1.96 cm⁻¹/K × T.")
        self.axis_combo.currentIndexChanged.connect(lambda i: self.set_axis_mode(i == 1))
        row = QtWidgets.QHBoxLayout()
        lab = QtWidgets.QLabel("X-axis  (W)")
        lab.setStyleSheet("font-weight:600;")
        row.addWidget(lab)
        row.addWidget(self.axis_combo, 1)
        pl.addLayout(row)

        # Source
        g = self.group(pl, "Source")
        self.src_combo = QtWidgets.QComboBox()
        self.cameras = dict(camera.list_cameras())
        self.src_combo.addItems(list(self.cameras) + ["Simulator"])
        if self.cfg["source"] != "Simulator":
            self.cfg["source"] = camera.preferred_camera(list(self.cameras.items()),
                                                         self.cfg["source"]) or "Simulator"
        self.src_combo.setCurrentText(self.cfg["source"])
        self.res_combo = QtWidgets.QComboBox()
        self.res_combo.addItems(["1920x1080", "1280x720", "640x480", "Default"])
        self.res_combo.setCurrentText(self.cfg["resolution"])
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.src_combo, 2)
        row.addWidget(self.res_combo, 1)
        g.addLayout(row)
        self.sim_combo = QtWidgets.QComboBox()
        self.sim_combo.addItems(SimulatedSource.LAMPS)
        self.sim_combo.setCurrentText(self.cfg["sim_lamp"])
        self.sim_combo.currentTextChanged.connect(self.on_sim_lamp)
        self.sim_row = self.labeled(g, "Simulated lamp", self.sim_combo)
        self.fmt_combo = QtWidgets.QComboBox()
        self.fmt_combo.addItems(camera.FORMATS)
        if self.cfg.get("format") in camera.FORMATS:
            self.fmt_combo.setCurrentText(self.cfg["format"])
        self.fmt_combo.setToolTip("MJPEG is smooth; uncompressed avoids JPEG artefacts in "
                                  "the spectrum but only gives 5 frames/s at 1920×1080.")
        self.fmt_row = self.labeled(g, "Format", self.fmt_combo)
        self.fmt_row.setVisible(bool(camera.FORMATS))
        b = self.button("Restart source", self.start_source)
        g.addWidget(b)
        self.fmt_combo.currentTextChanged.connect(lambda _: self.start_source())

        # Exposure (only where the platform lets us set it)
        g = self.group(pl, "Exposure")
        self.exp_group = g.parentWidget()
        self.exp_btn = self.button("Auto-set exposure  (E)", self.auto_exposure)
        self.exp_btn.setToolTip("Tries a range of exposures and keeps the one that gives the "
                                "strongest spectrum without saturating. Do this after "
                                "changing lamps.")
        g.addWidget(self.exp_btn)
        self.exp_spin = QtWidgets.QSpinBox()
        if camera.EXPOSURE_RANGE:
            self.exp_spin.setRange(*camera.EXPOSURE_RANGE)
        self.exp_spin.setValue(int(self.cfg["exposure"] or 250))
        self.exp_spin.setToolTip("Camera exposure setting (0.1 ms units). On this camera "
                                 "bigger isn't always brighter, so prefer Auto-set.")
        self.exp_spin.editingFinished.connect(lambda: self.set_exposure(self.exp_spin.value()))
        self.exp_auto_cb = self.check("Camera auto", self.cfg["exposure"] is None,
                                      lambda v: self.set_exposure(None if v else self.exp_spin.value()))
        self.exp_auto_cb.setToolTip("The camera's own auto-exposure averages the whole, mostly "
                                    "dark frame, so it usually over- or under-exposes the "
                                    "spectrum.")
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.exp_spin, 1)
        row.addWidget(self.exp_auto_cb)
        g.addLayout(row)
        self.exp_spin.setEnabled(self.cfg["exposure"] is not None)
        self.exp_scan = None
        self.src_combo.currentTextChanged.connect(lambda _: self.start_source())
        self.res_combo.currentTextChanged.connect(lambda _: self.start_source())

        # Spectrum
        g = self.group(pl, "Spectrum")
        self.roi_c = self.slider(0, 1000, int(self.cfg["roi_center"] * 1000), self.on_roi)
        self.labeled(g, "Band position", self.roi_c)
        self.roi_h = self.slider(2, 400, int(self.cfg["roi_height"] * 1000), self.on_roi)
        self.labeled(g, "Band height", self.roi_h)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.button("Auto-find band", self.auto_band))
        self.flip_cb = self.check("Flip", self.cfg["flip"], self.on_flip)
        row.addWidget(self.flip_cb)
        g.addLayout(row)
        self.avg_spin = QtWidgets.QSpinBox()
        self.avg_spin.setRange(1, 60)
        self.avg_spin.setValue(self.cfg["average"])
        self.avg_spin.valueChanged.connect(self.on_avg)
        self.labeled(g, "Average frames", self.avg_spin)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.button("Capture dark (D)", self.capture_dark))
        row.addWidget(self.button("Clear dark", self.clear_dark))
        g.addLayout(row)
        self.freeze_btn = self.button("Freeze (Space)", self.toggle_freeze)
        self.freeze_btn.setCheckable(True)
        g.addWidget(self.freeze_btn)

        # Blackbody
        g = self.group(pl, "Blackbody")
        self.autofit_cb = self.check("Auto-fit temperature (B)", True, self.on_autofit)
        g.addWidget(self.autofit_cb)
        self.t_slider = self.slider(1000, 10000, 3000, self.on_manual_t)
        self.t_slider.setEnabled(False)
        self.t_slider_label = QtWidgets.QLabel("3000 K")
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.t_slider, 1)
        row.addWidget(self.t_slider_label)
        g.addLayout(row)
        self.fit_min = self.dspin(300, 1000, self.cfg["fit_min"], self.on_fit_range)
        self.fit_max = self.dspin(300, 1100, self.cfg["fit_max"], self.on_fit_range)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Fit range"))
        row.addWidget(self.fit_min)
        row.addWidget(QtWidgets.QLabel("–"))
        row.addWidget(self.fit_max)
        row.addWidget(QtWidgets.QLabel("nm"))
        g.addLayout(row)
        self.ir_cb = self.check("Far infrared (I)", False, self.update_view_range)
        self.family_cb = self.check("Planck family", False, self.update_family)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.ir_cb)
        row.addWidget(self.family_cb)
        g.addLayout(row)
        self.thist_cb = self.check("Temperature history", True,
                                   lambda v: self.tplot.setVisible(v))
        self.uncorr_cb = self.check("Show uncorrected", False, self.on_uncorr)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.thist_cb)
        row.addWidget(self.uncorr_cb)
        g.addLayout(row)

        # Compare
        g = self.group(pl, "Compare — save current spectrum as")
        grid = QtWidgets.QGridLayout()
        for i, name in enumerate(REF_COLORS):
            bb = self.button(f"{i + 1}  {name}", lambda _=False, n=name: self.save_ref(n))
            bb.setStyleSheet(f"QPushButton{{border-left:4px solid {REF_COLORS[name]};}}")
            grid.addWidget(bb, i // 2, i % 2)
        g.addLayout(grid)
        g.addWidget(self.button("Other…", self.save_ref_custom))
        self.ref_list = QtWidgets.QListWidget()
        self.ref_list.setFixedHeight(90)
        self.ref_list.itemChanged.connect(self.on_ref_toggled)
        g.addWidget(self.ref_list)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.button("Remove", self.remove_ref))
        row.addWidget(self.button("Clear all", self.clear_refs))
        g.addLayout(row)

        # Calibration
        g = self.group(pl, "Calibration")
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.button("Auto-calibrate (CFL)", self.quick_calibrate))
        row.addWidget(self.button("Calibrate by hand…", self.open_calibration))
        g.addLayout(row)
        self.ref_t = QtWidgets.QSpinBox()
        self.ref_t.setRange(1500, 7000)
        self.ref_t.setSingleStep(50)
        self.ref_t.setSuffix(" K")
        self.ref_t.setValue(int(self.cfg["ref_temp"]))
        self.labeled(g, "Reference lamp", self.ref_t)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.button("Set response", self.set_response))
        row.addWidget(self.button("Clear response", self.clear_response))
        g.addLayout(row)
        self.resp_label = QtWidgets.QLabel()
        self.resp_label.setWordWrap(True)
        self.resp_label.setStyleSheet("color:#8b949e;")
        g.addWidget(self.resp_label)
        self.update_resp_label()

        # Export
        g = self.group(pl, "Export")
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.button("Save CSV (S)", self.save_csv))
        row.addWidget(self.button("Save image", self.save_png))
        g.addLayout(row)
        row = QtWidgets.QHBoxLayout()
        self.rec_cb = self.check("Record every", False, self.on_record)
        self.rec_int = QtWidgets.QDoubleSpinBox()
        self.rec_int.setRange(0.2, 600)
        self.rec_int.setValue(2.0)
        self.rec_int.setSuffix(" s")
        row.addWidget(self.rec_cb)
        row.addWidget(self.rec_int)
        g.addLayout(row)
        pl.addStretch(1)

        self.statusBar().setStyleSheet("color:#8b949e;")
        self.fps_label = QtWidgets.QLabel()
        self.statusBar().addPermanentWidget(self.fps_label)
        self.status("Keys: L lesson · Space freeze · 1–4 save · B auto-fit · I infrared · "
                    f"W wavenumber · D dark · S save · F full screen · H hide panel · "
                    f"{camera.ZOOM_KEYS} +/− text size")
        self.set_axis_mode(self.wn)
        self.on_uncorr(False)

    def group(self, parent_layout, title):
        box = QtWidgets.QGroupBox(title)
        lay = QtWidgets.QVBoxLayout(box)
        lay.setSpacing(6)
        parent_layout.addWidget(box)
        return lay

    def labeled(self, layout, text, w):
        row = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        lab = QtWidgets.QLabel(text)
        lab.setMinimumWidth(110)
        h.addWidget(lab)
        h.addWidget(w, 1)
        layout.addWidget(row)
        return row

    def button(self, text, slot):
        b = QtWidgets.QPushButton(text)
        b.setFocusPolicy(QtCore.Qt.NoFocus)
        b.clicked.connect(slot)
        return b

    def check(self, text, value, slot):
        c = QtWidgets.QCheckBox(text)
        c.setChecked(value)
        c.setFocusPolicy(QtCore.Qt.NoFocus)
        c.toggled.connect(slot)
        return c

    def slider(self, lo, hi, val, slot):
        s = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        s.setRange(lo, hi)
        s.setValue(val)
        s.setFocusPolicy(QtCore.Qt.NoFocus)
        s.valueChanged.connect(slot)
        return s

    def dspin(self, lo, hi, val, slot):
        s = QtWidgets.QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(0)
        s.setSingleStep(10)
        s.setValue(val)
        s.valueChanged.connect(slot)
        return s

    def build_shortcuts(self):
        def sc(key, fn):
            return QtGui.QShortcut(QtGui.QKeySequence(key), self, activated=fn)
        sc("Space", lambda: self.freeze_btn.click())
        for i, name in enumerate(REF_COLORS):
            sc(str(i + 1), lambda n=name: self.save_ref(n))
        sc("B", lambda: self.autofit_cb.toggle())
        sc("I", lambda: self.ir_cb.toggle())
        sc("D", self.capture_dark)
        sc("S", self.save_csv)
        sc("F", self.toggle_fullscreen)
        sc("Escape", lambda: self.showNormal() if self.isFullScreen() else None)
        sc("H", self.toggle_panel)
        sc("L", self.toggle_lesson)
        sc("E", self.auto_exposure)
        sc("W", lambda: self.axis_combo.setCurrentIndex(1 - self.axis_combo.currentIndex()))
        self.lesson_shortcuts = [sc("Return", self.lesson_reveal), sc("Enter", self.lesson_reveal),
                                 sc("Right", self.lesson_next), sc("Left", self.lesson_back)]
        for k in self.lesson_shortcuts:
            k.setEnabled(False)
        sc(QtGui.QKeySequence.ZoomIn, lambda: self.apply_scale(self.ui_scale + 0.1))
        sc("Ctrl+=", lambda: self.apply_scale(self.ui_scale + 0.1))
        sc(QtGui.QKeySequence.ZoomOut, lambda: self.apply_scale(self.ui_scale - 0.1))
        sc("Ctrl+0", lambda: self.apply_scale(1.0))

    def status(self, msg, ms=0):
        self.statusBar().showMessage(msg, ms)

    # ---------------- sources ----------------
    def start_source(self):
        if self.source is not None:
            self.source.stop()
            self.source = None
        self.raw_hist.clear()
        self.last_seq = -1
        self.frame = None
        name = self.src_combo.currentText()
        res = self.res_combo.currentText()
        fmt = self.fmt_combo.currentText()
        self.cfg["source"], self.cfg["resolution"], self.cfg["format"] = name, res, fmt
        self.save_config()
        self.exp_scan = None
        self.exp_btn.setEnabled(True)
        self.sim_row.setVisible(name == "Simulator")
        if name != "Simulator":
            name = self.refresh_cameras(name)
        if name == "Simulator":
            self.source = SimulatedSource(self.wl_of_raw_columns, self.sim_combo.currentText())
        else:
            size = tuple(int(v) for v in res.split("x")) if "x" in res else None
            self.source = CameraSource(self.cameras[name], size, fmt)
            self.source.failed.connect(lambda m: self.status("⚠ " + m))
            if self.source.exposure_supported:
                self.source.set_exposure(self.cfg["exposure"])
        self.exp_group.setVisible(bool(getattr(self.source, "exposure_supported", False)))
        self.source.start()
        self.status(f"Started {name}", 3000)

    # ---------------- exposure ----------------
    def set_exposure(self, value):
        """value in camera units, or None for the camera's own auto-exposure."""
        if not getattr(self.source, "exposure_supported", False):
            return
        self.exp_scan = None
        self.exp_btn.setEnabled(True)
        self.source.set_exposure(value)
        self.cfg["exposure"] = value
        self.save_config()
        self.exp_auto_cb.blockSignals(True)
        self.exp_auto_cb.setChecked(value is None)
        self.exp_auto_cb.blockSignals(False)
        if value is not None:
            self.exp_spin.setValue(int(value))
        self.exp_spin.setEnabled(value is not None)
        self.raw_hist.clear()

    def auto_exposure(self):
        if not getattr(self.source, "exposure_supported", False) or not camera.EXPOSURE_STEPS:
            self.status("Exposure can't be set from the app on this system.", 4000)
            return
        if self.exp_scan is None:
            self.exp_scan = ExposureScan(self.source)
            self.exp_btn.setEnabled(False)
            self.status(self.exp_scan.progress)

    def _exp_measure(self, band):
        """Called from tick() while a scan is running."""
        done = self.exp_scan.feed(band)
        if not done:
            self.status(self.exp_scan.progress)
            return
        value, msg = done
        self.set_exposure(value)
        self.status(msg, 8000)

    def refresh_cameras(self, name):
        """Re-list cameras (Linux renumbers them after a re-plug) and keep the chosen one
        selected by name. Returns the label to use."""
        self.cameras = dict(camera.list_cameras())
        name = camera.preferred_camera(list(self.cameras.items()), name) or "Simulator"
        self.src_combo.blockSignals(True)
        self.src_combo.clear()
        self.src_combo.addItems(list(self.cameras) + ["Simulator"])
        self.src_combo.setCurrentText(name)
        self.src_combo.blockSignals(False)
        self.cfg["source"] = name
        return name

    def on_sim_lamp(self, lamp):
        self.cfg["sim_lamp"] = lamp
        self.save_config()
        if isinstance(self.source, SimulatedSource):
            self.source.lamp = lamp
            self.raw_hist.clear()

    # ---------------- calibration helpers ----------------
    def cal_coeffs(self, W):
        pts = np.array(self.cfg["cal_points"], dtype=float)
        px, nm = pts[:, 0], pts[:, 1]
        cw = self.cfg.get("cal_width")
        if cw and cw != W:
            px = px * (W / cw)
        # A quadratic fitted to lines that only cover the visible extrapolates badly into
        # the infrared, so use a straight line unless the lines span at least 300 nm.
        deg = 2 if len(px) >= 4 and np.ptp(nm) >= 300 else 1
        return np.polyfit(px, nm, min(deg, len(px) - 1))

    def wavelengths(self, W):
        key = (W, json.dumps(self.cfg["cal_points"]), self.cfg.get("cal_width"))
        if self._wl_cache[0] == key:
            return self._wl_cache[1]
        wl = np.polyval(self.cal_coeffs(W), np.arange(W, dtype=float))
        # A quadratic can fold back outside the calibrated range; drop that part.
        d = np.diff(wl)
        sign = np.sign(np.median(d))
        bad = np.concatenate([[False], d * sign <= 0])
        if bad.any():
            mid = W // 2
            wl = wl.copy()
            left_bad = np.nonzero(bad[:mid])[0]
            right_bad = np.nonzero(bad[mid:])[0]
            if left_bad.size:
                wl[: left_bad[-1]] = np.nan
            if right_bad.size:
                wl[mid + right_bad[0]:] = np.nan
        wl[(wl < 250) | (wl > 1200)] = np.nan
        self._wl_cache = (key, wl)
        return wl

    def wl_of_raw_columns(self, W):
        wl = self.wavelengths(W)
        return wl[::-1] if self.cfg["flip"] else wl

    def response_on(self, wl):
        resp = self.cfg.get("response")
        if not resp:
            return None
        rw, rr = np.array(resp["wl"]), np.array(resp["r"])
        r = np.interp(wl, rw, rr, left=np.nan, right=np.nan)
        # Too insensitive to trust. In the near-IR the threshold is higher: there the
        # first-order signal is weak and second-order light from the blue (λ/2) adds a
        # false excess, which on the tested unit grew to +30–60 % beyond ~920 nm.
        r[(r < 0.03) | ((wl > 700) & (r < 0.1))] = np.nan
        return r

    # ---------------- processing ----------------
    def roi_rows(self, H):
        c = self.roi_c.value() / 1000 * H
        h = max(1, self.roi_h.value() / 1000 * H)
        r0 = int(np.clip(c - h / 2, 0, H - 1))
        r1 = int(np.clip(c + h / 2, r0 + 1, H))
        return r0, r1

    def tick(self):
        src = self.source
        if src is None or src.latest is None or src.seq == self.last_seq:
            return
        self.last_seq = src.seq
        frame = src.latest
        self.frame = frame
        H = frame.shape[0]
        r0, r1 = self.roi_rows(H)
        band = frame[r0:r1]
        self.saturated = bool((band.max(axis=2) >= SATURATION).mean(axis=0).max() > 0.25)
        if src.seq % 5 == 0:
            self.stray = stray_fraction(frame, r0, r1)

        self.fps_count += 1
        now = time.time()
        if now - self.fps_time > 1:
            self.fps = self.fps_count / (now - self.fps_time)
            self.fps_count, self.fps_time = 0, now
            self.fps_label.setText(f"{frame.shape[1]}×{H}  ·  {self.fps:.0f} fps")

        if self.fps_count % 2 == 0 or self.frozen:
            self.preview.show_frame(frame, (r0, r1), self.saturated)

        if self.exp_scan is not None:
            self._exp_measure(band)
            return  # don't average frames taken at the trial exposures
        if self.frozen:
            return
        raw = band.astype(np.float32).mean(axis=(0, 2))
        if self.cfg["flip"]:
            raw = raw[::-1]
        if self.raw_hist and len(self.raw_hist[0]) != len(raw):
            self.raw_hist.clear()
        self.raw_hist.append(raw)
        self.raw = np.mean(self.raw_hist, axis=0)
        self.process()

    def process(self):
        raw = self.raw
        W = len(raw)
        self.wl = self.wavelengths(W)
        sig = raw - self.dark if self.dark is not None and len(self.dark) == W else raw - raw.min()
        sig = np.clip(sig, 0, None)
        self.sig = sig
        corr, self.outside = apply_response(self.wl, sig, self.response_on(self.wl))
        corr[~np.isfinite(self.wl)] = np.nan
        self.corr = corr

        def normalise(y):
            m = np.isfinite(y) & np.isfinite(self.wl) & (self.wl >= VIEW_MIN) & (self.wl <= VIEW_MAX)
            if m.sum() < 5:
                return y * np.nan
            ys = np.convolve(np.nan_to_num(y), np.ones(5) / 5, mode="same")
            peak = ys[m].max()
            return y / peak if peak > 0 else y * 0

        self.norm = normalise(corr)
        self.uncorr_norm = normalise(np.where(np.isfinite(self.wl), sig, np.nan))

        weak = np.nanmax(sig) < 8 if sig.size else True
        self.weak = weak
        warn = ("⚠ SATURATED: move the lamp back or add the diffuser paper" if self.saturated
                else "Signal weak: aim at the light" if weak
                else STRAY_MSG if self.stray > STRAY_LIMIT
                else OUTSIDE_MSG if self.outside
                else BAND_MOVED_MSG if band_moved(self.cfg) else "")
        self.readout.warn.setText(warn)

        m = np.isfinite(self.wl) & np.isfinite(self.norm)
        x, y = self.wl[m], self.norm[m]
        self.live_curve.setData(self.X(x), y * self.jac(x) * self.disp_scale)
        if self.uncorr_cb.isChecked():
            mu = np.isfinite(self.wl) & np.isfinite(self.uncorr_norm)
            xu, yu = self.wl[mu], self.uncorr_norm[mu] * self.jac(self.wl[mu])
            self.uncorr_curve.setData(self.X(xu), yu / max(np.nanmax(yu), 1e-12) if yu.size else yu)

        now = time.time()
        if now - self.last_fit_time > 0.1 or self.frozen:
            self.last_fit_time = now
            self.update_fit(x, y, weak)

    def update_fit(self, x, y, weak):
        lo, hi = self.fit_min.value(), self.fit_max.value()
        fit = None if weak else fit_blackbody(x, y, lo, hi)
        self.fit = fit
        self.cct = self.meas_color = None
        if (not weak and self.cfg.get("response") and not self.outside
                and mostly_visible(x, y)):
            xyz = spectrum_xyz(x, y)
            if xyz is not None:
                self.cct, self.meas_color = cct_mccamy(xyz), xyz_to_qcolor(xyz)
        manual = not self.autofit_cb.isChecked()
        if manual:
            T = float(self.t_slider.value())
            if weak:  # no light: just draw Planck's curve (scaled to peak at 1 below)
                A = 1.0
            else:
                A = amplitude_for(x, y, T, lo, hi)
        else:
            T = fit["T"] if fit else None
            A = fit["A"] if fit else None

        ir = self.ir_cb.isChecked()
        pw = self.view_wl()
        self.disp_scale = 1.0
        if T is not None and A is not None and A > 0 and (ir or (manual and weak)):
            # scale so that Planck's curve peaks at 1 within the view
            self.disp_scale = 1.0 / np.nanmax(A * planck(pw, T) * self.jac(pw))
        elif self.wn and y.size:
            self.disp_scale = 1.0 / max(np.nanmax(y * self.jac(x)), 1e-12)
        self.live_curve.setData(self.X(x), y * self.jac(x) * self.disp_scale)

        if self.hidden:
            self.planck_curve.setData([], [])
            self.wien_line.hide()
            self.readout.set_hidden()
            self.update_annotations(None)
            return

        if T is None or A is None:
            self.planck_curve.setData([], [])
            self.wien_line.hide()
            self.readout.set_temperature(None, False)
            self.readout.set_verdict(None)
            self.update_annotations(None)
            return

        good = fit is not None and fit["r2"] >= 0.97
        xr = self.plot.getPlotItem().vb.viewRange()[0]
        self.planck_curve.setData(self.X(pw), A * self.disp_scale * planck(pw, T) * self.jac(pw))
        if self.wn:
            lx = WN_PEAK * T
            self.wien_line.label.setFormat(f"peak {lx:,.0f} cm⁻¹")
        else:
            lx = wien_peak_nm(T)
            self.wien_line.label.setFormat(f"peak {lx:.0f} nm")
        self.wien_line.setValue(lx)
        self.wien_line.setVisible(bool((good or manual) and xr[0] <= lx <= xr[1]))
        self.readout.set_temperature(T, good, manual, self.cct, self.meas_color)
        self.readout.set_verdict(None if manual and weak else fit, manual)
        self.update_annotations(fit if fit and fit["r2"] < 0.85 else None, x, y)

        if fit and not manual:
            self.t_hist.append((time.time() - self.t0, fit["T"] if fit["r2"] > 0.85 else np.nan))
            t, temps = np.array(self.t_hist).T
            self.t_curve.setData(t, temps, connect="finite")

    def update_annotations(self, fit, x=None, y=None):
        """Label lines and bands of non-thermal spectra on the plot."""
        pi = self.plot.getPlotItem()
        feats = find_features(x, y) if fit is not None else []
        while len(self.annot_items) < len(feats):
            t = pg.TextItem("", anchor=(0.5, 1))
            t.setZValue(20)
            pi.addItem(t, ignoreBounds=True)
            self.annot_items.append(t)
        for i, item in enumerate(self.annot_items):
            if i >= len(feats):
                item.hide()
                continue
            wl, h, label = feats[i]
            r, g, b = wavelength_to_rgb(wl)
            col = QtGui.QColor.fromRgbF(0.45 + 0.55 * r, 0.45 + 0.55 * g, 0.45 + 0.55 * b)
            item.setText(label, color=col)
            item.setFont(_font(13 * self.ui_scale, True))
            y = h * self.disp_scale * float(self.jac(np.array([wl]))[0])
            xp = float(self.X(np.array([wl]))[0])
            if y > 0.9:  # tall peak: put the label beside it rather than above
                xr = self.plot.getPlotItem().vb.viewRange()[0]
                item.setAnchor((0, 0.5))
                item.setPos(xp + 0.02 * (xr[1] - xr[0]), y * 0.85)
            else:
                item.setAnchor((0.5, 1))
                item.setPos(xp, y + 0.015)
            item.show()

    def on_hover(self, pos):
        vb = self.plot.getPlotItem().vb
        if not vb.sceneBoundingRect().contains(pos):
            self.hover_line.hide()
            self.hover_text.hide()
            return
        x = vb.mapSceneToView(pos).x()
        wl = 1e7 / x if self.wn and x > 0 else x
        r, g, b = wavelength_to_rgb(wl)
        col = QtGui.QColor.fromRgbF(r, g, b) if VIS_MIN <= wl <= VIS_MAX else QtGui.QColor("#8b949e")
        self.hover_line.setValue(x)
        text = (f"{x:,.0f} cm⁻¹ = {wl:.0f} nm" if self.wn else f"{wl:.0f} nm") + f"  ·  {colour_name(wl)}"
        self.hover_text.setText(text, color=col)
        xr = vb.viewRange()[0]
        right_side = x > xr[0] + 0.7 * (xr[1] - xr[0])
        self.hover_text.setAnchor((1, 0) if right_side else (0, 0))
        self.hover_text.setPos(x, 1.08)
        self.hover_line.show()
        self.hover_text.show()

    # ---------------- presentation ----------------
    def apply_scale(self, s):
        s = float(np.clip(round(s, 2), 0.7, 2.5))
        self.ui_scale = s
        self.cfg["ui_scale"] = s
        self.readout.apply_scale(s)
        self.lesson.apply_scale(s)
        for pi, k in ((self.plot.getPlotItem(), 1.0), (self.tplot.getPlotItem(), 0.8)):
            for ax in ("bottom", "left"):
                pi.getAxis(ax).setStyle(tickFont=_font(14 * s * k))
                pi.getAxis(ax).label.setFont(_font(15 * s * k))
        for it in (self.vis_label, self.ir_label, self.strip_ir, self.hover_text):
            it.setFont(_font(13 * s))
        self.wien_line.label.setFont(_font(13 * s))
        for _, label in self.legend.items:
            label.setText(label.text, size=f"{int(14 * s)}px")
        self.save_config()

    def toggle_panel(self):
        panel = self.lesson if self.lesson_active else self.panel
        panel.setVisible(not panel.isVisible())

    # ---------------- lesson mode ----------------
    def toggle_lesson(self):
        for k in self.lesson_shortcuts:
            k.setEnabled(not self.lesson_active)
        if self.lesson_active:
            self.lesson_active = False
            self.hidden = False
            self.preview_home.insertWidget(0, self.preview)
            self.lesson.hide()
            self.panel.show()
            ir, fam, auto = self._pre_lesson_view
            self.ir_cb.setChecked(ir)
            self.family_cb.setChecked(fam)
            self.autofit_cb.setChecked(auto)
            self.refit()
            self.status("Lesson ended.", 3000)
        else:
            self.lesson_active = True
            self._pre_lesson_view = (self.ir_cb.isChecked(), self.family_cb.isChecked(),
                                     self.autofit_cb.isChecked())
            self.lesson.preview_slot.addWidget(self.preview)
            self.panel.hide()
            self.lesson.show()
            self.lesson_step = 0
            self.lesson_revealed = set()
            self.apply_lesson_step()
            self.status("Lesson: Enter = reveal / next · ← → = steps · L = exit", 6000)

    def apply_lesson_step(self):
        i = self.lesson_step
        st = LESSON[i]
        self.ir_cb.setChecked(bool(st.get("ir")))
        self.family_cb.setChecked(bool(st.get("family")))
        self.autofit_cb.setChecked(not st.get("manual"))
        revealed = not st.get("capture") or i in self.lesson_revealed
        self.hidden = not revealed
        self.lesson.show_step(i, revealed, self.refs)
        self.refit()

    def lesson_next(self):
        if self.lesson_active and self.lesson_step + 1 < len(LESSON):
            self.lesson_step += 1
            self.apply_lesson_step()

    def lesson_back(self):
        if self.lesson_active and self.lesson_step > 0:
            self.lesson_step -= 1
            self.apply_lesson_step()

    def lesson_reveal(self):
        if not self.lesson_active:
            return
        i = self.lesson_step
        st = LESSON[i]
        if st.get("capture") and i not in self.lesson_revealed:
            if self.norm is None or self.weak:
                self.status("⚠ No light detected: point the spectrometer at the bulb first.", 4000)
                return
            self.hidden = False
            self.refit()
            self.save_ref(st["capture"])
            self.lesson_revealed.add(i)
            self.lesson.show_step(i, True, self.refs)
        elif i + 1 < len(LESSON):
            self.lesson_next()
        else:
            self.toggle_lesson()

    # ---------------- controls ----------------
    def on_roi(self, _=None):
        self.cfg["roi_center"] = self.roi_c.value() / 1000
        self.cfg["roi_height"] = self.roi_h.value() / 1000
        self.raw_hist.clear()
        self.save_config()

    def on_preview_click(self, frac):
        if response_band(self.cfg):  # the response only holds for its own rows
            self.status("The band is locked to the response calibration. Clear the response "
                        "to move it.", 5000)
            return
        self.roi_c.setValue(int(frac * 1000))

    def auto_band(self):
        rb = response_band(self.cfg)
        if rb:  # the response only holds for the rows it was measured on
            self.roi_c.setValue(int(round(rb[0] * 1000)))
            self.roi_h.setValue(int(round(rb[1] * 1000)))
            self.cfg["roi_center"], self.cfg["roi_height"] = rb
            self.save_config()
            self.status("Band set to where the response calibration was measured. To search "
                        "for it again, clear the response first.", 6000)
            return
        if self.frame is None:
            return
        found = band_profile(self.frame, self.wl_of_raw_columns(self.frame.shape[1]))
        if found is None:
            self.status("⚠ No spectrum found: point at a lamp (press E if it's dim) and try again.", 6000)
            return
        prof, half, i = found
        # contiguous run around the peak
        top, bot = i, i
        while top > 0 and prof[top - 1] >= half:
            top -= 1
        while bot < len(prof) - 1 and prof[bot + 1] >= half:
            bot += 1
        Hh = len(prof)
        self.roi_c.setValue(int((top + bot) / 2 / Hh * 1000))
        self.roi_h.setValue(int(max(bot - top, 2) * 0.9 / Hh * 1000))
        self.status(f"Band found at rows {top}–{bot}", 3000)

    def on_flip(self, v):
        # keep the wavelength calibration attached to the same physical pixels
        W = self.cfg.get("cal_width") or (len(self.raw) if self.raw is not None else None)
        if W:
            self.cfg["cal_points"] = [[W - 1 - px, nm] for px, nm in self.cfg["cal_points"]]
            self.cfg["cal_width"] = W
        self.cfg["flip"] = bool(v)
        self.dark = None
        self.raw_hist.clear()
        self.save_config()

    def on_avg(self, v):
        self.cfg["average"] = v
        self.raw_hist = deque(self.raw_hist, maxlen=v)
        self.save_config()

    def capture_dark(self):
        if self.raw is None:
            return
        self.dark = self.raw.copy()
        self.status("Dark frame captured — it will be subtracted from now on.", 4000)

    def clear_dark(self):
        self.dark = None
        self.status("Dark frame cleared.", 3000)

    def toggle_freeze(self):
        self.frozen = self.freeze_btn.isChecked()
        self.frozen_text.setText("❄ FROZEN" if self.frozen else "")
        self.update_view_range()

    def on_autofit(self, v):
        self.t_slider.setEnabled(not v)
        if not v and self.fit:
            self.t_slider.setValue(int(round(self.fit["T"] / 50) * 50))
        self.refit()

    def on_manual_t(self, v):
        self.t_slider_label.setText(f"{v} K")
        self.refit()

    def on_fit_range(self, _=None):
        lo, hi = self.fit_min.value(), self.fit_max.value()
        if hi - lo < 20:
            return
        self.cfg["fit_min"], self.cfg["fit_max"] = lo, hi
        self.fit_region.blockSignals(True)
        self.fit_region.setRegion(sorted(self.X(np.array([lo, hi]))))
        self.fit_region.blockSignals(False)
        self.save_config()
        self.refit()

    def on_fit_region_dragged(self):
        lo, hi = sorted(1e7 / np.array(self.fit_region.getRegion()) if self.wn
                        else self.fit_region.getRegion())
        self.fit_min.setValue(round(lo))
        self.fit_max.setValue(round(hi))

    def on_uncorr(self, v):
        if v:
            self.plot.getPlotItem().addItem(self.uncorr_curve)
        else:
            self.plot.getPlotItem().removeItem(self.uncorr_curve)

    def refit(self):
        if self.norm is not None and self.wl is not None:
            m = np.isfinite(self.wl) & np.isfinite(self.norm)
            self.update_fit(self.wl[m], self.norm[m], self.weak)
        else:
            self.update_fit(np.array([]), np.array([]), True)

    # ---------------- x-axis: wavelength or wavenumber ----------------
    @property
    def wn(self):
        return bool(self.cfg.get("wavenumber"))

    def X(self, wl):
        """Plot x-coordinate for wavelengths in nm (cm⁻¹ in wavenumber mode)."""
        wl = np.asarray(wl, dtype=float)
        return 1e7 / wl if self.wn else wl

    def jac(self, wl):
        """Factor turning intensity per nm into intensity per cm⁻¹ (∝ λ²)."""
        wl = np.asarray(wl, dtype=float)
        return (wl / 1000.0) ** 2 if self.wn else np.ones_like(wl)

    def view_wl(self, n=600):
        """Wavelengths (nm) spanning the visible plot range, evenly spaced on the x-axis."""
        xr = self.plot.getPlotItem().vb.viewRange()[0]
        x = np.linspace(xr[0], xr[1], n)
        wl = 1e7 / np.clip(x, 1.0, None) if self.wn else x
        return wl[(wl >= 250) & (wl <= 1e5)]

    def set_axis_mode(self, wavenumber):
        self.cfg["wavenumber"] = bool(wavenumber)
        self.readout.wavenumber = self.wn
        self.save_config()
        pi = self.plot.getPlotItem()
        if self.wn:
            pi.setLabel("bottom", "Wavenumber (cm⁻¹)")
            pi.setLabel("left", "Relative intensity per cm⁻¹")
        else:
            pi.setLabel("bottom", "Wavelength", units="nm")
            pi.setLabel("left", "Relative intensity")
        self.update_view_range()

    def update_strip(self, x0, x1):
        """Rainbow strip under the axis and the colour fill of the live curve."""
        xs = np.linspace(x0, x1, 1200)
        wl = 1e7 / xs if self.wn else xs
        strip = np.array([wavelength_to_rgb(w) for w in wl])
        strip[wl > 780] = (0.16, 0.06, 0.06)
        strip[wl < VIS_MIN] = (0.12, 0.06, 0.2)
        self.strip.setImage((strip[:, None, :] * 255).astype(np.uint8))
        self.strip.setRect(QtCore.QRectF(x0, -0.075, x1 - x0, 0.05))
        self.strip_ir.setAnchor((0, 0.5))
        if self.wn:  # infrared is on the left: start the label at the left edge
            self.strip_ir.setPos(x0 + 0.005 * (x1 - x0), -0.05)
        else:
            self.strip_ir.setPos(800.0, -0.05)
        a, b = sorted(self.X(np.array([VIS_MIN, 780.0])))
        grad = QtGui.QLinearGradient(QtCore.QPointF(a, 0), QtCore.QPointF(b, 0))
        for i in range(81):
            xx = a + i * (b - a) / 80
            r, g, bl = wavelength_to_rgb(1e7 / xx if self.wn else xx)
            grad.setColorAt(i / 80, QtGui.QColor.fromRgbF(r, g, bl, 0.85))
        self.live_curve.setBrush(QtGui.QBrush(grad))

    def update_view_range(self, _=None):
        pi = self.plot.getPlotItem()
        xmax = 2000 if self.ir_cb.isChecked() else VIEW_MAX
        x0, x1 = sorted(self.X(np.array([VIEW_MIN, xmax])))
        pi.setXRange(x0, x1, padding=0)
        self.vis_label.setPos(float(self.X(np.array([(VIS_MIN + VIS_MAX) / 2]))[0]), 1.14)
        self.vis_region.setRegion(sorted(self.X(np.array([VIS_MIN, VIS_MAX]))))
        lo, hi = self.cfg["fit_min"], self.cfg["fit_max"]
        self.fit_region.blockSignals(True)
        self.fit_region.setRegion(sorted(self.X(np.array([lo, hi]))))
        self.fit_region.blockSignals(False)
        edge = float(self.X(np.array([VIS_MAX]))[0])
        if self.wn:  # infrared is at low wavenumbers, i.e. on the left
            self.ir_label.setText("←  infrared")
            self.ir_label.setAnchor((1, 0))
            self.ir_label.setPos(edge - 0.01 * (x1 - x0), 1.14)
        else:
            self.ir_label.setText("infrared  →")
            self.ir_label.setAnchor((0, 0))
            self.ir_label.setPos(edge + 0.01 * (x1 - x0), 1.14)
        self.frozen_text.setPos(x0 + 0.01 * (x1 - x0), 1.14)
        self.update_strip(x0, x1)
        self.update_family()
        self.refit()
        self.update_ref_scaling()

    def ref_scale(self, ref):
        fit = ref["fit"]
        if self.ir_cb.isChecked() and fit and fit["r2"] >= 0.85 and fit["A"] > 0:
            pw = self.view_wl()
            return 1.0 / np.nanmax(fit["A"] * planck(pw, fit["T"]) * self.jac(pw))
        if self.wn:
            return 1.0 / max(np.nanmax(ref["y"] * self.jac(ref["wl"])), 1e-12)
        return 1.0

    def update_ref_scaling(self):
        for ref in self.refs.values():
            ref["item"].setData(self.X(ref["wl"]),
                                ref["y"] * self.jac(ref["wl"]) * self.ref_scale(ref))

    def update_family(self, _=None):
        pi = self.plot.getPlotItem()
        for it in self.family_items:
            pi.removeItem(it)
        self.family_items = []
        if not self.family_cb.isChecked():
            return
        wl = self.view_wl(400)
        x = self.X(wl)
        for T in (2000, 3000, 4000, 5500, 7500):
            y = planck(wl, T) * self.jac(wl)
            y = y / y.max()
            c = blackbody_srgb(T)
            c.setAlpha(170)
            item = pg.PlotDataItem(x, y, pen=pg.mkPen(c, width=1.5, style=QtCore.Qt.DashDotLine))
            lab = pg.TextItem(f"{T} K", color=c, anchor=(0.5, 1))
            i = int(np.argmax(y))
            lab.setPos(x[i], y[i] + 0.01)
            for it in (item, lab):
                pi.addItem(it, ignoreBounds=True)
                self.family_items.append(it)

    # ---------------- references ----------------
    def save_ref(self, name):
        if self.norm is None:
            return
        m = np.isfinite(self.wl) & np.isfinite(self.norm)
        if m.sum() < 5:
            return
        if name in self.refs:
            self.remove_ref_named(name)
        color = (REF_COLORS.get(name) or LESSON_COLORS.get(name)
                 or EXTRA_COLORS[len(self.refs) % len(EXTRA_COLORS)])
        fit = self.fit
        label = name
        if fit:
            label += (f"  {fit['T']:,.0f} K ✓" if fit["r2"] >= 0.85 else "  not thermal ✗")
        item = pg.PlotDataItem(self.wl[m], self.norm[m], pen=pg.mkPen(color, width=2),
                               name=label)
        item.setZValue(3)
        self.plot.getPlotItem().addItem(item)
        self.refs[name] = {"wl": self.wl[m].copy(), "y": self.norm[m].copy(), "item": item,
                           "fit": fit, "raw": self.raw.copy(), "corr": self.corr.copy(),
                           "wl_full": self.wl.copy(), "norm_full": self.norm.copy(),
                           "color": color, "cct": self.cct}
        self.update_ref_scaling()
        li = QtWidgets.QListWidgetItem(label)
        li.setData(QtCore.Qt.UserRole, name)
        li.setFlags(li.flags() | QtCore.Qt.ItemIsUserCheckable)
        li.setCheckState(QtCore.Qt.Checked)
        li.setForeground(QtGui.QColor(color))
        self.ref_list.addItem(li)
        self.apply_scale(self.ui_scale)  # size the new legend entry
        self.status(f"Saved “{name}”", 3000)

    def save_ref_custom(self):
        name, ok = QtWidgets.QInputDialog.getText(self, "Save spectrum", "Label:")
        if ok and name.strip():
            self.save_ref(name.strip())

    def on_ref_toggled(self, li):
        name = li.data(QtCore.Qt.UserRole)
        if name in self.refs:
            self.refs[name]["item"].setVisible(li.checkState() == QtCore.Qt.Checked)

    def remove_ref_named(self, name):
        ref = self.refs.pop(name)
        self.plot.getPlotItem().removeItem(ref["item"])
        self.legend.removeItem(ref["item"])
        for i in range(self.ref_list.count()):
            if self.ref_list.item(i).data(QtCore.Qt.UserRole) == name:
                self.ref_list.takeItem(i)
                break

    def remove_ref(self):
        li = self.ref_list.currentItem()
        if li:
            self.remove_ref_named(li.data(QtCore.Qt.UserRole))

    def clear_refs(self):
        for name in list(self.refs):
            self.remove_ref_named(name)

    # ---------------- calibration ----------------
    def open_calibration(self):
        def get_raw():
            return None if self.raw is None else (self.raw - (self.dark if self.dark is not None
                                                              and len(self.dark) == len(self.raw)
                                                              else self.raw.min()))
        dlg = CalibrationDialog(self, get_raw, self.scaled_cal_points())
        if dlg.exec() == QtWidgets.QDialog.Accepted:
            pts = dlg.points()
            if len(pts) >= 2:
                self.cfg["cal_points"] = pts
                self.cfg["cal_width"] = len(self.raw) if self.raw is not None else None
                self.save_config()
                self.status(f"Wavelength calibration saved ({len(pts)} lines).", 4000)

    def quick_calibrate(self):
        if self.raw is None:
            return
        y = self.raw - (self.dark if self.dark is not None and len(self.dark) == len(self.raw)
                        else self.raw.min())
        if np.max(y) < 20:
            self.status("⚠ The spectrum is too weak to calibrate. Point the slit at the CFL "
                        "and press E (Auto-set exposure) first.", 8000)
            return
        if self.saturated:
            self.status("⚠ The spectrum is saturated, so line positions can't be trusted. "
                        "Press E or move the CFL back, then calibrate.", 8000)
            return
        pts = auto_calibrate(y)
        if pts and not self.confirm_direction(pts):
            return
        if not pts:
            self.status("⚠ Couldn't recognise fluorescent lines: point at the CFL "
                        "(not saturated) or use “Calibrate by hand…”.", 8000)
            return
        self.cfg["cal_points"] = pts
        self.cfg["cal_width"] = len(self.raw)
        self.save_config()
        self.status("Calibrated from " + ", ".join(f"{nm:.0f}" for _, nm in pts) + " nm lines.", 6000)

    def confirm_direction(self, pts):
        """Ask before accepting a calibration that runs the opposite way to the current one
        (a sign of misidentified lines, unless this is a different spectrometer)."""
        W = len(self.raw)
        old = np.polyval(np.polyder(self.cal_coeffs(W)), W / 2)
        p = np.array(pts)
        new = np.polyfit(p[:, 0], p[:, 1], 1)[0]  # pts are in pixels of the current width
        if np.sign(old) == np.sign(new):
            return True
        ans = QtWidgets.QMessageBox.question(
            self, "Calibration runs the other way",
            "The lines found would put blue on the other side of the camera image from the "
            "current calibration. That usually means the lines were misidentified "
            "(for example a saturated or unusually bright lamp).\n\n"
            "Only accept this if you have changed to a different spectrometer.\n\nAccept it?")
        return ans == QtWidgets.QMessageBox.Yes

    def scaled_cal_points(self):
        cw = self.cfg.get("cal_width")
        W = len(self.raw) if self.raw is not None else cw
        s = (W / cw) if cw and W else 1.0
        return [[px * s, nm] for px, nm in self.cfg["cal_points"]]

    def set_response(self):
        if self.sig is None or self.wl is None:
            return
        if self.stray > STRAY_LIMIT:
            self.status(STRAY_MSG, 8000)
            return
        if self.saturated:
            self.status("⚠ The spectrum is saturated. Lower the exposure (E) or move the "
                        "lamp back before setting the response.", 8000)
            return
        T = float(self.ref_t.value())
        resp = response_from(self.wl, self.sig, T)
        if resp is None:
            self.status("⚠ The spectrum is too weak to set the response. Aim at the lamp "
                        "and set the exposure first.", 8000)
            return
        resp["roi"] = [self.cfg["roi_center"], self.cfg["roi_height"]]
        self.cfg["response"] = resp
        self.cfg["ref_temp"] = T
        self.save_config()
        self.update_resp_label()
        self.status(f"Instrument response set using a {T:.0f} K reference lamp.", 5000)

    def clear_response(self):
        self.cfg["response"] = None
        self.save_config()
        self.update_resp_label()

    def update_resp_label(self):
        resp = self.cfg.get("response")
        if resp:
            self.resp_label.setText(f"Response correction ON (reference {resp['temp']:.0f} K). "
                                    "Spectra are divided by the camera's sensitivity.")
        else:
            self.resp_label.setText(
                "No response correction. Camera sensors are not equally sensitive to all "
                "colours, so first point at a bulb of known colour temperature (e.g. a "
                "halogen labelled 3000 K) and press “Set response”.")

    # ---------------- export ----------------
    def csv_text(self, label, raw, corr, wl, norm, fit):
        coeffs = self.cal_coeffs(len(raw))
        pts = np.array(self.scaled_cal_points())
        rms = "n/a"
        if len(pts) > len(coeffs):
            rms = f"{np.sqrt(np.mean((np.polyval(coeffs, pts[:, 0]) - pts[:, 1]) ** 2)):.3f}"
        lines = [
            f"# timestamp={datetime.now().isoformat()}",
            f"# label={label}",
            "# columns=pixel,wavelength_nm,intensity_raw,intensity_corrected,intensity_norm",
            f"# calibration_degree={len(coeffs) - 1}, rms_nm={rms}",
            f"# calibration_coeffs_highest_first=[{', '.join(f'{c:.10g}' for c in coeffs)}]",
        ]
        if fit:
            lines.append(f"# blackbody_fit_T_K={fit['T']:.1f}, r2={fit['r2']:.4f}")
        for i in range(len(raw)):
            lines.append(f"{i},{wl[i]:.4f},{raw[i]:.4f},{corr[i]:.6g},{norm[i]:.6g}")
        return "\n".join(lines) + "\n"

    def save_csv(self):
        if self.raw is None:
            return
        CSV_DIR.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        paths = []
        items = [("live", self.raw, self.corr, self.wl, self.norm, self.fit)]
        items += [(n, r["raw"], r["corr"], r["wl_full"], r["norm_full"], r["fit"])
                  for n, r in self.refs.items()]
        for label, raw, corr, wl, norm, fit in items:
            safe = "".join(ch if ch.isalnum() else "_" for ch in label)
            p = CSV_DIR / f"{stamp}_{safe}.csv"
            p.write_text(self.csv_text(label, raw, corr, wl, norm, fit))
            paths.append(p.name)
        self.status(f"Saved {len(paths)} file(s) to {CSV_DIR}", 5000)

    def save_png(self):
        CSV_DIR.mkdir(exist_ok=True)
        p = CSV_DIR / f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_screen.png"
        self.centralWidget().grab().save(str(p))
        self.status(f"Saved image {p}", 5000)

    def on_record(self, v):
        if v:
            self.record_dir = CSV_DIR / f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            self.record_dir.mkdir(parents=True, exist_ok=True)
            self.record_index = 0
            self.record_timer.start(int(self.rec_int.value() * 1000))
            self.status(f"Recording to {self.record_dir} (spectrum_N.csv)")
        else:
            self.record_timer.stop()
            self.status(f"Recorded {self.record_index} spectra to {self.record_dir}", 6000)

    def record_step(self):
        if self.raw is None:
            return
        p = self.record_dir / f"spectrum_{self.record_index}.csv"
        p.write_text(self.csv_text("record", self.raw, self.corr, self.wl, self.norm, self.fit))
        self.record_index += 1
        self.status(f"Recording… {self.record_index} spectra in {self.record_dir.name}")

    def toggle_fullscreen(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def closeEvent(self, ev):
        if self.source is not None:
            self.source.stop()
        self.save_config()
        super().closeEvent(ev)


def apply_dark_theme(app):
    app.setStyle("Fusion")
    pal = QtGui.QPalette()
    bg, base, text = QtGui.QColor("#0d1117"), QtGui.QColor("#161b22"), QtGui.QColor("#e6edf3")
    pal.setColor(QtGui.QPalette.Window, bg)
    pal.setColor(QtGui.QPalette.WindowText, text)
    pal.setColor(QtGui.QPalette.Base, base)
    pal.setColor(QtGui.QPalette.AlternateBase, bg)
    pal.setColor(QtGui.QPalette.Text, text)
    pal.setColor(QtGui.QPalette.Button, QtGui.QColor("#21262d"))
    pal.setColor(QtGui.QPalette.ButtonText, text)
    pal.setColor(QtGui.QPalette.Highlight, QtGui.QColor("#1f6feb"))
    pal.setColor(QtGui.QPalette.HighlightedText, QtGui.QColor("#ffffff"))
    pal.setColor(QtGui.QPalette.ToolTipBase, base)
    pal.setColor(QtGui.QPalette.ToolTipText, text)
    pal.setColor(QtGui.QPalette.PlaceholderText, QtGui.QColor("#6e7681"))
    pal.setColor(QtGui.QPalette.Disabled, QtGui.QPalette.Text, QtGui.QColor("#6e7681"))
    pal.setColor(QtGui.QPalette.Disabled, QtGui.QPalette.ButtonText, QtGui.QColor("#6e7681"))
    app.setPalette(pal)
    app.setStyleSheet("""
        QGroupBox { border:1px solid #30363d; border-radius:8px; margin-top:14px;
                    padding:8px 6px 6px 6px; font-weight:600; }
        QGroupBox::title { subcontrol-origin: margin; left:10px; padding:0 4px; color:#8b949e; }
        QPushButton { padding:5px 8px; border:1px solid #30363d; border-radius:6px;
                      background:#21262d; }
        QPushButton:hover { background:#30363d; }
        QPushButton:checked { background:#1f6feb; border-color:#1f6feb; }
    """)
    pg.setConfigOptions(antialias=True, background="#0d1117", foreground="#c9d1d9")


def main():
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName("Spectro Demo")
    apply_dark_theme(app)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
