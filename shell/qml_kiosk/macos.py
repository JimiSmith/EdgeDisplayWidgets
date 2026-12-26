"""What the kiosk window needs from AppKit on a Mac, called without PyObjC."""

from __future__ import annotations

import ctypes
from collections.abc import MutableMapping

ACTIVATION_POLICY_ACCESSORY = 1
#: NSStatusWindowLevel, one above the menu bar that macOS can draw on every screen.
STATUS_WINDOW_LEVEL = 25
#: NSWindowCollectionBehavior: CanJoinAllSpaces, Stationary and IgnoresCycle.
ON_EVERY_SPACE = 1 << 0 | 1 << 4 | 1 << 6


def _send(receiver: int, selector: bytes, *arguments: int, returns=None):
    """Send an Objective-C message whose arguments are all NSInteger or NSUInteger."""
    objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    signature = ctypes.CFUNCTYPE(returns, ctypes.c_void_p, ctypes.c_void_p,
                                 *[ctypes.c_long] * len(arguments))
    return signature(("objc_msgSend", objc))(receiver, objc.sel_registerName(selector), *arguments)


def prevent_activation(environ: MutableMapping[str, str]) -> None:
    """Keep Qt from taking the focus at start. Call before the application exists."""
    environ.setdefault("QT_MAC_DISABLE_FOREGROUND_APPLICATION_TRANSFORM", "1")


def hide_from_dock() -> None:
    """Take the kiosk out of the Dock and Cmd+Tab. Its windows can still get the keyboard."""
    objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    objc.objc_getClass.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    application = _send(objc.objc_getClass(b"NSApplication"), b"sharedApplication",
                        returns=ctypes.c_void_p)
    _send(application, b"setActivationPolicy:", ACTIVATION_POLICY_ACCESSORY, returns=ctypes.c_bool)


def keep_visible(window) -> None:
    """Keep a Qt.Tool window shown while another application is active.

    Qt reads the property when it creates the native window, so call this before the first show().
    """
    window.setProperty("_q_macAlwaysShowToolWindow", True)


def cover_screen(window, screen) -> None:
    """Show the window over the whole screen, menu bar included, on every Space.

    macOS full screen is not used: it moves the window to a Space of its own and takes the focus.
    """
    window.setScreen(screen)
    window.setGeometry(screen.geometry())
    window.show()
    native_window = _send(int(window.winId()), b"window", returns=ctypes.c_void_p)
    _send(native_window, b"setLevel:", STATUS_WINDOW_LEVEL)
    # A see-through window would get a shadow around every tile.
    _send(native_window, b"setHasShadow:", 0)
    _send(native_window, b"setCollectionBehavior:", ON_EVERY_SPACE)


__all__ = ["cover_screen", "hide_from_dock", "keep_visible", "prevent_activation"]
