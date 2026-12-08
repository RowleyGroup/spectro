"""
Camera access for Ubuntu / Linux (V4L2).

Finds the spectrometer by name, lets you choose MJPEG (30 fps) or uncompressed YUYV
(5 fps at 1920×1080), and sets exposure directly through V4L2 ioctls, so no extra
packages (v4l-utils) are needed.
"""

import fcntl
import os
import struct
from pathlib import Path

import cv2
from PySide6 import QtCore

PLATFORM = "Ubuntu"
ZOOM_KEYS = "Ctrl"

FORMATS = ["MJPEG · 30 fps", "Uncompressed · 5 fps"]
_FOURCC = {"MJPEG · 30 fps": "MJPG", "Uncompressed · 5 fps": "YUYV"}

OPEN_HELP = ("Check the USB cable, then press “Restart source”. If it still fails, "
             "run  ls -l /dev/video*  in a terminal and make sure your user may read the "
             "device (sudo usermod -aG video $USER, then log out and back in).")

# The Little Garden Spectrometer reports itself as "USB 2.0 Camera: USB-ZH",
# USB id 0c68:6464 (Sonix).
_SPECTRO_NAMES = ("USB-ZH",)
_SPECTRO_IDS = ("0c68:6464",)

# V4L2 controls (linux/videodev2.h)
_VIDIOC_G_CTRL = 0xC008561B
_VIDIOC_S_CTRL = 0xC008561C
_CID_EXPOSURE_AUTO = 0x009A0901
_CID_EXPOSURE_ABSOLUTE = 0x009A0902
_EXPOSURE_MANUAL, _EXPOSURE_APERTURE_PRIORITY = 1, 3

# Exposure values (units of 0.1 ms) tried by "Auto-set exposure". This camera's
# exposure control is repeatable but not monotonic (250 can be far brighter than 300),
# so the app measures each one instead of assuming more = brighter.
EXPOSURE_STEPS = [10, 20, 40, 60, 100, 130, 200, 250, 400, 500, 700, 1000, 2000, 3000]
EXPOSURE_RANGE = (1, 5000)


def _usb_id(node):
    dev = (node / "device").resolve()
    for d in (dev, dev.parent):
        try:
            vid = (d / "idVendor").read_text().strip()
            pid = (d / "idProduct").read_text().strip()
            return f"{vid}:{pid}"
        except OSError:
            continue
    return ""


def _device_ident(key):
    """(name, USB id, USB port) of a /dev/videoN device, stable across renumbering."""
    node = Path("/sys/class/video4linux") / Path(key).name
    try:
        name = (node / "name").read_text().strip()
    except OSError:
        return None
    try:
        port = (node / "device").resolve().parent.name
    except OSError:
        port = ""
    return name, _usb_id(node), port


def list_cameras():
    """[(label, key)], the spectrometer first. key is the /dev path."""
    cams = []
    for node in sorted(Path("/sys/class/video4linux").glob("video*"),
                       key=lambda p: int(p.name[5:]) if p.name[5:].isdigit() else 999):
        try:
            if (node / "index").read_text().strip() != "0":
                continue  # metadata node, not the picture
            name = (node / "name").read_text().strip()
        except OSError:
            continue
        uid = _usb_id(node)
        spectro = any(s in name for s in _SPECTRO_NAMES) or uid in _SPECTRO_IDS
        label = ("Spectrometer" if spectro else name.split(":")[0].strip()) + f" ({node.name})"
        cams.append((spectro, label, f"/dev/{node.name}"))
    cams.sort(key=lambda c: not c[0])
    return [(label, key) for _, label, key in cams]


def preferred_camera(cams, saved):
    """Pick the saved camera if it's still there (matched by name), else the spectrometer."""
    labels = [c[0] for c in cams]
    if saved in labels:
        return saved
    stem = saved.split(" (")[0]
    for lab in labels:
        if lab.split(" (")[0] == stem:
            return lab
    return labels[0] if labels else None


