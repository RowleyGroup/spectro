# Spectro Demo (macOS): blackbody radiation with a garden spectrometer

This is the **macOS** version. The Ubuntu/Linux version is in the `ubuntu` folder next to this one. The two differ only in `camera.py`; Ubuntu can also set the camera's exposure from the app.

`spectro_gui.py` is a live spectrometer display built for showing why incandescent
and halogen bulbs glow with a **blackbody (Planck) spectrum** and LED and fluorescent
lamps don't.

## The spectrometer

This is set up for the **Little Garden Spectrometer** (AliExpress, Theremino-based; see
[Gough Lui's review](https://goughlui.com/2025/03/08/quick-review-the-little-garden-spectrometer/)).
It is a plain USB camera (UVC, "USB-ZH") with a 1920×1080 **monochrome** sensor and covers
about **340–1050 nm**, well past red into the near-infrared. The bundled Theremino software
is Windows-only, which is why this app exists.

- Run it at **1920×1080**, the default, for the best wavelength resolution. It can split
  the 577/579 nm mercury pair.
- Use the **diffuser paper** for small, bright sources: a bare LED, a torch, a laser.
  Otherwise the sensor saturates.
- The bundled **CFL** is the calibration lamp. The built-in default calibration was
  measured on the tested unit (0.52 nm per pixel; 436 nm at pixel 1512, 546 at 1299,
  611 at 1175). Run **Auto-calibrate (CFL)** anyway, because units differ.
- Raw spectra look "wavy" because pixels differ in sensitivity. The response calibration
  (step 4 below) removes this.
- **Exposure:** the app can't change camera exposure on macOS. The camera's auto-exposure
  is usually fine because the display is normalised. If the band saturates (red warning),
  move the lamp back or use the diffuser. To lock exposure by hand, try a free macOS UVC
  control app such as *CameraController* (github.com/Itaybre/CameraController).
- **Second-order "ghosts":** a grating also sends some light of wavelength λ to 2λ, so a
  strong blue peak at 450 nm can produce a fake bump at about 900 nm. The app labels these
  as "2nd-order ghost".

## Installing on a Mac

Works on any Mac with macOS 12 (Monterey) or newer, Apple Silicon or Intel. You need an
internet connection the first time.

### 1. Install Python (once)

1. Go to **https://www.python.org/downloads/** and click the yellow **Download Python 3.x**
   button (3.12 or newer).
2. Open the downloaded `.pkg` and click through the installer.
3. When it finishes, a Finder window opens. Double-click **Install Certificates.command**
   in it. This lets Python download packages securely.

Don't use the `python3` that comes with macOS: on a fresh Mac it only offers to install
Apple's developer tools, and its Python is too old. Homebrew's Python (`brew install
python`) works too, if you already use Homebrew.

### 2. Copy this folder to the Mac

Copy the whole **`macos`** folder (a USB stick, AirDrop or a zip file all work), for
example into **Documents**. Rename it if you like, e.g. *Spectro Demo*. Don't copy a `.venv`
folder from another computer: the Mac builds its own.

### 3. Start it the first time

1. Plug in the spectrometer.
2. In the folder, **right-click** (or Control-click) **Spectro Demo.command** → **Open** →
   **Open**. You only need to right-click the first time. Plain double-clicking works
   after that.
   - If macOS says it *"cannot be opened because Apple cannot check it for malicious
     software"* and there is no Open button: open **System Settings → Privacy &
     Security**, scroll down, and click **Open Anyway** next to *Spectro Demo.command*.
   - If it says *"permission denied"* or opens in a text editor, the file lost its
     "executable" flag on the way. Open **Terminal**, type `cd ` (with a space), drag the
     folder onto the Terminal window, press Return, then run:
     `chmod +x *.command`
3. A Terminal window opens and sets everything up. This takes 2–5 minutes, and you'll see
   a lot of download messages. The app window opens when it's done.
4. macOS asks whether **Terminal may access the camera**. Click **Allow**. If you clicked
   *Don't Allow*, turn it on under **System Settings → Privacy & Security → Camera →
   Terminal**, then quit Terminal (⌘Q) and start the app again.

After that, double-click **Spectro Demo.command** (or **Spectro Simple.command**) to start;
it opens in a few seconds. Leave the Terminal window open while the app runs; closing it
closes the app. To add it to the Dock, drag the `.command` file to the right-hand side of
the Dock.

### 4. Choose the camera

In the app, under **Source**, pick the camera number. *Camera 0* is usually the Mac's
built-in camera, so the spectrometer is usually **Camera 1**. (An iPhone nearby can show
up as a camera too, through Continuity Camera.) If you see the room instead of a dark
picture with a bright stripe, try the next number. The choice is remembered.

The calibration from the Ubuntu machine is already in this folder
(`spectro_config.json`), so you only need to point at a lamp, press **Auto-find band**, and
check a known bulb (see below).

### Troubleshooting

- **"Python 3.10 or newer is needed"**: do step 1, then start the app again.
- **"Install failed"**: check the internet connection and start again; the half-finished
  setup is removed automatically. If it keeps failing, run *Install Certificates.command*
  from **Applications → Python 3.x**.
- **Black preview, or "Could not open camera"**: try another camera number, and check the
  camera permission in step 3.4. Unplug and replug the spectrometer, then press
  **Restart source**.
- **To start completely fresh**: delete the hidden `.venv` folder (press ⌘⇧. in Finder
  to show hidden files) and start again. To reset all settings and calibration, also
  delete `spectro_config.json`.

### From Terminal instead

```bash
cd ~/Documents/macos          # wherever you put the folder
python3 -m venv .venv         # the python.org python3
.venv/bin/pip install -r requirements.txt
.venv/bin/python spectro_gui.py      # or spectro_simple.py
```

## First-time setup with the spectrometer

1. **Source**: choose the camera. *Camera 0* is usually the MacBook's FaceTime camera,
   so the spectrometer is usually *Camera 1* (an iPhone Continuity Camera can take a
   number too).
2. **Find the band**: point at a bright bulb and press **Auto-find band**, or click the
   rainbow stripe in the preview. Tick **Flip** if blue shows up on the right.
3. **Wavelength calibration**: point at the supplied **CFL** and press
   **Auto-calibrate (CFL)**. The status bar lists the lines it found (for example 405, 436,
   488, 546, 612 nm). It refuses a weak spectrum rather than guess. If it can't find them, use *Calibrate by hand…*: select a line in the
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
or double-click **Spectro Simple.command**. It shares `spectro_config.json` with the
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
- Keys: **W** axis · **R** restart average · **Space** freeze · **F** full screen.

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
- **Cmd +** / **Cmd −** scale all text for a projector, and **Cmd 0** resets it. The size is
  remembered. **F** goes full screen.

## Running the demo

| Key | Action |
|-----|--------|
| `L` | Start / stop lesson mode (`Enter` reveal / next, `←` `→` steps) |
| `1` `2` `3` `4` | Save the current spectrum as Incandescent / Halogen / LED / Fluorescent (overlay) |
| `Space` | Freeze the display |
| `B` | Switch between auto-fit and a manual temperature slider |
| `I` | Show the infrared range out to 2000 nm, including where the Planck peak is |
| `W` | Wavenumber axis (cm⁻¹) on/off |
| `D` | Capture a dark frame |
| `S` | Save CSVs (live spectrum plus all saved spectra) to `csv/` |
| `F` / `H` | Full screen / hide the side panel |
| `Cmd +` `Cmd −` | Bigger / smaller text |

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
