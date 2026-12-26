"""The IOKit, CoreFoundation and CoreGraphics calls behind touch on macOS, through ctypes."""

from __future__ import annotations

import ctypes
from collections.abc import Callable
from ctypes import (
    POINTER,
    byref,
    c_bool,
    c_char_p,
    c_double,
    c_int32,
    c_long,
    c_uint8,
    c_uint32,
    c_void_p,
)

ACCESS_LISTEN = 1
ACCESS_GRANTED = 0
SEIZE_DEVICE = 1
SUCCESS = 0
UTF8 = 0x08000100
NUMBER_SINT32 = 3

REPORT_CALLBACK = ctypes.CFUNCTYPE(None, c_void_p, c_int32, c_void_p, c_uint32, c_uint32,
                                   POINTER(c_uint8), c_long)
DEVICE_CALLBACK = ctypes.CFUNCTYPE(None, c_void_p, c_int32, c_void_p, c_void_p)


class Rect(ctypes.Structure):
    _fields_ = [("x", c_double), ("y", c_double), ("width", c_double), ("height", c_double)]


def _framework(name: str) -> ctypes.CDLL:
    return ctypes.CDLL(f"/System/Library/Frameworks/{name}.framework/{name}")


def _declare(library: ctypes.CDLL, name: str, returns, *arguments):
    function = getattr(library, name)
    function.restype, function.argtypes = returns, arguments
    return function


_core = _framework("CoreFoundation")
_iokit = _framework("IOKit")
_graphics = _framework("ApplicationServices")

_create_string = _declare(_core, "CFStringCreateWithCString", c_void_p, c_void_p, c_char_p, c_uint32)
_create_number = _declare(_core, "CFNumberCreate", c_void_p, c_void_p, c_long, c_void_p)
_create_dictionary = _declare(_core, "CFDictionaryCreateMutable", c_void_p, c_void_p, c_long,
                              c_void_p, c_void_p)
_set_value = _declare(_core, "CFDictionarySetValue", None, c_void_p, c_void_p, c_void_p)
_get_value = _declare(_core, "CFDictionaryGetValue", c_void_p, c_void_p, c_void_p)
_get_boolean = _declare(_core, "CFBooleanGetValue", c_bool, c_void_p)
_release = _declare(_core, "CFRelease", None, c_void_p)
_main_run_loop = _declare(_core, "CFRunLoopGetMain", c_void_p)

_check_access = _declare(_iokit, "IOHIDCheckAccess", c_uint32, c_uint32)
_request_access = _declare(_iokit, "IOHIDRequestAccess", c_bool, c_uint32)
_create_manager = _declare(_iokit, "IOHIDManagerCreate", c_void_p, c_void_p, c_uint32)
_set_matching = _declare(_iokit, "IOHIDManagerSetDeviceMatching", None, c_void_p, c_void_p)
_on_report = _declare(_iokit, "IOHIDManagerRegisterInputReportCallback", None, c_void_p,
                      REPORT_CALLBACK, c_void_p)
_on_removal = _declare(_iokit, "IOHIDManagerRegisterDeviceRemovalCallback", None, c_void_p,
                       DEVICE_CALLBACK, c_void_p)
_schedule = _declare(_iokit, "IOHIDManagerScheduleWithRunLoop", None, c_void_p, c_void_p, c_void_p)
_unschedule = _declare(_iokit, "IOHIDManagerUnscheduleFromRunLoop", None, c_void_p, c_void_p, c_void_p)
_open = _declare(_iokit, "IOHIDManagerOpen", c_uint32, c_void_p, c_uint32)
_close = _declare(_iokit, "IOHIDManagerClose", c_uint32, c_void_p, c_uint32)

_session = _declare(_graphics, "CGSessionCopyCurrentDictionary", c_void_p)
_list_displays = _declare(_graphics, "CGGetOnlineDisplayList", c_int32, c_uint32,
                          POINTER(c_uint32), POINTER(c_uint32))
_display_bounds = _declare(_graphics, "CGDisplayBounds", Rect, c_uint32)
_display_rotation = _declare(_graphics, "CGDisplayRotation", c_double, c_uint32)


def has_access() -> bool:
    """Whether macOS lets this process read input devices (Input Monitoring)."""
    return _check_access(ACCESS_LISTEN) == ACCESS_GRANTED


def request_access() -> bool:
    """Ask for Input Monitoring. macOS shows its question only the first time."""
    return _request_access(ACCESS_LISTEN)


def is_session_open() -> bool:
    """Whether this session is on the screen and not locked. No answer counts as locked."""
    session = _session()
    if not session:
        return False

    def is_set(name: bytes) -> bool:
        key = _create_string(None, name, UTF8)
        flag = _get_value(session, key)
        _release(key)
        return bool(flag) and _get_boolean(flag)

    try:
        return is_set(b"kCGSSessionOnConsoleKey") and not is_set(b"CGSSessionScreenIsLocked")
    finally:
        _release(session)


def get_rotation_degrees(x: int, y: int) -> int:
    """The rotation of the display whose top left corner is at this point of the desktop."""
    displays, count = (c_uint32 * 16)(), c_uint32()
    _list_displays(len(displays), displays, byref(count))
    for display in displays[:count.value]:
        bounds = _display_bounds(display)
        if (round(bounds.x), round(bounds.y)) == (x, y):
            return round(_display_rotation(display)) % 360
    return 0


class SeizedDevice:
    """A USB input device taken from macOS, which then sees none of its input.

    Callbacks run on the main thread, from the run loop Qt also uses. An unplugged device is taken
    again when it comes back.
    """

    def __init__(self, vendor_id: int, product_id: int, on_report: Callable[[bytes], None],
                 on_removed: Callable[[], None]) -> None:
        # Kept here: IOKit holds only the addresses.
        self._report_callback = REPORT_CALLBACK(
            lambda _context, _status, _sender, _type, _id, report, length:
                on_report(ctypes.string_at(report, length)))
        self._removal_callback = DEVICE_CALLBACK(lambda *_arguments: on_removed())
        self._mode = c_void_p.in_dll(_core, "kCFRunLoopCommonModes")
        self._manager = _create_manager(None, 0)
        self._match(vendor_id, product_id)
        _on_report(self._manager, self._report_callback, None)
        _on_removal(self._manager, self._removal_callback, None)
        _schedule(self._manager, _main_run_loop(), self._mode)

    def _match(self, vendor_id: int, product_id: int) -> None:
        matching = _create_dictionary(
            None, 0, ctypes.addressof(c_uint8.in_dll(_core, "kCFTypeDictionaryKeyCallBacks")),
            ctypes.addressof(c_uint8.in_dll(_core, "kCFTypeDictionaryValueCallBacks")))
        for name, number in ((b"VendorID", vendor_id), (b"ProductID", product_id)):
            key = _create_string(None, name, UTF8)
            boxed = _create_number(None, NUMBER_SINT32, byref(c_int32(number)))
            _set_value(matching, key, boxed)
            _release(key)
            _release(boxed)
        _set_matching(self._manager, matching)
        _release(matching)

    def open(self) -> int:
        """Take the device. Returns the IOReturn code, SUCCESS also while it is unplugged."""
        return _open(self._manager, SEIZE_DEVICE)

    def close(self) -> None:
        """Hand the device back to macOS. The object cannot be opened again."""
        _unschedule(self._manager, _main_run_loop(), self._mode)
        _close(self._manager, 0)
        _release(self._manager)
