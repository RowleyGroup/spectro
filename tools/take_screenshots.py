#!/usr/bin/env python3
"""Regenerate the README screenshots in docs/screenshots/ using the Simulator.

Runs offscreen on a temporary copy of ubuntu/, so no real spectro_config.json is
read or changed. Run from the repository root with the app's Python environment:

    QT_QPA_PLATFORM=offscreen ubuntu/.venv/bin/python tools/take_screenshots.py
"""
import os, shutil, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
tmp = Path(tempfile.mkdtemp())
for f in ("camera.py", "spectro_gui.py", "spectro_simple.py"):
    shutil.copy(ROOT / "ubuntu" / f, tmp)
(tmp / "spectro_config.json").write_text('{"source": "Simulator"}')
sys.path.insert(0, str(tmp))
out = str(ROOT / "docs" / "screenshots")
KEEP = {"halogen.png", "fluorescent.png", "lesson_reveal.png", "simple.png"}
from PySide6 import QtWidgets, QtCore
import spectro_gui as G, spectro_simple as SS
app = QtWidgets.QApplication(sys.argv); G.apply_dark_theme(app)
w = G.MainWindow(); w.resize(1600, 960); w.show()
steps = []
def lamp(name):
    w.sim_combo.setCurrentText(name); w.start_source()
def at(delay, fn): steps.append((delay, fn))
def shot(widget, fname):
    if fname not in KEEP: return
    widget.grab().save(os.path.join(out, fname)); print("saved", fname, flush=True)
at(3000, lambda: lamp("Incandescent (2700 K)"))
at(4000, lambda: (w.ref_t.setValue(2700), w.set_response()))
at(500, lambda: lamp("Halogen (3100 K)"))
at(4000, lambda: shot(w, "halogen.png"))
at(100, lambda: w.save_ref("Halogen"))
at(100, lambda: lamp("Incandescent (2700 K)"))
at(4000, lambda: w.save_ref("Incandescent"))
at(100, lambda: lamp("White LED"))
at(4000, lambda: w.save_ref("LED"))
at(100, lambda: lamp("Fluorescent (CFL)"))
at(4000, lambda: shot(w, "fluorescent.png"))
at(100, lambda: w.save_ref("Fluorescent"))
at(100, lambda: (w.ir_cb.setChecked(True), lamp("Darkness")))
at(3000, lambda: shot(w, "compare.png"))
at(100, lambda: (w.ir_cb.setChecked(False), w.clear_refs(), lamp("Halogen (3100 K)"), w.toggle_lesson()))
at(1500, lambda: shot(w, "lesson_intro.png"))
at(100, lambda: (w.lesson_next(), w.lesson_next()))
at(4000, lambda: shot(w, "lesson_predict.png"))
at(100, lambda: w.lesson_reveal())
at(1500, lambda: shot(w, "lesson_reveal.png"))
def simple():
    global s
    w.toggle_lesson(); w.source.stop(); w.hide()
    s = SS.SimpleWindow(); s.resize(1400, 860); s.show()
    s.sim_combo.setCurrentText("White LED"); s.start_source()
at(500, simple)
at(6000, lambda: shot(s, "simple.png"))
at(200, app.quit)
t = 0
for d, fn in steps:
    t += d; QtCore.QTimer.singleShot(t, fn)
app.exec()
shutil.rmtree(tmp, ignore_errors=True)
