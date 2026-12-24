"""Taps on the Edge that niri never sees, for the Touch card.

With `display.direct_touch` the kiosk reads the touchscreen itself (see
shell/qml_kiosk/touch.py). This module answers whether that is offered here,
gives and takes the permission it needs, and looks at how niri has laid out
the screens. How it goes comes from the kiosk, over its WebSocket.

Only offered on niri. The kiosk has to know when the session is locked, or
one could tap through the lock screen, and niri is the compositor known to
tell logind.
"""

from __future__ import annotations

import json
import os
import shlex
import socket
import subprocess
from pathlib import Path
from typing import Any

from loguru import logger

from . import device_mode, host

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "direct-touch.sh"
#: Written by the script. Its presence is all that is read here.
RULE = Path("/etc/udev/rules.d/71-edge-dashboard-touch.rules")
#: Someone has to type a password meanwhile.
PASSWORD_TIMEOUT_S = 300.0
#: What the kiosk may say about the touchscreen, see touch.py there.
STATES = ("off", "reading", "waiting", "sideways", "permission", "error", "video")
#: A pointer can jump a small gap in one quick movement, but not this one.
APART_PX = 1000


def offered(enabled: bool) -> bool:
    """Whether the card is shown. Device mode does the same job in another
    way; what is switched on can always be switched off again."""
    if "niri" not in os.environ.get("XDG_CURRENT_DESKTOP", "").lower():
        return False
    return enabled or not device_mode.installed()


def permitted() -> bool:
    return RULE.is_file()


def change_permission(give: bool) -> bool:
    """Ask for the password and write or remove the udev rule."""
    try:
        result = host.run(["pkexec", str(SCRIPT), "grant" if give else "revoke"], timeout=PASSWORD_TIMEOUT_S)
        if result.returncode != 0:
            logger.warning(f"touch permission: {result.stderr.strip()[-300:]}")
            return False
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning(f"touch permission: {exc}")
        return False
    return permitted() is give


def command(give: bool) -> str:
    """The same by hand, for a desktop where nothing asks for a password."""
    return shlex.join(["sudo", str(SCRIPT), "grant" if give else "revoke"])


def kiosk_report(text: str) -> dict[str, str] | None:
    """What a kiosk sent about itself, or None for anything else."""
    if len(text) > 1000:
        return None
    try:
        report = json.loads(text)["kiosk"]
        state, output = report["touch"], report["output"]
    except (ValueError, TypeError, KeyError):
        return None
    if state not in STATES or not isinstance(output, str):
        return None
    return {"touch": state, "output": output}


# ----------------------------------------------------------------- the screens


def niri_outputs() -> dict[str, Any]:
    """niri's screens by name; empty when it does not answer."""
    path = os.environ.get("NIRI_SOCKET")
    if not path:
        return {}
    try:
        with socket.socket(socket.AF_UNIX) as niri:
            niri.settimeout(1.0)
            niri.connect(path)
            niri.sendall(b'"Outputs"\n')
            with niri.makefile("rb") as answer:
                outputs = json.loads(answer.readline())["Ok"]["Outputs"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.debug(f"niri did not tell its screens: {exc}")
        return {}
    return outputs if isinstance(outputs, dict) else {}


def _gap(a: dict[str, int], b: dict[str, int]) -> int:
    """How far apart two screens are, on the axis where it is more."""
    return max(a["x"] - b["x"] - b["width"], b["x"] - a["x"] - a["width"],
               a["y"] - b["y"] - b["height"], b["y"] - a["y"] - a["height"])


def layout(outputs: dict[str, Any], edge: str = "") -> dict[str, Any] | None:
    """Whether the pointer can get to the Edge, and the config that stops it.

    `edge` is the screen the kiosk says it is on. None when the Edge is not
    among the screens or is the only one.
    """
    shown = {name: out["logical"] for name, out in outputs.items() if out.get("logical")}
    if edge not in shown:
        edge = next((name for name in shown if "XENEON EDGE" in str(outputs[name].get("model")).upper()), "")
    others = {name: place for name, place in shown.items() if name != edge}
    if not edge or not others:
        return None
    apart = all(_gap(shown[edge], other) >= APART_PX for other in others.values())
    x, y = shown[edge]["x"], shown[edge]["y"]
    if not apart:
        x, y = 0, max(10000, max(o["y"] + o["height"] for o in others.values()) + 5000)
    main = max(others, key=lambda name: others[name]["width"] * others[name]["height"])

    lines = [f"output {_quoted(edge)} {{", f"    position x={x} y={y}", "}"]
    for name, place in others.items():
        lines += [f"output {_quoted(name)} {{", f"    position x={place['x']} y={place['y']}",
                  *(["    focus-at-startup"] if name == main else []), "}"]
    lines += ["window-rule {", '    match app-id="^edge-dashboard$"',
              f"    open-on-output {_quoted(edge)}", "    open-focused false", "}"]
    return {"edge": edge, "apart": apart, "config": "\n".join(lines) + "\n"}


def _quoted(name: str) -> str:
    """A KDL string."""
    return json.dumps(name, ensure_ascii=False)


def status(enabled: bool, kiosk: dict[str, str] | None) -> dict[str, Any]:
    """Everything the card shows. `kiosk` is None while none is connected."""
    if not offered(enabled):
        return {"offered": False}
    return {
        "offered": True,
        "enabled": enabled,
        "permitted": permitted(),
        "state": kiosk["touch"] if kiosk else None,
        "layout": layout(niri_outputs(), kiosk["output"] if kiosk else ""),
    }


__all__ = ["change_permission", "command", "kiosk_report", "layout", "offered", "permitted", "status"]
