"""Taps from the Edge's touchscreen straight into the window, on macOS.

macOS takes the touchscreen for a mouse on the main screen. The kiosk takes the device for itself
and turns its reports into touches, so the pointer and the focus stay where they are.
"""

from __future__ import annotations

import os
import sys

import hid
import touchreport
from PySide6.QtCore import QObject, QPoint, QTimer
from PySide6.QtTest import QTest
from touchscreen import place

#: How often to try again without the permission, or while another program has the touchscreen.
RETRY_MS = 5000
FINGER = 0
#: Set by packaging/macos/launcher.c.
IS_APP = os.environ.get("EDGE_KIOSK_APP") == "1"


def log(message: str) -> None:
    print(f"kiosk: touch: {message}", file=sys.stderr, flush=True)


class MacTouch(QObject):
    """Reads the touchscreen for `window`."""

    def __init__(self, window) -> None:
        super().__init__(window)
        self._window = window
        self._touchscreen = QTest.createTouchDevice()
        self._device: hid.SeizedDevice | None = None
        self._is_down = False
        self._is_ignored = False
        self._is_turned = False
        self._last_point = QPoint()
        self._told = ""
        self._retry = QTimer(self)
        self._retry.setInterval(RETRY_MS)
        self._retry.timeout.connect(self._open)

    def start(self) -> None:
        # From a terminal, macOS would give the permission to everything the terminal starts.
        if IS_APP and not hid.has_access():
            hid.request_access()
        self._open()

    def pause(self, is_paused: bool) -> None:
        """Leave the touchscreen to macOS while a video plays."""
        if is_paused:
            self._close()
        else:
            self._open()

    def _tell(self, message: str) -> None:
        """Once, not with every attempt."""
        if message != self._told:
            self._told = message
            log(message)

    def _open(self) -> None:
        if self._device is not None:
            return
        if not hid.has_access():
            self._retry.start()
            self._tell("needs Input Monitoring for Edge Dash: System Settings, Privacy & Security"
                       if IS_APP else "only in Edge Dash.app, which scripts/macos-app.sh builds")
            return
        device = hid.SeizedDevice(touchreport.VENDOR_ID, touchreport.PRODUCT_ID,
                                  self.take_report, self._lift)
        status = device.open()
        if status != hid.SUCCESS:
            device.close()
            self._retry.start()
            self._tell(f"cannot take the touchscreen (0x{status:08x}), "
                       "another touch driver may have it")
            return
        self._device = device
        self._retry.stop()
        self._tell("reading the touchscreen directly")

    def _close(self) -> None:
        self._retry.stop()
        if self._device is not None:
            self._device.close()
            self._device = None
        self._lift()

    def take_report(self, report: bytes) -> None:
        contact = touchreport.parse_report(report)
        if contact is None:
            return
        if not contact.is_down:
            self._lift()
            return
        is_press = not self._is_down
        if is_press:
            # Asked once per gesture: one that begins locked stays ignored.
            self._is_ignored = not self._window.isVisible() or not hid.is_session_open()
            corner = self._window.screen().geometry().topLeft()
            self._is_turned = hid.get_rotation_degrees(corner.x(), corner.y()) == 180
        self._is_down = True
        point = QPoint(
            place(contact.x, touchreport.X_LIMITS, self._window.width(), self._is_turned),
            place(contact.y, touchreport.Y_LIMITS, self._window.height(), self._is_turned))
        if self._is_ignored or (not is_press and point == self._last_point):
            return
        self._last_point = point
        touches = QTest.touchEvent(self._window, self._touchscreen, False)
        if is_press:
            touches.press(FINGER, point, self._window)
        else:
            touches.move(FINGER, point, self._window)
        touches.commit(False)

    def _lift(self) -> None:
        """Also for a finger that was down when the touchscreen went away."""
        if not self._is_down:
            return
        self._is_down = False
        if self._is_ignored:
            return
        touches = QTest.touchEvent(self._window, self._touchscreen, False)
        touches.release(FINGER, self._last_point, self._window)
        touches.commit(False)
