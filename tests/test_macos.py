"""Tests for the Mac's graphics unit and temperatures, from recorded values."""

from __future__ import annotations

import plistlib
import sys
from pathlib import Path

import pytest

from backend import autostart, macos
from backend.modules import gpu, sensors


def _listing(**statistics: int) -> bytes:
    return plistlib.dumps([{"model": "Apple M1 Pro", "PerformanceStatistics": statistics}])


def test_gpu_reports_its_load_and_its_share_of_the_memory():
    card = macos.parse_gpu(
        _listing(**{"Device Utilization %": 32, "In use system memory": 400}), 1600)
    assert (card["name"], card["gpu_percent"]) == ("Apple M1 Pro GPU", 32)
    assert card["vram"] == {"used": 400, "total": 1600, "percent": 25.0}


@pytest.mark.parametrize("listing", [b"", _listing()])
def test_no_gpu_without_a_load(listing):
    assert macos.parse_gpu(listing, 1600) is None


def test_a_group_of_sensors_shows_its_hottest():
    readings = macos.group_temperatures([
        ("PMU tdie1", 37.44), ("PMU tdie2", 41.26), ("PMU tdie3", -12.0),
        ("gas gauge battery", 29.0), ("PMU tcal", 51.9)])
    assert [(r["display_chip"], r["temp_c"]) for r in readings] == [("SoC", 41.3), ("Battery", 29.0)]


async def test_gpu_module_takes_the_macs_unit(monkeypatch):
    card = macos.parse_gpu(_listing(**{"Device Utilization %": 5}), 1600)
    monkeypatch.setattr(gpu.sys, "platform", "darwin")
    monkeypatch.setattr(gpu.macos, "get_gpu", lambda: card)
    module = gpu.GpuModule({})
    await module.setup()
    answer = await module.poll()
    assert answer["available"] is True
    assert answer["cards"][0]["id"] == answer["default"] == macos.GPU_ID


@pytest.mark.skipif(sys.platform != "darwin", reason="reads the Mac's own sensors")
async def test_sensors_module_reads_this_mac():
    module = sensors.SensorsModule({})
    await module.setup()
    answer = await module.poll()
    assert answer["available"] is True
    assert all(1 <= reading["temp_c"] <= 130 for reading in answer["readings"])


@pytest.fixture
def mac_home(monkeypatch, tmp_path):
    monkeypatch.setattr(autostart.sys, "platform", "darwin")
    monkeypatch.setattr(autostart, "MACOS_APP", tmp_path / "EdgeDash.app")
    monkeypatch.setattr(autostart, "MACOS_AGENT", tmp_path / "LaunchAgents" / "login.plist")
    return tmp_path


def test_autostart_writes_and_removes_the_login_item(mac_home):
    assert autostart.status().enabled is False
    assert autostart.set_enabled(True).enabled is True
    item = plistlib.loads((mac_home / "LaunchAgents" / "login.plist").read_bytes())
    assert item["ProgramArguments"][1:] == ["--background"]
    assert autostart.set_enabled(False).enabled is False


def test_autostart_is_off_after_the_app_moved_until_switched_on_again(mac_home, monkeypatch):
    autostart.set_enabled(True)
    monkeypatch.setattr(autostart, "MACOS_APP", mac_home / "Other folder" / "EdgeDash.app")
    assert autostart.status().enabled is False
    assert autostart.set_enabled(True).enabled is True


def test_autostart_ignores_a_broken_login_item(mac_home):
    agent = mac_home / "LaunchAgents" / "login.plist"
    agent.parent.mkdir()
    agent.write_text("<plist")
    assert autostart.status().enabled is False


def test_the_app_is_found_from_the_code_in_it():
    app = Path("/Volumes/Disk/EdgeDash.app")
    assert autostart.find_macos_app(app / "Contents" / "Resources" / "dashboard") == app
    assert autostart.find_macos_app(Path("/Users/someone/EdgeDisplayWidgets")) is None


@pytest.mark.parametrize("app", [
    None, Path("/private/var/folders/x/T/AppTranslocation/1234/d/EdgeDash.app")])
def test_autostart_needs_an_app_in_a_lasting_folder(mac_home, monkeypatch, app):
    monkeypatch.setattr(autostart, "MACOS_APP", app)
    assert autostart.status().supported is False
    with pytest.raises(autostart.AutostartUnavailable):
        autostart.set_enabled(True)
