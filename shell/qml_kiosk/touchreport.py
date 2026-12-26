"""The report the Edge's touchscreen sends to a Mac, without Qt or macOS calls.

On macOS the controller reports one finger, through its mouse interface:
report id, buttons, x and y (16 bit, little endian), wheel.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

VENDOR_ID, PRODUCT_ID = 0x27C0, 0x0859
REPORT_ID = 7
REPORT = struct.Struct("<BBHH")
X_LIMITS = (0, 16383)
Y_LIMITS = (0, 9599)


@dataclass(frozen=True)
class Contact:
    is_down: bool
    x: int
    y: int


def parse_report(report: bytes) -> Contact | None:
    """The finger in a report, or None when it is not a touch report."""
    if len(report) < REPORT.size or report[0] != REPORT_ID:
        return None
    _, buttons, x, y = REPORT.unpack_from(report)
    return Contact(bool(buttons & 1), x, y)