class CameraSource(QtCore.QThread):
    """Grabs frames from a V4L2 camera in a background thread; keeps only the latest."""

    failed = QtCore.Signal(str)
    exposure_supported = True

    def __init__(self, key, size=None, fmt=None):
        super().__init__()
        self.key = key
        self.size = size
        self.fourcc = _FOURCC.get(fmt, "MJPG")
        self.latest = None
        self.seq = 0
        self._running = True
        self._fd = None
        self._exposure = "unset"  # last value asked for, re-applied after a reconnect
        # Remember which device this is, so it can be found again if Linux renumbers it
        # (unplugging, or a USB reset, can turn /dev/video2 into /dev/video3).
        self.ident = _device_ident(key)
        self._open_fd()

    def _open_fd(self):
        if self._fd is not None:
            try:
                os.close(self._fd)
            except OSError:
                pass
        try:
            self._fd = os.open(self.key, os.O_RDWR | os.O_NONBLOCK)
        except OSError:
            self._fd = None

    def _resolve(self):
        """The device's current /dev path, or None if it isn't plugged in."""
        if self.ident is None:  # wasn't there when we started: take the spectrometer
            spectro = [k for lab, k in list_cameras() if lab.startswith("Spectrometer")]
            if not spectro:
                return None
            self.ident = _device_ident(spectro[0])
            return spectro[0]
        if os.path.exists(self.key) and _device_ident(self.key) == self.ident:
            return self.key
        for _, key in list_cameras():
            if _device_ident(key) == self.ident:
                return key
        return None

    # ---- exposure ----
    def _set(self, cid, value):
        if self._fd is None:
            return False
        try:
            fcntl.ioctl(self._fd, _VIDIOC_S_CTRL, struct.pack("Ii", cid, int(value)))
            return True
        except OSError:
            return False

    def _get(self, cid):
        if self._fd is None:
            return None
        try:
            return struct.unpack("Ii", fcntl.ioctl(self._fd, _VIDIOC_G_CTRL,
                                                   struct.pack("Ii", cid, 0)))[1]
        except OSError:
            return None

    def set_exposure(self, value):
        """value in 0.1 ms units, or None for the camera's own auto-exposure."""
        self._exposure = value
        if value is None:
            return self._set(_CID_EXPOSURE_AUTO, _EXPOSURE_APERTURE_PRIORITY)
        return (self._set(_CID_EXPOSURE_AUTO, _EXPOSURE_MANUAL)
                and self._set(_CID_EXPOSURE_ABSOLUTE, value))

    def get_exposure(self):
        return self._get(_CID_EXPOSURE_ABSOLUTE)

    # ---- capture ----
    def run(self):
        warned = False
        while self._running:
            path = self._resolve()
            if path is None:
                if not warned:
                    self.failed.emit("The spectrometer is unplugged. Plug it back in; the "
                                     "app reconnects by itself.")
                    warned = True
                self.msleep(1000)
                continue
            if path != self.key:
                self.key = path
                self._open_fd()
            if self._exposure != "unset":
                self.set_exposure(self._exposure)
            cap = cv2.VideoCapture(int(path[len("/dev/video"):]), cv2.CAP_V4L2)
            if not cap.isOpened():
                if not warned:
                    self.failed.emit(f"Could not open {path}. " + OPEN_HELP)
                    warned = True
                self.msleep(1000)
                continue
            if warned:
                self.failed.emit(f"Reconnected to the spectrometer ({path}).")
                warned = False
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*self.fourcc))
            if self.size:
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.size[0])
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.size[1])
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            fails = 0
            while self._running and fails <= 100:
                ok, frame = cap.read()
                if not ok or frame is None:
                    fails += 1
                    self.msleep(10)
                    continue
                fails = 0
                self.latest = frame
                self.seq += 1
            cap.release()  # stopped, or the device went away: loop round and find it again

    def stop(self):
        self._running = False
        self.wait(3000)
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None
