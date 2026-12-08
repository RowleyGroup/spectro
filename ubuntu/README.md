# Spectro Demo (Ubuntu): blackbody radiation with a garden spectrometer

This is the **Ubuntu/Linux** version. The macOS version is in the `macos` folder next to this one. The two differ only in `camera.py`. Tested on Ubuntu 24.04 with the real spectrometer.

`spectro_gui.py` is a live spectrometer display built for showing why incandescent
and halogen bulbs glow with a **blackbody (Planck) spectrum** and LED and fluorescent
lamps don't.

## The spectrometer

This is set up for the **Little Garden Spectrometer** (AliExpress, Theremino-based; see
[Gough Lui's review](https://goughlui.com/2025/03/08/quick-review-the-little-garden-spectrometer/)).
It is a plain USB camera (UVC, "USB-ZH") with a 1920×1080 **monochrome** sensor and covers
about **340–1050 nm**, well past red into the near-infrared. The bundled Theremino software
is Windows-only, which is why this app exists. Linux sees it as "USB 2.0 Camera: USB-ZH" (USB id 0c68:6464), and the app picks it automatically.

- Run it at **1920×1080**, the default, for the best wavelength resolution. It can split
  the 577/579 nm mercury pair.
- Use the **diffuser paper** for small, bright sources: a bare LED, a torch, a laser.
  Otherwise the sensor saturates.
- The bundled **CFL** is the calibration lamp. The built-in default calibration was
  measured on the tested unit (0.52 nm per pixel; 436 nm at pixel 1512, 546 at 1299,
  611 at 1175). Run **Auto-calibrate (CFL)** anyway, because units differ.
- Raw spectra look "wavy" because pixels differ in sensitivity. The response calibration
  (step 4 below) removes this.
- **Exposure: press E (Auto-set exposure) after every lamp change.** The camera's own
  auto-exposure averages the whole frame, which is mostly black, so it gets the spectrum
  wrong. The app's button tries a range of exposures, measures the spectrum at each, and
  keeps the shortest one that gives a strong, unsaturated signal. It takes about 6 s. (On
  this camera a bigger exposure number is *not* always brighter: 250 can be 13× brighter
  than 300. So use the button rather than guessing.) The spin box sets a value by hand;
  *Camera auto* hands control back to the camera.
- **Format:** *MJPEG · 30 fps* (default) is smooth. *Uncompressed · 5 fps* avoids JPEG
  artefacts in the spectrum, which helps for careful measurements or saved CSVs.
- **Aim carefully.** Light only gets in through the slit. Point the slit straight at the
  filament from 5 to 10 cm. Light from the side shows up as a glow in the top right of the
  preview and doesn't count. If Auto-set exposure says "Still weak", move closer.
- **Second-order "ghosts":** a grating also sends some light of wavelength λ to 2λ, so a
  strong blue peak at 450 nm can produce a fake bump at about 900 nm. The app labels these
  as "2nd-order ghost".

## Setup (Ubuntu)

Run the setup script once from a terminal in this folder:

```bash
cd ubuntu
./setup.sh
```

It installs `python3-venv` and `libxcb-cursor0` with apt if they're missing (it asks for
your password), creates a private Python environment in `.venv` (needs internet, takes a
couple of minutes), and adds **Spectro Demo** and **Spectro Simple** to the applications
menu. After that, start them from the menu or with `./spectro-demo.sh` /
`./spectro-simple.sh`.

If you move the folder, run `./setup.sh` again so the menu entries point to the new place.

If the app can't open the camera, check `ls -l /dev/video*`. If your user can't read the
device, run `sudo usermod -aG video $USER`, then log out and back in.

## First-time setup with the spectrometer

1. **Source**: the spectrometer is picked automatically and listed as
   *Spectrometer (videoN)*. Other cameras are listed by name.
2. **Find the band and set exposure**: point at a bright bulb, press **Auto-find band**
   (or click the spectrum stripe in the preview), then press **E**. On the tested unit the
   camera sees blue on the *right*. The calibration handles that, so you don't need
   **Flip**; it only mirrors the preview.
3. **Wavelength calibration**: point at the supplied **CFL** and press
   **Auto-calibrate (CFL)**. The status bar lists the lines it found (for example 405, 436,
   488, 546, 612 nm). Press **E** first on Ubuntu (or make sure the lines are clearly visible on a Mac). It refuses a weak spectrum rather than guess. If it can't find them, use *Calibrate by hand…*: select a line in the
   table and click its peak, or press *Auto-detect lines* there and check the markers.
4. **Response calibration** (important): a camera sensor is far more sensitive to green
   than to red or violet, so a raw incandescent spectrum doesn't look like Planck's
   curve. Point at a bulb whose colour temperature you know, ideally a **halogen**
   printed with "3000 K" on the box, or a standard incandescent at about 2700 K. Enter
   that temperature under *Reference lamp* and press **Set response**. Every spectrum
   after that is divided by the camera's sensitivity.
   **Enter the bulb's real temperature.** If the box says 3000 K but you leave 2700 K in
   the box, every later reading comes out about 10% too low.
   Then don't use that same bulb in the demo: it will match perfectly by construction.
5. Cover the slit and press **D** to subtract the dark frame.

**Keep the paper away from hot bulbs.** Halogen and incandescent bulbs get hot enough to
scorch or ignite paper. Tape the paper to the spectrometer, not the lamp, and leave a
gap of a few centimetres.

**Block stray light.** Light should only reach the sensor through the slit. A big bulb
lights the whole spectrometer body, and these housings leak, so the spectrum picks up
a false blue excess that can turn a filament bulb into "not thermal". Wrap the body in
a dark cloth or kitchen foil, leaving only the papered slit end open, and dim the room
lights. The app shows a red *Stray light* warning when it detects this, and won't set
the response while it's present.

**Use the diffuser paper over the slit for everything**: calibration, response and every
lamp in the demo. On the tested unit the near-infrared part of the spectrum differs by
more than 2× between the top and bottom rows of the band. Without the diffuser, each lamp
lights a different part of the slit, depending on where it sits, so each one is measured
differently. A halogen then comes out "not thermal", with a U-shaped spectrum. The
diffuser lights the whole slit evenly every time. Turn the exposure up (E) to make up for
the light it absorbs.

The response calibration remembers which rows of the band it was measured on. After
that, *Auto-find band* returns to those rows rather than searching, and the readout warns
if the band has been moved. To use a different band, clear the response and set it again.

Settings are saved in `spectro_config.json`, so do this once at home before the demo.

## Simple version (`spectro_simple.py`)

A single-screen viewer with no lesson mode. Start it with `python spectro_simple.py`
or choose **Spectro Simple** from the applications menu (`./spectro-simple.sh`). It shares `spectro_config.json` with the
full app, so calibration and response correction done in either one carry over.

- **Running average:** the plot shows the average of the last 10 s of frames (set
  under *Average*). Old frames drop out on their own. With *Restart when light
  changes* on, a new bulb is detected within a few frames and the average starts
  fresh, so you can swap bulbs without touching the computer.
- **W** (or the *x:* button) switches the x-axis between wavelength (nm) and
  wavenumber (cm⁻¹). In wavenumber mode intensity is shown per cm⁻¹ (I·λ²), so the
  blackbody peak moves: a 2700 K bulb peaks at 1070 nm per nm, but at 5300 cm⁻¹
  (1890 nm) per cm⁻¹.
- **Setup ▾** has band finding, flip, wavelength calibration (auto with the CFL, or by
  hand), *Set response*, dark frame, and CSV/screenshot saving.
- **Exposure (E)** runs the same auto-set exposure as the full app.
- Keys: **W** axis · **R** restart average · **E** exposure · **Space** freeze · **F** full screen.

## Lesson mode (recommended for teaching)

Press **L** (or the green *Start lesson* button). The controls are replaced by a guided,
nine-step lesson:

1. **Every hot thing glows**: a temperature slider with Candle/Bulb/Halogen/Sun presets,
   shown over Planck curves out into the infrared.
2. **Incandescent**, 3. **Halogen**, 4. **Dimmed** (optional), 5. **Fluorescent**, 6. **White LED**
7. **Ultraviolet torch** (optional), 8. **Infrared torch** (optional)
9. **Summary**: a table of everything you measured, plus takeaways.

Each measuring step uses **predict, then reveal**. The spectrum shows live, but the
temperature, verdict and Planck fit stay hidden behind "Predict first!" while you ask the
audience the question on screen. Press **Enter** to reveal the answer. That also saves the
spectrum for comparison and shows the explanation. Press Enter again (or →) for the next
step, ← to go back, and L to leave.

Other teaching features:
- **Peaks are labelled automatically** on non-thermal light: mercury, terbium and
  europium lines on fluorescent lamps, and "blue LED chip" / "yellow phosphor" on LEDs.
- **Energy bar**: for thermal light, how the power splits into UV, visible and
  infrared (heat).
- **Rainbow strip** under the wavelength axis. It goes dark past 750 nm, marked
  "infrared: invisible to our eyes".
- **Hover** the mouse over the plot to show the wavelength and colour name, which is
  handy for pointing things out.
- **Ctrl +** / **Ctrl −** scale all text for a projector, and **Ctrl 0** resets it. The size is
  remembered. **F** goes full screen.

## Running the demo

| Key | Action |
|-----|--------|
| `L` | Start / stop lesson mode (`Enter` reveal / next, `←` `→` steps) |
| `1` `2` `3` `4` | Save the current spectrum as Incandescent / Halogen / LED / Fluorescent (overlay) |
| `Space` | Freeze the display |
| `B` | Switch between auto-fit and a manual temperature slider |
| `I` | Show the infrared range out to 2000 nm, including where the Planck peak is |
| `E` | Auto-set exposure (do this after changing lamps) |
| `W` | Wavenumber axis (cm⁻¹) on/off |
| `D` | Capture a dark frame |
| `S` | Save CSVs (live spectrum plus all saved spectra) to `csv/` |
| `F` / `H` | Full screen / hide the side panel |
| `Ctrl +` `Ctrl −` | Bigger / smaller text |

Suggested story:
- **Incandescent, then halogen**: the bulb fits a Planck curve (green ✓). Halogen
  runs hotter (about 3000 to 3200 K versus 2700 K). Press `I` to show that the peak
  is around 1000 nm, in the infrared, and that only about 7% of the power is visible
  light. That's why these bulbs are mostly heaters.
- **Dimmer**: with an incandescent bulb on a dimmer, the temperature history strip
  shows T falling as you dim it, and the Wien peak moves redder.
- **Fluorescent**: sharp mercury and phosphor lines. Not a blackbody ✗.
- **White LED**: a blue LED spike plus a broad yellow phosphor hump. Not a blackbody ✗.
  The readout still gives its *correlated colour temperature* ("looks like 4000 K"), which
  is what the "K" on the box means.
- *Planck family* overlays 2000 to 7500 K curves. Sunlight (if you have it) fits
  roughly 5500 to 6000 K.

### Wavenumber axis

Set **X-axis** (just under the *Start lesson* button) to **Wavenumber (cm⁻¹)**, or press
**W**, to plot against wavenumber (1/λ) instead of wavelength. The axis is linear in cm⁻¹, so the infrared moves to the left. Intensity
becomes **per cm⁻¹** (multiplied by λ²), so the blackbody peak moves: Wien's law per
wavenumber is ν̃ = 1.96 cm⁻¹/K × T. A 3,000 K halogen peaks at 938 nm per nm, but at
5,880 cm⁻¹ (1,700 nm) per cm⁻¹. The readout shows both. Temperatures don't change,
because fitting is always done in nm. Wavenumber is the default; switch to nm in the same place. The Simple app has the same switch (**W**).

### UV and infrared torches

Both show light our eyes can't see, which backs up the main point: most of a filament
bulb's output is invisible infrared.
- **UV torch**: tested with the real torch. It gives a narrow peak at **369 nm**, past
  the violet end of the rainbow, labelled "UV LED", plus its second-order ghost at 738 nm,
  labelled as a ghost. Some papers glow blue under UV (optical brighteners); the tested
  printer paper didn't. Never look into a UV torch.
- **IR torch** (tested: 850 nm reads 852 nm): a strong peak labelled "infrared LED (invisible)", while
  the audience sees nothing, or at most a faint red glow. A 940 nm torch is past the range
  where the response calibration is trusted (about 930 nm). The app then shows the raw
  camera signal and says so; the peak position is still right. Wavelengths past about
  900 nm are calibrated by extrapolation, so treat them as ±10 nm.
- Neither torch gets a colour temperature: the idea doesn't apply to invisible light.

To rehearse without hardware, pick **Simulator** as the source. It produces realistic
fake camera frames for each lamp type (including both torches), including a fake sensor response, so do step 4
in the simulator too, using *Incandescent (2700 K)* as the reference.

## What has been tested (29 Oct 2026)

On Ubuntu 24.04 with the real spectrometer:
- Detection by name, **Auto-set exposure** and **Auto-find band** all work.
- **CFL auto-calibration** finds 405/436/546/611 nm, and a straight line fits them to
  within 0.5 nm. On this unit the spectrum runs right to left (blue at high pixel numbers).
- **Response** was set from a 60 W clear incandescent (2,800 K) through printer paper.
- A **UV torch** shows its 369 nm peak and a correctly labelled second-order ghost.
- An **850 nm infrared torch** peaks at **852 nm**. That's an independent check that the
  calibration, fitted only to visible lines, is accurate to about 2 nm in the infrared.
  A **halogen** then read about **3,100–3,200 K** and thermal.

Simulator only: the LED bulb and the macOS build (it can't be run on a Mac
from here).

Known limits:
- The **fit range** defaults to **450–800 nm** (12,500–22,200 cm⁻¹). Below 450 nm the
  2,800 K reference gives little signal. Beyond 800 nm second-order light adds a false
  excess: fitting 700–900 nm made the halogen *cooler* than the 2,800 K reference, which
  is impossible. With 450–800 nm the halogen fits best (R² 0.96–0.99), at about
  3,300–3,400 K. Across reasonable ranges the result moves by ±200 K, so quote halogen
  temperatures as "about 3,300 K".
- **Stray light** ruins readings. Shade the spectrometer body (red warning in the app).
- Past about **930 nm** readings are unreliable, because of second-order light from the
  blue and a weak sensor.
- The response belongs to **this piece of paper and these band rows**. If you change
  either, or if your incandescent reference no longer reads about 2,800 K, redo
  *Set response*.

## Recording a series

*Export → Record every N s* writes `csv/run_<time>/spectrum_0.csv, spectrum_1.csv, …`
in the format `plot_progression3.py` reads. A fluorescent tube warming up or a bulb
being dimmed both make good progressions.
