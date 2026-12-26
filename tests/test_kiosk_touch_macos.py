"""Tests for the Edge's touch reports as macOS hands them out."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shell" / "qml_kiosk"))

from touchreport import Contact, parse_report  # noqa: E402


def test_finger_down_with_its_position():
    assert parse_report(bytes([7, 1, 0xFF, 0x3F, 0x7F, 0x25, 0])) == Contact(True, 16383, 9599)


def test_finger_lifted():
    assert parse_report(bytes([7, 0, 0x10, 0x00, 0x20, 0x00, 0])) == Contact(False, 16, 32)


@pytest.mark.parametrize("report", [b"", bytes([7, 1, 0]), bytes([13, 1, 0, 0, 0, 0, 0])])
def test_other_reports_are_no_touch(report):
    assert parse_report(report) is None
