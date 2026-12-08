#!/usr/bin/env python3
"""
Spectro Simple — a stripped-down live spectrum viewer (no lesson mode).

  * The plot shows a running average of the last ~10 s of frames. Old frames expire
    on their own, and the average restarts when the light changes a lot, so you can
    swap bulbs without touching anything.
  * W toggles the x-axis between wavelength (nm) and wavenumber (cm⁻¹).
  * A best-fit Planck (blackbody) curve gives the temperature of thermal sources.

Shares spectro_config.json (calibration, instrument response, band position) with
spectro_gui.py, so setup done in either app carries over.

Run:   python spectro_simple.py
Keys:  W nm ↔ cm⁻¹ · R restart average · E auto-set exposure (Ubuntu) · Space freeze
       F full screen
"""

import sys
import time
from collections import deque
from datetime import datetime

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

import camera
import spectro_gui as sg
from spectro_gui import (APP_DIR, VIEW_MIN, VIEW_MAX, planck, fit_blackbody, auto_calibrate,
                         wavelength_to_rgb, spectrum_xyz, xyz_to_qcolor, blackbody_srgb,
                         cct_mccamy, CameraSource, SimulatedSource, PreviewLabel, ExposureScan, SATURATION,
                         CalibrationDialog, apply_dark_theme, band_profile)

WN_PEAK = 1.96099  # cm⁻¹ per K: Wien's law for the per-wavenumber Planck curve
VIS_LO, VIS_HI = 380.0, 750.0


