"""The graphics unit and the temperatures of a Mac with Apple silicon. Neither needs root."""

from __future__ import annotations

import ctypes
import plistlib
from collections.abc import Iterable, Iterator
from ctypes import (
    byref,
    c_bool,
    c_char_p,
    c_double,
    c_int32,
    c_int64,
    c_long,
    c_uint8,
    c_uint32,
    c_void_p,
)
from typing import Any

import psutil

from . import host

GPU_COMMAND = ("/usr/sbin/ioreg", "-a", "-r", "-d", "1", "-c", "IOAccelerator")
GPU_ID = "apple"

UTF8 = 0x08000100
NUMBER_SINT32 = 3
#: The HID page and usage under which Apple lists temperature sensors.
SENSOR_MATCHING = {b"PrimaryUsagePage": 0xFF00, b"PrimaryUsage": 0x0005}
TEMPERATURE_EVENT = 15
TEMPERATURE_FIELD = TEMPERATURE_EVENT << 16

#: Start of a sensor's name, and the chip and label the tile shows for it. Chips have many
#: sensors with the same few names, so each group becomes one reading.
SENSOR_GROUPS = (
    ("PMU tdie", "SoC", "Die"),
    ("pACC MTR", "CPU", "P-Cores"),
    ("eACC MTR", "CPU", "E-Cores"),
    ("GPU MTR", "GPU", "GPU"),
    ("NAND", "SSD", "NAND"),
    ("gas gauge battery", "Battery", "Cells"),
)
#: Sensors without a value answer with zero or nonsense.
PLAUSIBLE_C = (1.0, 130.0)


def get_gpu() -> dict[str, Any] | None:
    """The graphics unit as the `gpu` module reports a card, or None when there is none."""
    listing = host.run(GPU_COMMAND, timeout=5.0).stdout
    return parse_gpu(listing.encode(), psutil.virtual_memory().total)


def parse_gpu(listing: bytes, total_memory_bytes: int) -> dict[str, Any] | None:
    for accelerator in plistlib.loads(listing) if listing.strip() else []:
        statistics = accelerator.get("PerformanceStatistics") or {}
        if "Device Utilization %" not in statistics:
            continue
        used_bytes = int(statistics.get("In use system memory", 0))
        return {
            "id": GPU_ID,
            "name": f"{accelerator.get('model', 'Apple')} GPU",
            "vendor": "apple",
            "integrated": True,
            "gpu_percent": int(statistics["Device Utilization %"]),
            # The graphics unit shares the computer's memory.
            "vram": {"used": used_bytes, "total": total_memory_bytes,
                     "percent": used_bytes / total_memory_bytes * 100.0},
            "temp_c": None,
            "power_w": None,
            "fan_percent": None,
            "clocks": {"graphics_mhz": None, "memory_mhz": None},
        }
    return None


def group_temperatures(sensors: Iterable[tuple[str, float]]) -> list[dict[str, Any]]:
    """One reading for each group of sensors: the hottest of them."""
    hottest: dict[tuple[str, str, str], float] = {}
    for name, celsius in sensors:
        if not PLAUSIBLE_C[0] <= celsius <= PLAUSIBLE_C[1]:
            continue
        group = next((group for group in SENSOR_GROUPS if name.startswith(group[0])), None)
        if group is not None:
            hottest[group] = max(celsius, hottest.get(group, celsius))
    return [
        {"id": f"apple:{group[0]}", "chip": group[1], "label": group[2],
         "display_chip": group[1], "display_label": group[2],
         "temp_c": round(hottest[group], 1), "primary": True}
        for group in SENSOR_GROUPS if group in hottest
    ]


class TemperatureClient:
    """Reads the temperature sensors through IOKit's HID event system, which Apple does not document."""

    def __init__(self) -> None:
        self._core = _open_framework("CoreFoundation")
        self._iokit = _open_framework("IOKit")
        core, iokit = self._core, self._iokit
        self._create_string = _declare(core, "CFStringCreateWithCString", c_void_p,
                                       c_void_p, c_char_p, c_uint32)
        self._get_text = _declare(core, "CFStringGetCString", c_bool,
                                  c_void_p, c_char_p, c_long, c_uint32)
        self._get_count = _declare(core, "CFArrayGetCount", c_long, c_void_p)
        self._get_item = _declare(core, "CFArrayGetValueAtIndex", c_void_p, c_void_p, c_long)
        self._release = _declare(core, "CFRelease", None, c_void_p)
        self._copy_services = _declare(iokit, "IOHIDEventSystemClientCopyServices", c_void_p, c_void_p)
        self._copy_property = _declare(iokit, "IOHIDServiceClientCopyProperty", c_void_p,
                                       c_void_p, c_void_p)
        self._copy_event = _declare(iokit, "IOHIDServiceClientCopyEvent", c_void_p,
                                    c_void_p, c_int64, c_int32, c_int64)
        self._get_float = _declare(iokit, "IOHIDEventGetFloatValue", c_double, c_void_p, c_int32)
        self._name_key = self._create_string(None, b"Product", UTF8)
        self._client = _declare(iokit, "IOHIDEventSystemClientCreate", c_void_p, c_void_p)(None)
        if not self._client:
            raise OSError("no HID event system")
        self._match_sensors()

    def _match_sensors(self) -> None:
        core = self._core
        create_number = _declare(core, "CFNumberCreate", c_void_p, c_void_p, c_long, c_void_p)
        create_dictionary = _declare(core, "CFDictionaryCreateMutable", c_void_p,
                                     c_void_p, c_long, c_void_p, c_void_p)
        set_value = _declare(core, "CFDictionarySetValue", None, c_void_p, c_void_p, c_void_p)
        set_matching = _declare(self._iokit, "IOHIDEventSystemClientSetMatching", c_int32,
                                c_void_p, c_void_p)
        matching = create_dictionary(
            None, 0, ctypes.addressof(c_uint8.in_dll(core, "kCFTypeDictionaryKeyCallBacks")),
            ctypes.addressof(c_uint8.in_dll(core, "kCFTypeDictionaryValueCallBacks")))
        for name, number in SENSOR_MATCHING.items():
            key = self._create_string(None, name, UTF8)
            boxed = create_number(None, NUMBER_SINT32, byref(c_int32(number)))
            set_value(matching, key, boxed)
            self._release(key)
            self._release(boxed)
        set_matching(self._client, matching)
        self._release(matching)

    def list_readings(self) -> list[dict[str, Any]]:
        return group_temperatures(self._list_sensors())

    def _list_sensors(self) -> Iterator[tuple[str, float]]:
        services = self._copy_services(self._client)
        if not services:
            return
        try:
            for index in range(self._get_count(services)):
                service = self._get_item(services, index)
                event = self._copy_event(service, TEMPERATURE_EVENT, 0, 0)
                if not event:
                    continue
                celsius = self._get_float(event, TEMPERATURE_FIELD)
                self._release(event)
                yield self._get_name(service), celsius
        finally:
            self._release(services)

    def _get_name(self, service: int) -> str:
        text = self._copy_property(service, self._name_key)
        if not text:
            return ""
        buffer = ctypes.create_string_buffer(128)
        self._get_text(text, buffer, len(buffer), UTF8)
        self._release(text)
        return buffer.value.decode(errors="replace")


def _open_framework(name: str) -> ctypes.CDLL:
    return ctypes.CDLL(f"/System/Library/Frameworks/{name}.framework/{name}")


def _declare(library: ctypes.CDLL, name: str, returns, *arguments):
    function = getattr(library, name)
    function.restype, function.argtypes = returns, arguments
    return function
