"""The Edge's touchscreen, read from the kernel instead of through the desktop.

Some compositors make a screen the active one with every tap on it, and the
window one is typing in loses the keyboard. niri does, whatever kind of window
is tapped. So with `display.direct_touch` the kiosk opens the touchscreen itself
and takes it for itself alone (EVIOCGRAB): the desktop sees no tap, and has the
touchscreen back as soon as the kiosk lets go of it or exits.

This file finds and decodes the device and knows nothing of Qt; touch.py puts
the result into the window. The card under System, Touch in the
settings window switches it on, or scripts/direct-touch.sh.
"""

from __future__ import annotations

import fcntl
import os
import pathlib
import struct
from dataclasses import dataclass, field

#: The controller in the Edge. A second device with the same ids imitates a
#: mouse; it has no multitouch axes and is passed over.
USB_ID = ("27c0", "0859")

EV_SYN, EV_ABS = 0x00, 0x03
SYN_REPORT, SYN_DROPPED = 0, 3
ABS_MT_SLOT, ABS_MT_POSITION_X, ABS_MT_POSITION_Y, ABS_MT_TRACKING_ID = 0x2F, 0x35, 0x36, 0x39
EVIOCGRAB = 0x40044590
#: struct input_event on 64 bit: a time of two longs, type, code, value.
EVENT = struct.Struct("llHHi")


def find(sysfs: pathlib.Path = pathlib.Path("/sys/class/input")) -> str | None:
    """The touchscreen's device file, or None while it is not there."""
    for entry in sorted(sysfs.glob("event*")):
        try:
            ids = tuple((entry / "device" / "id" / part).read_text().strip() for part in ("vendor", "product"))
            words = (entry / "device" / "capabilities" / "abs").read_text().split()
        except OSError:
            continue        # gone in between
        axes = 0
        for word in words:
            axes = axes << 64 | int(word, 16)
        if ids == USB_ID and axes >> ABS_MT_POSITION_X & 1:
            return f"/dev/input/{entry.name}"
    return None


def axis_range(fd: int, axis: int) -> tuple[int, int]:
    """The smallest and largest value of an axis (EVIOCGABS)."""
    info = fcntl.ioctl(fd, 0x80184540 + axis, bytes(24))
    return struct.unpack("6i", info)[1:3]


def grab(fd: int) -> None:
    fcntl.ioctl(fd, EVIOCGRAB, 1)


def open_device(path: str) -> int:
    return os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)


@dataclass
class Contact:
    x: int = 0
    y: int = 0
    down: bool = False      # as the device has it
    shown: bool = False     # as it was last reported
    moved: bool = False


@dataclass
class Decoder:
    """Kernel events in, one list of touches per report out.

    A touch is (slot, state, x, y) in the device's own units, the state being
    "press", "move", "still" or "release".
    """

    slots: dict[int, Contact] = field(default_factory=dict)
    slot: int = 0
    lost: bool = False
    rest: bytes = b""

    def feed(self, data: bytes) -> list[list[tuple[int, str, int, int]]]:
        data = self.rest + data
        whole = len(data) - len(data) % EVENT.size
        self.rest = data[whole:]
        frames = []
        for _, _, kind, code, value in EVENT.iter_unpack(data[:whole]):
            if kind == EV_SYN and code == SYN_DROPPED:
                # The kernel's buffer ran over. What is missing is unknown, so
                # every finger counts as lifted; the next touch is a new one.
                self.lost = True
                for contact in self.slots.values():
                    contact.down = False
            elif kind == EV_SYN and code == SYN_REPORT:
                self.lost = False
                if frame := self._frame():
                    frames.append(frame)
            elif kind == EV_ABS and not self.lost:
                self._axis(code, value)
        return frames

    def _axis(self, code: int, value: int) -> None:
        if code == ABS_MT_SLOT:
            self.slot = value
            return
        contact = self.slots.setdefault(self.slot, Contact())
        if code == ABS_MT_TRACKING_ID:
            contact.down = value >= 0
        elif code == ABS_MT_POSITION_X:
            contact.x, contact.moved = value, True
        elif code == ABS_MT_POSITION_Y:
            contact.y, contact.moved = value, True

    def _frame(self) -> list[tuple[int, str, int, int]]:
        frame = []
        for slot, contact in sorted(self.slots.items()):
            if contact.down and not contact.shown:
                state = "press"
            elif contact.down:
                state = "move" if contact.moved else "still"
            elif contact.shown:
                state = "release"
            else:
                continue
            contact.shown, contact.moved = contact.down, False
            frame.append((slot, state, contact.x, contact.y))
        # Nothing new when all of them stand still.
        return frame if any(state != "still" for _, state, _, _ in frame) else []


def place(value: int, limits: tuple[int, int], size: int, turned: bool) -> int:
    """A device coordinate as a pixel of the window, `turned` by 180 degrees."""
    low, high = limits
    share = min(1.0, max(0.0, (value - low) / max(1, high - low)))
    return round((1 - share if turned else share) * (size - 1))