class SimpleWindow(QtWidgets.QMainWindow):
    # Calibration helpers are shared with the full app (they only use self.cfg).
    load_config = sg.MainWindow.load_config
    save_config = sg.MainWindow.save_config
    cal_coeffs = sg.MainWindow.cal_coeffs
    wavelengths = sg.MainWindow.wavelengths
    wl_of_raw_columns = sg.MainWindow.wl_of_raw_columns
    response_on = sg.MainWindow.response_on
    scaled_cal_points = sg.MainWindow.scaled_cal_points

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Spectro Simple")
        self.resize(1300, 820)
        self.cfg = self.load_config()
        self._wl_cache = (None, None)

        self.source = None
        self.last_seq = -1
        self.frame = None
        self.hist = deque()      # (time, raw spectrum) for the running average
        self.hist_sum = None
        self.change_count = 0
        self.raw = None          # averaged raw spectrum (per pixel, flipped if needed)
        self.dark = None
        self.wl = self.corr = self.sig = None
        self.wavenumber = bool(self.cfg.get("simple_wavenumber", True))
        self.frozen = False
        self.saturated = False
        self.stray = 0.0
        self.outside = False
        self.last_fit_time = 0.0
        self.fit = None
        self.cct = None          # (correlated colour temperature, colour) of the light

        self.build_ui()
        self.set_axis_mode(self.wavenumber)

        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(30)
        QtCore.QTimer.singleShot(200, self.start_source)

    # ---------------- UI ----------------
    def build_ui(self):
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        outer = QtWidgets.QVBoxLayout(central)
        outer.setContentsMargins(10, 8, 10, 8)

        bar = QtWidgets.QHBoxLayout()
        outer.addLayout(bar)
        self.src_combo = QtWidgets.QComboBox()
        self.cameras = dict(camera.list_cameras())
        self.src_combo.addItems(list(self.cameras) + ["Simulator"])
        if self.cfg["source"] != "Simulator":
            self.cfg["source"] = camera.preferred_camera(list(self.cameras.items()),
                                                         self.cfg["source"]) or "Simulator"
        self.src_combo.setCurrentText(self.cfg["source"])
        self.src_combo.currentTextChanged.connect(lambda _: self.start_source())
        bar.addWidget(self.src_combo)
        self.sim_combo = QtWidgets.QComboBox()
        self.sim_combo.addItems(SimulatedSource.LAMPS)
        self.sim_combo.setCurrentText(self.cfg.get("sim_lamp", SimulatedSource.LAMPS[0]))
        self.sim_combo.currentTextChanged.connect(self.on_sim_lamp)
        bar.addWidget(self.sim_combo)
        self.res_combo = QtWidgets.QComboBox()
        self.res_combo.addItems(["1920x1080", "1280x720", "640x480", "Default"])
        self.res_combo.setCurrentText(self.cfg["resolution"])
        self.res_combo.currentTextChanged.connect(lambda _: self.start_source())
        bar.addWidget(self.res_combo)
        self.fmt_combo = QtWidgets.QComboBox()
        self.fmt_combo.addItems(camera.FORMATS)
        if self.cfg.get("format") in camera.FORMATS:
            self.fmt_combo.setCurrentText(self.cfg["format"])
        self.fmt_combo.currentTextChanged.connect(lambda _: self.start_source())
        bar.addWidget(self.fmt_combo)
        self.exp_btn = QtWidgets.QPushButton("Exposure (E)")
        self.exp_btn.setToolTip("Try a range of exposures and keep the strongest unsaturated one")
        self.exp_btn.clicked.connect(self.auto_exposure)
        bar.addWidget(self.exp_btn)
        self.exp_scan = None
        bar.addSpacing(16)

        bar.addWidget(QtWidgets.QLabel("Average"))
        self.avg_spin = QtWidgets.QDoubleSpinBox()
        self.avg_spin.setRange(0.2, 60)
        self.avg_spin.setDecimals(1)
        self.avg_spin.setSuffix(" s")
        self.avg_spin.setValue(float(self.cfg.get("simple_avg_seconds", 10.0)))
        self.avg_spin.valueChanged.connect(self.on_avg_seconds)
        bar.addWidget(self.avg_spin)
        self.restart_cb = QtWidgets.QCheckBox("Restart when light changes")
        self.restart_cb.setChecked(bool(self.cfg.get("simple_auto_restart", True)))
        self.restart_cb.setToolTip("Start a fresh average as soon as a different lamp appears")
        self.restart_cb.toggled.connect(lambda v: self.set_cfg("simple_auto_restart", bool(v)))
        bar.addWidget(self.restart_cb)
        b = QtWidgets.QPushButton("Restart (R)")
        b.clicked.connect(self.reset_average)
        bar.addWidget(b)
        bar.addSpacing(16)

        self.axis_btn = QtWidgets.QPushButton()
        self.axis_btn.setToolTip("Toggle the x-axis between wavelength and wavenumber (W)")
        self.axis_btn.clicked.connect(lambda: self.set_axis_mode(not self.wavenumber))
        bar.addWidget(self.axis_btn)
        self.fit_cb = QtWidgets.QCheckBox("Blackbody fit")
        self.fit_cb.setChecked(True)
        self.fit_cb.toggled.connect(lambda _: self.refit())
        bar.addWidget(self.fit_cb)
        self.freeze_btn = QtWidgets.QPushButton("Freeze (Space)")
        self.freeze_btn.setCheckable(True)
        self.freeze_btn.toggled.connect(self.on_freeze)
        bar.addWidget(self.freeze_btn)
        bar.addStretch(1)

        setup = QtWidgets.QToolButton()
        setup.setText("Setup ▾")
        setup.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        menu = QtWidgets.QMenu(setup)
        menu.addAction("Find spectrum band", self.auto_band)
        self.flip_act = menu.addAction("Flip left/right", self.on_flip)
        self.flip_act.setCheckable(True)
        self.flip_act.setChecked(bool(self.cfg["flip"]))
        menu.addSeparator()
        menu.addAction("Auto-calibrate wavelengths (point at CFL)", self.quick_calibrate)
        menu.addAction("Calibrate wavelengths by hand…", self.open_calibration)
        menu.addSeparator()
        menu.addAction("Set response from a known lamp…", self.set_response)
        menu.addAction("Clear response correction", self.clear_response)
        menu.addSeparator()
        menu.addAction("Capture dark frame (cover the slit)", self.capture_dark)
        menu.addAction("Clear dark frame", self.clear_dark)
        menu.addSeparator()
        menu.addAction("Save spectrum as CSV…", self.save_csv)
        menu.addAction("Save screenshot…", self.save_png)
        setup.setMenu(menu)
        bar.addWidget(setup)

        mid = QtWidgets.QHBoxLayout()
        outer.addLayout(mid, 1)
        self.plot = pg.PlotWidget()
        pi = self.plot.getPlotItem()
        pi.showGrid(x=True, y=True, alpha=0.15)
        pi.setMenuEnabled(False)
        pi.setMouseEnabled(x=False, y=False)
        pi.hideButtons()
        self.plot.setLabel("left", "Intensity (normalised)")
        self.plot.setYRange(0, 1.12, padding=0)
        for ax in ("left", "bottom"):
            pi.getAxis(ax).setStyle(tickFont=sg._font(14))
            pi.getAxis(ax).label.setFont(sg._font(15))
        self.vis_lines = [pg.InfiniteLine(angle=90, pen=pg.mkPen("#6e7681", width=1,
                                                                 style=QtCore.Qt.DotLine))
                          for _ in range(2)]
        for ln in self.vis_lines:
            self.plot.addItem(ln)
        self.band_text = [pg.TextItem(t, color="#6e7681", anchor=(0.5, 0)) for t in ("UV", "visible", "IR")]
        for t in self.band_text:
            t.setFont(sg._font(13))
            self.plot.addItem(t)
        self.curve = pg.PlotCurveItem(pen=pg.mkPen("#e6edf3", width=2), fillLevel=0)
        self.plot.addItem(self.curve)
        self.planck_curve = pg.PlotCurveItem(pen=pg.mkPen("#ffb347", width=2.5,
                                                          style=QtCore.Qt.DashLine))
        self.plot.addItem(self.planck_curve)
        self.peak_line = pg.InfiniteLine(angle=90, pen=pg.mkPen("#ffb347", width=1,
                                                                style=QtCore.Qt.DashLine),
                                         label="", labelOpts={"position": 0.6, "color": "#ffb347"})
        self.plot.addItem(self.peak_line)
        self.hover = pg.TextItem("", color="#c9d1d9", anchor=(0, 0))
        self.hover.setFont(sg._font(13))
        self.plot.addItem(self.hover)
        self.plot.scene().sigMouseMoved.connect(self.on_hover)
        mid.addWidget(self.plot, 1)

        self.readout = QtWidgets.QLabel()
        self.readout.setTextFormat(QtCore.Qt.RichText)
        self.readout.setWordWrap(True)
        self.readout.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft)
        self.readout.setFixedWidth(300)
        self.readout.setStyleSheet("QLabel { background:#161b22; border:1px solid #30363d; "
                                   "border-radius:8px; padding:12px; font-size:15px; }")
        mid.addWidget(self.readout)

        self.preview = PreviewLabel()
        self.preview.setMinimumHeight(90)
        self.preview.setMaximumHeight(130)
        self.preview.setToolTip("Click to move the band that is read out")
        self.preview.clicked.connect(self.on_preview_click)
        outer.addWidget(self.preview)

        for key, slot in (("W", lambda: self.set_axis_mode(not self.wavenumber)),
                          ("R", self.reset_average),
                          ("E", self.auto_exposure),
                          ("Space", self.freeze_btn.toggle),
                          ("F", self.toggle_fullscreen),
                          ("Escape", self.showNormal)):
            QtGui.QShortcut(QtGui.QKeySequence(key), self, activated=slot)

    def set_cfg(self, key, value):
        self.cfg[key] = value
        self.save_config()

    def status(self, msg, ms=0):
        self.statusBar().showMessage(msg, ms)

    def toggle_fullscreen(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    # ---------------- x-axis ----------------
    def to_x(self, wl):
        """Wavelength (nm) → current x-axis units."""
        return 1e7 / wl if self.wavenumber else wl

    def set_axis_mode(self, wavenumber):
        self.wavenumber = bool(wavenumber)
        self.set_cfg("simple_wavenumber", self.wavenumber)
        if self.wavenumber:
            self.axis_btn.setText("x: wavenumber (cm⁻¹)")
            self.plot.setLabel("bottom", "Wavenumber (cm⁻¹)")
            self.plot.setLabel("left", "Intensity per cm⁻¹ (normalised)")
        else:
            self.axis_btn.setText("x: wavelength (nm)")
            self.plot.setLabel("bottom", "Wavelength (nm)")
            self.plot.setLabel("left", "Intensity per nm (normalised)")
        x0, x1 = sorted(self.to_x(np.array([VIEW_MIN, VIEW_MAX])))
        self.plot.setXRange(x0, x1, padding=0)
        for ln, wl in zip(self.vis_lines, (VIS_LO, VIS_HI)):
            ln.setValue(self.to_x(wl))
        for t, wl in zip(self.band_text, ((VIEW_MIN + VIS_LO) / 2, (VIS_LO + VIS_HI) / 2,
                                          (VIS_HI + VIEW_MAX) / 2)):
            t.setPos(self.to_x(wl), 1.11)

        # rainbow fill, with dim purple/red for the invisible UV and IR
        grad = QtGui.QLinearGradient(x0, 0, x1, 0)
        for f in np.linspace(0, 1, 120):
            x = x0 + f * (x1 - x0)
            wl = 1e7 / x if self.wavenumber else x
            if wl < VIS_LO:
                c = QtGui.QColor(70, 30, 110, 170)
            elif wl > 780:
                c = QtGui.QColor(90, 30, 30, 170)
            else:
                r, g, b = wavelength_to_rgb(wl)
                c = QtGui.QColor(int(r * 255), int(g * 255), int(b * 255), 200)
            grad.setColorAt(f, c)
        self.curve.setBrush(QtGui.QBrush(grad))
        self.refit()

    # ---------------- sources ----------------
    def start_source(self):
        if self.source is not None:
            self.source.stop()
            self.source = None
        self.reset_average()
        self.last_seq = -1
        name, res = self.src_combo.currentText(), self.res_combo.currentText()
        fmt = self.fmt_combo.currentText()
        self.cfg["source"], self.cfg["resolution"], self.cfg["format"] = name, res, fmt
        self.save_config()
        self.exp_scan = None
        self.exp_btn.setEnabled(True)
        self.sim_combo.setVisible(name == "Simulator")
        self.res_combo.setVisible(name != "Simulator")
        self.fmt_combo.setVisible(name != "Simulator" and bool(camera.FORMATS))
        if name != "Simulator":
            name = self.refresh_cameras(name)
        if name == "Simulator":
            self.source = SimulatedSource(self.wl_of_raw_columns, self.sim_combo.currentText())
        else:
            size = tuple(int(v) for v in res.split("x")) if "x" in res else None
            self.source = CameraSource(self.cameras[name], size, fmt)
            self.source.failed.connect(lambda m: self.status("⚠ " + m))
            if self.source.exposure_supported:
                self.source.set_exposure(self.cfg.get("exposure"))
        self.exp_btn.setVisible(bool(getattr(self.source, "exposure_supported", False)))
        self.source.start()

    def auto_exposure(self):
        if not getattr(self.source, "exposure_supported", False) or not camera.EXPOSURE_STEPS:
            self.status("Exposure can't be set from the app on this system.", 4000)
            return
        if self.exp_scan is None:
            self.exp_scan = ExposureScan(self.source)
            self.exp_btn.setEnabled(False)
            self.status(self.exp_scan.progress)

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
        self.set_cfg("sim_lamp", lamp)
        if isinstance(self.source, SimulatedSource):
            self.source.lamp = lamp

    # ---------------- running average ----------------
    def on_avg_seconds(self, v):
        self.set_cfg("simple_avg_seconds", float(v))

    def reset_average(self):
        self.hist.clear()
        self.hist_sum = None
        self.change_count = 0

    @staticmethod
    def _shape(raw):
        s = np.convolve(raw - raw.min(), np.ones(9) / 9, mode="same")
        return s, float(s.sum())

    def light_changed(self, raw, avg):
        """True when this frame looks like a different lamp from the running average."""
        f, fs = self._shape(raw)
        a, as_ = self._shape(avg)
        if fs <= 0 or as_ <= 0:
            return False
        ratio = fs / as_
        self.shape_diff = float(np.abs(f / fs - a / as_).sum())  # 0 = same shape, 2 = disjoint
        changed = ratio < 0.4 or ratio > 2.5 or self.shape_diff > 0.08
        # require a few frames in a row, so flicker or a single bad frame doesn't count
        self.change_count = self.change_count + 1 if changed else 0
        return self.change_count >= 4

    def push_frame(self, raw, now):
        if self.hist_sum is not None and len(self.hist_sum) != len(raw):
            self.reset_average()
        if (self.hist and self.restart_cb.isChecked() and now - self.hist[0][0] > 0.5
                and self.light_changed(raw, self.hist_sum / len(self.hist))):
            self.reset_average()
            self.status("New light detected: average restarted", 3000)
        self.hist.append((now, raw))
        self.hist_sum = raw.astype(np.float64) if self.hist_sum is None else self.hist_sum + raw
        window = self.avg_spin.value()
        while len(self.hist) > 1 and self.hist[0][0] < now - window:
            self.hist_sum -= self.hist.popleft()[1]
        return (self.hist_sum / len(self.hist)).astype(np.float32)

    # ---------------- processing ----------------
    def roi_rows(self, H):
        c = self.cfg["roi_center"] * H
        h = max(1.0, self.cfg["roi_height"] * H)
        r0 = int(np.clip(c - h / 2, 0, H - 1))
        return r0, int(np.clip(c + h / 2, r0 + 1, H))

    def tick(self):
        src = self.source
        if src is None or src.latest is None or src.seq == self.last_seq:
            return
        self.last_seq = src.seq
        frame = self.frame = src.latest
        r0, r1 = self.roi_rows(frame.shape[0])
        band = frame[r0:r1]
        self.saturated = bool((band.max(axis=2) >= SATURATION).mean(axis=0).max() > 0.25)
        if src.seq % 5 == 0:
            self.stray = sg.stray_fraction(frame, r0, r1)
        if self.exp_scan is not None:
            done = self.exp_scan.feed(band)
            if done:
                self.exp_scan = None
                self.exp_btn.setEnabled(True)
                self.set_cfg("exposure", done[0])
                self.reset_average()
                self.status(done[1], 8000)
            else:
                self.status(self.exp_scan.progress)
            return  # don't average frames taken at the trial exposures
        if src.seq % 2 == 0:
            self.preview.show_frame(frame, (r0, r1), self.saturated)
        if self.frozen:
            return
        raw = band.astype(np.float32).mean(axis=(0, 2))
        if self.cfg["flip"]:
            raw = raw[::-1]
        self.raw = self.push_frame(raw, time.time())
        self.process()

    def process(self):
        raw = self.raw
        W = len(raw)
        self.wl = self.wavelengths(W)
        dark_ok = self.dark is not None and len(self.dark) == W
        self.sig = np.clip(raw - self.dark if dark_ok else raw - raw.min(), 0, None)
        corr, self.outside = sg.apply_response(self.wl, self.sig, self.response_on(self.wl))
        corr[~np.isfinite(self.wl)] = np.nan
        self.corr = corr
        now = time.time()
        if now - self.last_fit_time > 0.15 or self.frozen:
            self.last_fit_time = now
            self.fit = None
            self.redraw(fit_now=True)
        else:
            self.redraw()

    def refit(self):
        if self.corr is not None:
            self.redraw(fit_now=True)
        else:
            self.update_readout(None, None, True)

    def redraw(self, fit_now=False):
        m = (np.isfinite(self.wl) & np.isfinite(self.corr)
             & (self.wl >= VIEW_MIN) & (self.wl <= VIEW_MAX))
        weak = m.sum() < 10 or np.nanmax(self.sig) < 8
        if m.sum() < 10:
            self.curve.setData([], [])
            self.planck_curve.setData([], [])
            self.peak_line.hide()
            self.update_readout(None, None, weak)
            return
        wl, y = self.wl[m], self.corr[m]
        peak = np.max(np.convolve(y, np.ones(5) / 5, mode="same"))
        y = y / peak if peak > 0 else y * 0

        if fit_now:
            self.fit = (fit_blackbody(wl, y, self.cfg["fit_min"], self.cfg["fit_max"])
                        if self.fit_cb.isChecked() and not weak else None)
            xyz = (spectrum_xyz(wl, y) if not weak and self.cfg.get("response")
                   and not self.outside and sg.mostly_visible(wl, y) else None)
            self.cct = (cct_mccamy(xyz), xyz_to_qcolor(xyz)) if xyz is not None else None

        # Per-wavenumber intensity: I(ν̃) = I(λ)·λ², because 1 cm⁻¹ spans more nm in the red.
        jac = wl ** 2 if self.wavenumber else np.ones_like(wl)
        yd = y * jac
        nd = np.max(np.convolve(yd, np.ones(5) / 5, mode="same"))
        nd = nd if nd > 0 else 1.0
        self.curve.setData(self.to_x(wl), yd / nd)

        fit = self.fit
        if fit:
            pw = np.linspace(VIEW_MIN - 20, VIEW_MAX + 20, 600)
            pj = pw ** 2 if self.wavenumber else 1.0
            self.planck_curve.setData(self.to_x(pw), fit["A"] * planck(pw, fit["T"]) * pj / nd)
            px = WN_PEAK * fit["T"] if self.wavenumber else sg.wien_peak_nm(fit["T"])
            lo, hi = sorted(self.to_x(np.array([VIEW_MIN, VIEW_MAX])))
            self.peak_line.setValue(px)
            self.peak_line.label.setFormat("blackbody peak")
            self.peak_line.setVisible(bool(fit["r2"] >= 0.97 and lo <= px <= hi))
        else:
            self.planck_curve.setData([], [])
            self.peak_line.hide()
        self.update_readout(fit, self.cct, weak)

    def update_readout(self, fit, cct, weak):
        h = []
        if self.saturated:
            h.append("<p style='color:#ff6b6b'><b>⚠ Saturated.</b> Move the lamp back or "
                     "use the diffuser paper.</p>")
        if weak:
            h.append("<p style='color:#8b949e'>Signal weak: aim at a light.</p>")
        elif fit:
            T, r2 = fit["T"], fit["r2"]
            good = r2 >= 0.97
            col = blackbody_srgb(T).name() if good else "#8b949e"
            h.append(f"<div style='font-size:44px; font-weight:700; color:{col}'>"
                     f"{T:,.0f} K</div>")
            h.append(f"<p>Match to blackbody: <b>{max(r2, 0) * 100:.1f} %</b></p>")
            if good:
                h.append("<p style='color:#7ee787'><b>Thermal light</b>: glows because it's hot."
                         "</p>")
                lam = sg.wien_peak_nm(T)
                wn = WN_PEAK * T
                band = "infrared" if lam > VIS_HI else "UV" if lam < VIS_LO else "visible"
                if self.wavenumber:
                    h.append(f"<p>Peak per cm⁻¹: <b>{wn:,.0f} cm⁻¹</b> ({1e7 / wn:,.0f} nm)<br>"
                             f"<span style='color:#8b949e'>Per nm it peaks at {lam:,.0f} nm: "
                             "the peak depends on the x-axis!</span></p>")
                else:
                    h.append(f"<p>Peak: <b>{lam:,.0f} nm</b> ({band})</p>")
            else:
                h.append("<p style='color:#ff9f43'><b>Not a blackbody</b>: lines or bands, "
                         "not a hot glow. The temperature above is meaningless.</p>")
                if cct and cct[0]:
                    h.append(f"<p>Looks like <b>{cct[0]:,.0f} K</b> to our eyes "
                             f"<span style='color:{cct[1].name()}'>■</span> "
                             "(correlated colour temperature)</p>")
        if self.hist:
            span = self.hist[-1][0] - self.hist[0][0]
            h.append(f"<p style='color:#8b949e'>Average of {len(self.hist)} frames "
                     f"({span:.1f} s){' · frozen' if self.frozen else ''}</p>")
        if self.outside:
            h.append(f"<p style='color:#ff9f43'>{sg.OUTSIDE_MSG}</p>")
        if self.stray > sg.STRAY_LIMIT:
            h.append(f"<p style='color:#ff7b72'>{sg.STRAY_MSG[2:]}</p>")
        if not self.cfg.get("response"):
            h.append("<p style='color:#ff9f43'>No response correction: temperatures will be "
                     "off. Setup ▸ Set response.</p>")
        elif sg.band_moved(self.cfg):
            h.append(f"<p style='color:#ff9f43'>{sg.BAND_MOVED_MSG[2:]}</p>")
        if self.dark is not None:
            h.append("<p style='color:#8b949e'>Dark frame subtracted.</p>")
        self.readout.setText("".join(h))

    def on_hover(self, pos):
        vb = self.plot.getPlotItem().vb
        if not vb.sceneBoundingRect().contains(pos):
            self.hover.setText("")
            return
        x = vb.mapSceneToView(pos).x()
        if x <= 0:
            return
        wl = 1e7 / x if self.wavenumber else x
        self.hover.setText(f"{wl:,.1f} nm   ·   {1e7 / wl:,.0f} cm⁻¹")
        (x0, x1), (_, y1) = vb.viewRange()
        self.hover.setPos(x0 + 0.01 * (x1 - x0), y1)

    # ---------------- controls ----------------
    def on_freeze(self, v):
        self.frozen = v
        if not v:
            self.reset_average()

    def on_preview_click(self, frac):
        if sg.response_band(self.cfg):  # the response only holds for its own rows
            self.status("The band is locked to the response calibration. Clear the response "
                        "to move it.", 5000)
            return
        self.set_cfg("roi_center", float(frac))
        self.reset_average()

    def auto_band(self):
        rb = sg.response_band(self.cfg)
        if rb:  # the response only holds for the rows it was measured on
            self.cfg["roi_center"], self.cfg["roi_height"] = rb
            self.save_config()
            self.reset_average()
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
        top = bot = i
        while top > 0 and prof[top - 1] >= half:
            top -= 1
        while bot < len(prof) - 1 and prof[bot + 1] >= half:
            bot += 1
        H = len(prof)
        self.cfg["roi_center"] = (top + bot) / 2 / H
        self.cfg["roi_height"] = max(bot - top, 2) * 0.9 / H
        self.save_config()
        self.reset_average()
        self.status(f"Band found at rows {top}–{bot}", 3000)

    def on_flip(self):
        # keep the wavelength calibration attached to the same physical pixels
        W = self.cfg.get("cal_width") or (len(self.raw) if self.raw is not None else None)
        if W:
            self.cfg["cal_points"] = [[W - 1 - px, nm] for px, nm in self.cfg["cal_points"]]
            self.cfg["cal_width"] = W
        self.cfg["flip"] = self.flip_act.isChecked()
        self.dark = None
        self.reset_average()
        self.save_config()

    def raw_minus_dark(self):
        if self.raw is None:
            return None
        dark_ok = self.dark is not None and len(self.dark) == len(self.raw)
        return self.raw - (self.dark if dark_ok else self.raw.min())

    def quick_calibrate(self):
        y = self.raw_minus_dark()
        if y is not None and np.max(y) < 20:
            self.status("⚠ The spectrum is too weak to calibrate. Point the slit at the CFL "
                        "and press E (Exposure) first.", 8000)
            return
        if self.saturated:
            self.status("⚠ The spectrum is saturated, so line positions can't be trusted. "
                        "Press E or move the CFL back, then calibrate.", 8000)
            return
        pts = auto_calibrate(y) if y is not None else None
        if pts and not sg.MainWindow.confirm_direction(self, pts):
            return
        if not pts:
            self.status("⚠ Couldn't recognise fluorescent lines: point at the CFL "
                        "(not saturated) or calibrate by hand.", 8000)
            return
        self.cfg["cal_points"], self.cfg["cal_width"] = pts, len(self.raw)
        self.save_config()
        self.status("Calibrated from " + ", ".join(f"{nm:.0f}" for _, nm in pts) + " nm lines.", 6000)

    def open_calibration(self):
        dlg = CalibrationDialog(self, self.raw_minus_dark, self.scaled_cal_points())
        if dlg.exec() == QtWidgets.QDialog.Accepted and len(dlg.points()) >= 2:
            self.cfg["cal_points"] = dlg.points()
            self.cfg["cal_width"] = len(self.raw) if self.raw is not None else None
            self.save_config()

    def set_response(self):
        if self.sig is None:
            return
        T, ok = QtWidgets.QInputDialog.getDouble(
            self, "Set response",
            "Point at a thermal lamp of known temperature (e.g. a halogen labelled 3000 K).\n"
            "Its temperature in kelvin:", float(self.cfg.get("ref_temp", 2700)), 1000, 7000, 0)
        if not ok:
            return
        if self.stray > sg.STRAY_LIMIT:
            self.status(sg.STRAY_MSG, 8000)
            return
        if self.saturated:
            self.status("⚠ The spectrum is saturated. Press E or move the lamp back first.", 8000)
            return
        resp = sg.response_from(self.wl, self.sig, T)
        if resp is None:
            self.status("⚠ The spectrum is too weak to set the response. Aim at the lamp "
                        "and press E first.", 8000)
            return
        resp["roi"] = [self.cfg["roi_center"], self.cfg["roi_height"]]
        self.cfg["response"] = resp
        self.cfg["ref_temp"] = T
        self.save_config()
        self.status(f"Instrument response set from a {T:.0f} K lamp.", 5000)

    def clear_response(self):
        self.set_cfg("response", None)

    def capture_dark(self):
        if self.raw is not None:
            self.dark = self.raw.copy()
            self.reset_average()

    def clear_dark(self):
        self.dark = None

    def save_csv(self):
        if self.corr is None:
            return
        default = str(APP_DIR / "csv" / f"spectrum_{datetime.now():%Y%m%d_%H%M%S}.csv")
        (APP_DIR / "csv").mkdir(exist_ok=True)
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save spectrum", default, "CSV (*.csv)")
        if not path:
            return
        coeffs = self.cal_coeffs(len(self.raw))
        peak = np.nanmax(self.corr)
        lines = [f"# timestamp={datetime.now().isoformat(timespec='seconds')}",
                 f"# calibration_coeffs_highest_first={[float(c) for c in coeffs]}",
                 f"# averaged_frames={len(self.hist)}",
                 "pixel,wavelength_nm,wavenumber_cm-1,intensity_raw,intensity_corrected,intensity_norm"]
        for i, (w, r, c) in enumerate(zip(self.wl, self.raw, self.corr)):
            if np.isfinite(w):
                lines.append(f"{i},{w:.3f},{1e7 / w:.2f},{r:.3f},{c:.5g},"
                             f"{(c / peak if peak > 0 else 0):.5f}")
        with open(path, "w") as f:
            f.write("\n".join(lines) + "\n")
        self.status(f"Saved {path}", 5000)

    def save_png(self):
        default = str(APP_DIR / f"spectrum_{datetime.now():%Y%m%d_%H%M%S}.png")
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save screenshot", default, "PNG (*.png)")
        if path:
            self.centralWidget().grab().save(path)

    def closeEvent(self, ev):
        if self.source is not None:
            self.source.stop()
        super().closeEvent(ev)


def main():
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName("Spectro Simple")
    apply_dark_theme(app)
    w = SimpleWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
