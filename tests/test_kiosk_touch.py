"""Tests for the touchscreen read directly: finding, decoding, placing."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shell" / "qml_kiosk"))

import touchscreen as t  # noqa: E402


def events(*items) -> bytes:
    return b"".join(t.EVENT.pack(0, 0, *item) for item in items)


def finger(slot, x=None, y=None, tracking=None):
    out = [(t.EV_ABS, t.ABS_MT_SLOT, slot)]
    for code, value in ((t.ABS_MT_TRACKING_ID, tracking), (t.ABS_MT_POSITION_X, x), (t.ABS_MT_POSITION_Y, y)):
        if value is not None:
            out.append((t.EV_ABS, code, value))
    return out


REPORT = (t.EV_SYN, t.SYN_REPORT, 0)


def test_tap_and_move():
    d = t.Decoder()
    assert d.feed(events(*finger(0, 10, 20, 5), REPORT)) == [[(0, "press", 10, 20)]]
    assert d.feed(events(*finger(0, x=15), REPORT)) == [[(0, "move", 15, 20)]]
    assert d.feed(events(*finger(0, tracking=-1), REPORT)) == [[(0, "release", 15, 20)]]
    assert d.feed(events(REPORT)) == []


def test_two_fingers_and_events_cut_in_half():
    d = t.Decoder()
    data = events(*finger(0, 1, 2, 5), *finger(1, 3, 4, 6), REPORT, *finger(1, y=9), REPORT)
    assert d.feed(data[:30]) == []
    assert d.feed(data[30:]) == [[(0, "press", 1, 2), (1, "press", 3, 4)],
                                 [(0, "still", 1, 2), (1, "move", 3, 9)]]


def test_lost_events_lift_every_finger():
    d = t.Decoder()
    d.feed(events(*finger(0, 1, 2, 5), REPORT))
    lost = events((t.EV_SYN, t.SYN_DROPPED, 0), *finger(0, x=50), REPORT)
    assert d.feed(lost) == [[(0, "release", 1, 2)]]


def test_place_turns_with_the_picture():
    assert [t.place(v, (0, 1000), 2561, False) for v in (0, 500, 1000, 2000)] == [0, 1280, 2560, 2560]
    assert [t.place(v, (0, 1000), 2561, True) for v in (0, 1000)] == [2560, 0]


def test_find_passes_over_the_imitated_mouse(tmp_path):
    def device(name, vendor, abs_):
        for file, text in (("id/vendor", vendor), ("id/product", "0859"), ("capabilities/abs", abs_)):
            path = tmp_path / name / "device" / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text + "\n")
    device("event1", "27c0", "3")
    device("event2", "1234", "260800000000003")
    assert t.find(tmp_path) is None
    device("event3", "27c0", "260800000000003")
    assert t.find(tmp_path) == "/dev/input/event3"
