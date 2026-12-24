"""Taps from the Edge's touchscreen straight into the window (see touchscreen.py).

What the desktop did for a tap is done here instead: turning it with the
picture, switching the screens back on, and above all keeping it away while
the session is locked. The lock screen covers the dashboard, but it cannot
stop a tap that never passes through the desktop.
"""

from __future__ import annotations

import errno
import json
import os
import socket
import sys
import time

import touchscreen
from PySide6.QtCore import QObject, QPoint, QSocketNotifier, Qt, QTimer, Signal
from PySide6.QtDBus import QDBusConnection, QDBusInterface, QDBusMessage
from PySide6.QtTest import QTest

#: How often to look for the touchscreen while it is not there.
RETRY_MS = 5000
#: After this long without a touch the screens may be off.
IDLE_SECONDS = 30
LOGIN = "org.freedesktop.login1"


def log(message: str) -> None:
    print(f"kiosk: touch: {message}", file=sys.stderr, flush=True)


def _property(path: str, interface: str, name: str):
    call = QDBusInterface(LOGIN, path, "org.freedesktop.DBus.Properties", QDBusConnection.systemBus())
    call.setTimeout(1000)
    reply = call.call("Get", f"{LOGIN}.{interface}", name)
    if reply.type() != QDBusMessage.MessageType.ReplyMessage or not reply.arguments():
        return None
    value = reply.arguments()[0]
    return value.variant() if hasattr(value, "variant") else value


def session_open() -> bool:
    """Whether this user's session is in front and not locked, from logind.

    Without an answer it counts as locked: a dead touchscreen is noticed, a
    lock screen that can be tapped through is not.
    """
    session = f"/org/freedesktop/login1/session/{_escaped(os.environ.get('XDG_SESSION_ID', ''))}"
    return _property(session, "Session", "LockedHint") is False and _property(session, "Session", "Active") is True


def _escaped(name: str) -> str:
    """A session id as logind writes it into an object path: 78 is _378."""
    return "".join(c if c.isascii() and c.isalnum() and (i or not c.isdigit()) else f"_{ord(c):02x}"
                   for i, c in enumerate(name)) or "_"


def wake_screens() -> None:
    """niri switches the screens on for a tap, but it no longer sees any."""
    path = os.environ.get("NIRI_SOCKET")
    if not path:
        return
    try:
        with socket.socket(socket.AF_UNIX) as niri:
            niri.settimeout(0.5)
            niri.connect(path)
            niri.sendall(json.dumps({"Action": {"PowerOnMonitors": {}}}).encode() + b"\n")
            niri.recv(1024)
    except OSError as exc:
        log(f"niri did not answer: {exc}")


class DirectTouch(QObject):
    """Reads the touchscreen for `window` while it is there, once enabled."""

    #: One of the states in backend/touch.py, for the settings window.
    stateChanged = Signal(str)

    def __init__(self, window, allowed=session_open, find=touchscreen.find) -> None:
        super().__init__(window)
        self._window = window
        self._allowed = allowed
        self._find = find
        self._device = QTest.createTouchDevice()
        self._fd = -1
        self._notifier: QSocketNotifier | None = None
        self._decoder = touchscreen.Decoder()
        self._limits = ((0, 1), (0, 1))
        self._fingers: set[int] = set()
        self._ignore = False
        self._last = 0.0
        self._told = ("off", "")
        self._enabled = False
        self._paused = False
        self._retry = QTimer(self)
        self._retry.setInterval(RETRY_MS)
        self._retry.timeout.connect(self._open)

    def enable(self, on: bool) -> None:
        self._enabled = on
        self._follow()

    def pause(self, on: bool) -> None:
        """Leave the touchscreen to the desktop while a video plays."""
        self._paused = on
        self._follow()

    def _follow(self) -> None:
        if self._enabled and not self._paused:
            self._open()
            return
        self._close()
        if self._enabled:
            self._tell("video", "left to the desktop while a video plays")
        else:
            self._tell("off", "left to the desktop")

    def _tell(self, state: str, message: str) -> None:
        """Once, not with every attempt."""
        before, self._told = self._told, (state, message)
        if state != before[0]:
            self.stateChanged.emit(state)
        # Off from the start is nothing to mention.
        if self._told != before and (state != "off" or before[1]):
            log(message)

    def _turned(self) -> bool | None:
        """Whether the desktop shows the picture upside down; None on its side."""
        now = self._window.screen().orientation()
        if now in (Qt.ScreenOrientation.PortraitOrientation, Qt.ScreenOrientation.InvertedPortraitOrientation):
            return None
        return now == Qt.ScreenOrientation.InvertedLandscapeOrientation

    def _open(self) -> None:
        if self._fd >= 0:
            return
        self._retry.start()
        path = self._find()
        if path is None:
            self._tell("waiting", "the Edge's touchscreen is not there, waiting for it")
            return
        if self._turned() is None:
            self._tell("sideways", "the Edge stands on its side, which this cannot do; the desktop keeps the touchscreen")
            return
        fd = -1
        try:
            fd = touchscreen.open_device(path)
            self._limits = (touchscreen.axis_range(fd, touchscreen.ABS_MT_POSITION_X),
                            touchscreen.axis_range(fd, touchscreen.ABS_MT_POSITION_Y))
            touchscreen.grab(fd)
        except OSError as exc:
            if fd >= 0:
                os.close(fd)
            self._tell("permission" if exc.errno in (errno.EACCES, errno.EPERM) else "error",
                       f"cannot take {path}, the desktop keeps it: {exc.strerror}")
            return
        self._fd = fd
        self._decoder = touchscreen.Decoder()
        self._notifier = QSocketNotifier(fd, QSocketNotifier.Type.Read, self)
        self._notifier.activated.connect(self._read)
        self._retry.stop()
        self._tell("reading", f"reading {path} directly")

    def _close(self) -> None:
        """Hand the touchscreen back to the desktop."""
        self._retry.stop()
        if self._fd < 0:
            return
        self._notifier.setEnabled(False)
        self._notifier.deleteLater()
        self._notifier = None
        os.close(self._fd)
        self._fd = -1
        if self._fingers and not self._ignore:
            self._deliver([(slot, "release", 0, 0) for slot in sorted(self._fingers)])
        self._fingers.clear()

    def _read(self) -> None:
        try:
            data = os.read(self._fd, touchscreen.EVENT.size * 256)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:                # unplugged, or asleep with the picture
            self._close()
            self._retry.start()
            return
        for frame in self._decoder.feed(data):
            self._take(frame)

    def _take(self, frame) -> None:
        now = time.monotonic()
        if not self._fingers:
            # Asked once per gesture: one that begins locked stays ignored.
            if now - self._last > IDLE_SECONDS:
                wake_screens()
            self._ignore = not self._window.isVisible() or not self._allowed()
        self._last = now
        for slot, state, _, _ in frame:
            if state == "release":
                self._fingers.discard(slot)
            else:
                self._fingers.add(slot)
        if not self._ignore:
            self._deliver(frame)

    def _deliver(self, frame) -> None:
        turned = bool(self._turned())
        events = QTest.touchEvent(self._window, self._device, False)
        for slot, state, x, y in frame:
            if state == "still":
                events.stationary(slot)
                continue
            point = QPoint(touchscreen.place(x, self._limits[0], self._window.width(), turned),
                           touchscreen.place(y, self._limits[1], self._window.height(), turned))
            getattr(events, state)(slot, point, self._window)
        events.commit(False)
