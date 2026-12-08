# Spectro Demo

Live spectrometer apps for teaching **blackbody radiation** with the Little Garden
Spectrometer, a cheap USB grating spectrometer (340–1050 nm). Point it at a lamp and the
app shows the spectrum, fits a Planck curve, and says whether the light is thermal:
incandescent and halogen bulbs are, but LEDs and fluorescent lamps aren't.

The spectrometer's bundled software is Windows-only, so this provides a cross-platform
replacement for macOS and Ubuntu/Linux, written in Python with PySide6 and pyqtgraph.

![Halogen bulb fitted by a 3,091 K Planck curve](docs/screenshots/halogen.png)

## Features

- **Live spectrum with a Planck fit**: shows the temperature, how well the spectrum matches
  a blackbody, and how the power splits into UV, visible and infrared.
- **Wavelength calibration** from the supplied CFL (automatic or by hand), and
  **response calibration** from a bulb of known colour temperature, which removes
  the camera's uneven sensitivity across colours.
- **Peak labelling** for mercury, terbium and europium lines, LED chip and phosphor,
  and second-order "ghosts".
- **Compare spectra**: save incandescent, halogen, LED and fluorescent and overlay them.
- **Lesson mode**: a guided nine-step lesson with *predict, then reveal* questions for a class.
- **Wavenumber or wavelength axis**, far-infrared view, temperature history, CSV export
  and timed recording.
- **Simulator**: realistic fake camera frames for every lamp type, so you can rehearse
  without the hardware.
- **Spectro Simple**: a single-screen viewer with a running average that restarts by
  itself when you change the bulb.

## Screenshots

Fluorescent lamp with labelled mercury and europium lines, overlaid on saved halogen,
incandescent and LED spectra:

![Fluorescent lamp: not thermal light, with labelled emission lines](docs/screenshots/fluorescent.png)

Lesson mode, after revealing the answer for the halogen step:

![Lesson mode, halogen step](docs/screenshots/lesson_reveal.png)

Spectro Simple with a white LED (blue chip plus yellow phosphor):

![Spectro Simple showing a white LED](docs/screenshots/simple.png)

*Screenshots were taken with the built-in Simulator.*

## Getting started

Each folder is complete on its own. Copy the one for your system to the computer you'll use.

- **[`ubuntu/`](ubuntu/README.md)**: run `./setup.sh` once, then start **Spectro Demo** or
  **Spectro Simple** from the applications menu (or `./spectro-demo.sh`). This version can
  also set the camera's exposure (press **E**).
- **[`macos/`](macos/README.md)**: install Python from python.org, copy the folder over,
  then right-click `Spectro Demo.command` → Open.

The folder READMEs cover calibration, running a demo, keyboard shortcuts and what has
been tested with real hardware.

To try it without a spectrometer, choose **Simulator** as the source.

## Layout

| Path | What it is |
|------|------------|
| `*/spectro_gui.py` | Full app with lesson mode (identical in both folders) |
| `*/spectro_simple.py` | Single-screen viewer (identical in both folders) |
| `*/camera.py` | Camera access; the only file that differs between macOS and Ubuntu |
| `plot_progression3.py` | The original plotting script for a series of saved spectra |

If you change `spectro_gui.py` or `spectro_simple.py`, copy it to the other folder too.

Settings and calibration are saved in `spectro_config.json` next to the app. That file
is specific to each spectrometer, so it isn't in the repository.

## Extending it

Contributions and forks are welcome. [`CLAUDE.md`](CLAUDE.md) explains how the code is
organised, the rules for keeping the macOS and Ubuntu copies in step, and how to test
changes with the Simulator. [Claude Code](https://claude.com/claude-code) reads it
automatically, so you can open the repository in Claude Code and ask for a feature
directly. `tools/take_screenshots.py` regenerates the screenshots above.

## License

[MIT](LICENSE). You may use, modify and redistribute it, including commercially, as
long as the copyright notice is kept.
