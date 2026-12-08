"""
Camera access for macOS (AVFoundation through OpenCV).

macOS doesn't let OpenCV choose the camera's pixel format or exposure, and it doesn't
report camera names, so cameras are listed by number. If the spectrometer saturates,
move the lamp back or use the diffuser paper; the free CameraController app
(github.com/Itaybre/CameraController) can lock exposure if needed.
"""

import cv2
from PySide6 import QtCore

PLATFORM = "macOS"
ZOOM_KEYS = "Cmd"

FORMATS = []  # AVFoundation picks the format itself

OPEN_HELP = ("Try another camera number (0 is usually the built-in FaceTime camera, "
             "so the spectrometer is often 1). Also check System Settings → "
             "Privacy & Security → Camera.")

EXPOSURE_STEPS = []
EXPOSURE_RANGE = None


def list_cameras():
    """[(label, key)]. AVFoundation only gives numbers; 0 is usually the built-in camera."""
    return [(f"Camera {i}", i) for i in range(5)]


def preferred_camera(cams, saved):
    labels = [c[0] for c in cams]
    return saved if saved in labels else "Camera 1"


class CameraSource(QtCore.QThread):
    """Grabs frames from a webcam in a background thread; keeps only the latest."""

    failed = QtCore.Signal(str)
    exposure_supported = False

    def __init__(self, key, size=None, fmt=None):
        super().__init__()
        self.key = key
        self.size = size
        self.latest = None
        self.seq = 0
        self._running = True

    def set_exposure(self, value):
        return False

    def get_exposure(self):
        return None

    def run(self):
        cap = cv2.VideoCapture(self.key, cv2.CAP_AVFOUNDATION)
        if not cap.isOpened():
            self.failed.emit(f"Could not open camera {self.key}. " + OPEN_HELP)
            return
        if self.size:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.size[0])
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.size[1])
        fails = 0
        while self._running:
            ok, frame = cap.read()
            if not ok or frame is None:
                fails += 1
                if fails > 100:
                    self.failed.emit(f"Camera {self.key} stopped delivering frames.")
                    break
                self.msleep(10)
                continue
            fails = 0
            self.latest = frame
            self.seq += 1
        cap.release()

    def stop(self):
        self._running = False
        self.wait(2000)
