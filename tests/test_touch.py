"""The Touch card: when it is offered, the switch, the permission, the layout.

Nothing here asks for a password or reads this machine's screens.
"""

from __future__ import annotations

import json
import subprocess

import pytest
import yaml
from fastapi.testclient import TestClient

from backend import device_mode, touch
from backend.main import create_app


def screen(x, y, width, height, model="Some monitor"):
    return {"model": model, "logical": {"x": x, "y": y, "width": width, "height": height}}


EDGE = "XENEON EDGE"


@pytest.fixture
def ran(monkeypatch, tmp_path):
    """niri, no rule yet, and a pkexec that writes it unless told otherwise."""
    rule = tmp_path / "rule"
    calls: list[list[str]] = []

    def run(command, *, timeout):
        calls.append(command)
        if command[0] == "pkexec" and ran_ok["ok"]:
            rule.write_text("") if command[-1] == "grant" else rule.unlink()
        return subprocess.CompletedProcess(command, 0 if ran_ok["ok"] else 126, "", "")

    ran_ok = {"ok": True}
    monkeypatch.setattr(touch, "RULE", rule)
    monkeypatch.setattr(touch.host, "run", run)
    monkeypatch.setattr(touch, "niri_outputs", dict)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "niri")
    calls_and_ok = type("Ran", (), {"calls": calls, "ok": ran_ok, "rule": rule})
    return calls_and_ok


@pytest.fixture
def config(tmp_path, monkeypatch):
    path = tmp_path / "config.yaml"
    path.write_text("modules: {}\npages: []\n")
    monkeypatch.setenv("EDGE_CONFIG", str(path))
    return path


def saved(path) -> bool:
    return yaml.safe_load(path.read_text())["display"]["direct_touch"]


def test_offered_on_niri_without_device_mode(monkeypatch):
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    assert not touch.offered(False) and not touch.offered(True)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "niri")
    assert touch.offered(False)
    monkeypatch.setattr(device_mode, "installed", lambda: True)
    assert not touch.offered(False)
    assert touch.offered(True)      # or it could not be switched off


def test_elsewhere_it_cannot_be_switched_on(ran, config, monkeypatch):
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
    with TestClient(create_app()) as client:
        assert client.get("/api/touch").json() == {"offered": False}
        assert client.post("/api/touch", json={"enabled": True}).status_code == 409
    assert ran.calls == []


def test_the_password_is_asked_once(ran, config):
    with TestClient(create_app()) as client:
        assert client.post("/api/touch", json={"enabled": True}).json()["enabled"]
        assert saved(config)
        assert client.delete("/api/touch/permission").status_code == 409
        client.post("/api/touch", json={"enabled": False})
        assert not saved(config)
        client.post("/api/touch", json={"enabled": True})
        assert [c[-1] for c in ran.calls] == ["grant"]
        client.post("/api/touch", json={"enabled": False})
        assert not client.delete("/api/touch/permission").json()["permitted"]
        assert [c[-1] for c in ran.calls] == ["grant", "revoke"]


def test_without_the_password_nothing_changes(ran, config):
    ran.ok["ok"] = False
    before = config.read_text()
    with TestClient(create_app()) as client:
        answer = client.post("/api/touch", json={"enabled": True}).json()
    assert not answer["enabled"]
    assert answer["command"].startswith("sudo ") and answer["command"].endswith("direct-touch.sh grant")
    assert config.read_text() == before


def test_other_display_settings_leave_the_switch_alone(ran, config):
    with TestClient(create_app()) as client:
        draft = client.get("/api/settings").json()["display"]
        client.post("/api/touch", json={"enabled": True})
        client.post("/api/settings", json={"display": {**draft, "pixel_shift": False}})
        assert client.get("/api/touch").json()["enabled"]


def test_the_state_is_the_connected_kiosks(ran, config):
    with TestClient(create_app()) as client:
        assert client.get("/api/touch").json()["state"] is None
        with client.websocket_connect("/ws") as ws:
            ws.send_text("hello")
            ws.send_text(json.dumps({"kiosk": {"touch": "permission", "output": "DP-1"}}))
            for _ in range(100):
                if client.get("/api/touch").json()["state"] == "permission":
                    break
            else:
                raise AssertionError("the report did not arrive")
            # The rule is there and the kiosk still refused: given anew.
            ran.rule.write_text("")
            client.post("/api/touch", json={"enabled": True})
            assert [c[-1] for c in ran.calls] == ["grant"]
        for _ in range(100):
            if client.get("/api/touch").json()["state"] is None:
                break
        else:
            raise AssertionError("a kiosk that left is still shown")


@pytest.mark.parametrize("text", ["", "[]", "1", '{"kiosk": 1}', '{"kiosk": {"touch": "x", "output": ""}}',
                                  '{"kiosk": {"touch": "off", "output": 3}}',
                                  '{"kiosk": {"touch": [], "output": ""}}'])
def test_other_messages_are_no_report(text):
    assert touch.kiosk_report(text) is None


def test_layout_beside_each_other():
    found = touch.layout({"DP-1": screen(0, 0, 2048, 576, EDGE), "DP-3": screen(2048, 0, 2560, 1440)})
    assert found["edge"] == "DP-1" and not found["apart"]
    assert 'output "DP-1" {\n    position x=0 y=10000\n}' in found["config"]
    assert 'output "DP-3" {\n    position x=2048 y=0\n    focus-at-startup\n}' in found["config"]


def test_layout_apart_keeps_its_place():
    found = touch.layout({"A": screen(0, 9000, 2048, 576), "B": screen(0, 0, 2560, 1440)}, "A")
    assert found["apart"]
    assert "position x=0 y=9000" in found["config"]
    # A small gap is one a quick movement jumps over.
    assert not touch.layout({"A": screen(0, 1500, 9, 9), "B": screen(0, 0, 2560, 1440)}, "A")["apart"]


def test_layout_without_an_edge_or_another_screen():
    assert touch.layout({}) is None
    assert touch.layout({"B": screen(0, 0, 2560, 1440)}) is None
    assert touch.layout({"A": screen(0, 0, 2560, 720, EDGE), "B": {"model": "off", "logical": None}}) is None
