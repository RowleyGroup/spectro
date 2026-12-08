# CLAUDE.md

Guidance for Claude Code (and people) extending this project. Claude Code reads this
file automatically when it starts in the repository.

## What this is

Live spectrometer apps for teaching blackbody radiation with the Little Garden
Spectrometer, a UVC USB camera behind a diffraction grating (1920×1080 monochrome sensor,
about 340–1050 nm). The apps turn camera frames into a spectrum, calibrate it, fit a
Planck curve and say whether a lamp is thermal. Python 3.10+, PySide6 (Qt), pyqtgraph,
NumPy, OpenCV.

## Layout

```
macos/   ubuntu/        each folder is a complete, self-contained copy of the app
  spectro_gui.py        full app with lesson mode (~2800 lines, one file)
  spectro_simple.py     single-screen viewer; imports shared pieces from spectro_gui
  camera.py             camera access: the ONLY file that differs between platforms
  requirements.txt
plot_progression3.py    original offline plotting script for CSV series (also copied
                        into both folders)
tools/take_screenshots.py   regenerates docs/screenshots/ with the Simulator
```

## Rules that matter

- **`spectro_gui.py` and `spectro_simple.py` must stay identical in `macos/` and
  `ubuntu/`.** Edit the `ubuntu/` copy, then copy it across, and check with
  `diff macos/spectro_gui.py ubuntu/spectro_gui.py`. The same goes for
  `plot_progression3.py` (three copies).
- **Platform differences live only in `camera.py`.** Both versions expose the same
  interface: `PLATFORM`, `ZOOM_KEYS`, `FORMATS`, `OPEN_HELP`, `EXPOSURE_STEPS`,
  `EXPOSURE_RANGE`, `list_cameras()`, `preferred_camera()` and a `CameraSource` QThread.
  Code in `spectro_gui.py` must handle the macOS version's empty `FORMATS` and
  `EXPOSURE_STEPS` (no format choice, no exposure control). If you add something to one
  `camera.py`, add a matching stub to the other.
- **The user's audience is a classroom.** On-screen text is written for students and
  teachers: plain words, short sentences, no jargon without explanation. Keep that tone
  in labels, status messages and lesson text.
- **`spectro_config.json` is per-device state** (calibration, response curve, UI scale)
  written next to the app. It is gitignored; never commit it. New settings need a default
  in `DEFAULT_CONFIG` in `spectro_gui.py` so old config files keep working.
- **Hardware facts are documented, not guessed.** Calibration defaults, the fit range
  (450–800 nm), the stray-light limit and the exposure steps come from measurements on
  a real unit (see "What has been tested" in `ubuntu/README.md`). Don't change them
  without new measurements, and record the reason in a comment if you do.

## Where things are in `spectro_gui.py`

- Constants and `DEFAULT_CONFIG` at the top; `LESSON` (the nine lesson steps,
  as data) follows them.
- Physics and analysis helpers: `planck`, `fit_blackbody`, `response_from` / `apply_response`
  (instrument response correction), peak refinement, CCT (`cct_mccamy`), emission-line
  labelling against `EMISSION_LINES`.
- `ExposureScan`: the "Auto-set exposure (E)" search.
- `SimulatedSource`: synthesises camera frames for each lamp in `LAMPS`, including a fake
  sensor response. Add a new lamp type here to test a feature without hardware.
- Widgets: `PreviewLabel`, `EnergyBar`, `Readout`, `LessonPanel`, `CalibrationDialog`.
- `MainWindow`: UI construction (`build_ui`, `build_shortcuts`), the frame loop (`tick`,
  every 30 ms), fitting (`refit`), saved spectra (`save_ref`), lesson mode
  (`toggle_lesson`, `apply_lesson_step`, `lesson_reveal`), calibration and export.

## Running and testing

There is no automated test suite. Check changes by running the app with the
**Simulator** source, which needs no hardware:

```bash
cd ubuntu
./setup.sh                      # once: creates .venv and menu entries
.venv/bin/python spectro_gui.py # choose "Simulator" under Source
.venv/bin/python spectro_simple.py
```

Without a display (for example when Claude is working headless), drive the app from a
script with `QT_QPA_PLATFORM=offscreen` and save `widget.grab()` images, then look at
them. `tools/take_screenshots.py` is a working example: it builds `MainWindow`, switches
simulated lamps, sets the response, saves reference spectra, enters lesson mode and
captures screenshots, all on a temporary copy so no real config is touched:

```bash
QT_QPA_PLATFORM=offscreen ubuntu/.venv/bin/python tools/take_screenshots.py
```

Run it after visible UI changes to refresh the README screenshots. At a minimum, check
that both apps start and that the incandescent, halogen, fluorescent and LED simulated
lamps give sensible readouts (thermal lamps ✓ near their stated temperature after setting
the response with *Incandescent (2700 K)*; fluorescent and LED ✗).

Behaviour with the real spectrometer (exposure, band finding, CFL auto-calibration)
can't be checked in the simulator. Say so when a change touches those paths.

## Ideas for extensions

- Support another spectrometer: usually a new entry in `camera.py`'s name/USB-id
  detection plus different default calibration points.
- A Windows `camera.py` (OpenCV with the DirectShow or Media Foundation backend).
- New lesson steps: add an entry to `LESSON` and, if it needs a light source, a matching
  lamp in `SimulatedSource.LAMPS`.
- More emission lines (neon, sodium, other phosphors) in `EMISSION_LINES`.
- Automated tests for the pure functions (Planck fit, response correction, calibration
  fit), which need no Qt event loop.
