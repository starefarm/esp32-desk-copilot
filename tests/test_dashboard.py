"""Integration tests for the sanitized local dashboard HTTP + SQLite backend."""
from __future__ import annotations

import importlib.util
import io
import json
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SERVER_PATH = ROOT / "dashboard" / "server.py"


def _load_server_module(db_path: Path, cfg_path: Path):
    os.environ["ENV_DASHBOARD_DB"] = str(db_path)
    os.environ["ENV_DASHBOARD_CONFIG"] = str(cfg_path)
    os.environ["ENV_DASHBOARD_GEOLOCATE"] = "0"
    spec = importlib.util.spec_from_file_location("desk_dashboard_test_server", SERVER_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.load_config()
    return mod


class _FakeSocket:
    """In-memory socket shim so BaseHTTPRequestHandler runs without binding ports."""

    def __init__(self, raw_request: bytes) -> None:
        self._in = io.BytesIO(raw_request)
        self._out = io.BytesIO()

    def makefile(self, mode: str, *_args, **_kwargs):
        return self._in if "r" in mode else self._out

    def sendall(self, data: bytes) -> None:
        self._out.write(data)

    def close(self) -> None:
        pass

    @property
    def raw_response(self) -> bytes:
        return self._out.getvalue()


class _FakeServer:
    server_name = "127.0.0.1"
    server_port = 8765


def _dispatch(mod, method: str, path: str, payload: dict | None = None) -> tuple[int, dict | str]:
    body_bytes = b""
    headers = ["Host: 127.0.0.1:8765"]
    if payload is not None:
        body_bytes = json.dumps(payload).encode("utf-8")
        headers.append("Content-Type: application/json")
        headers.append(f"Content-Length: {len(body_bytes)}")
    raw_req = f"{method} {path} HTTP/1.1\r\n" + "\r\n".join(headers) + "\r\n\r\n"
    sock = _FakeSocket(raw_req.encode("utf-8") + body_bytes)
    mod.Handler(sock, ("127.0.0.1", 54321), _FakeServer())
    raw_resp = sock.raw_response
    head, _, body = raw_resp.partition(b"\r\n\r\n")
    head_lines = head.decode("utf-8", errors="replace").splitlines()
    status = int(head_lines[0].split()[1])
    hdrs = {k.lower(): v.strip() for line in head_lines[1:] if ":" in line for k, v in [line.split(":", 1)]}
    text = body.decode("utf-8", errors="replace")
    if "json" in hdrs.get("content-type", ""):
        return status, json.loads(text)
    return status, text


@pytest.fixture()
def dashboard_app(tmp_path):
    db_path = tmp_path / "test_env.sqlite3"
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text((ROOT / "dashboard" / "config.example.json").read_text(encoding="utf-8"), encoding="utf-8")
    mod = _load_server_module(db_path, cfg_path)
    try:
        yield mod, cfg_path
    finally:
        mod._conn.close()


def test_dashboard_health_and_index(dashboard_app):
    mod, _ = dashboard_app
    code, body = _dispatch(mod, "GET", "/api/health")
    assert code == 200 and body == {"ok": True}

    code, html = _dispatch(mod, "GET", "/")
    assert code == 200
    assert "Desk Environment Dashboard" in html
    assert "车内" not in html


def test_dashboard_ingest_latest_and_history_with_radar(dashboard_app):
    mod, _ = dashboard_app
    code, latest_empty = _dispatch(mod, "GET", "/api/latest")
    assert code == 200 and latest_empty["online"] is False

    # 1. Backward-compatible 3-field ingest
    code, res1 = _dispatch(mod, "POST", "/api/ingest", {"temp": 24.5, "humi": 52.0, "pres": 1008.2})
    assert code == 200 and res1["ok"] is True

    # 2. Full ESP32 Desk Copilot ingest including optional LD2410C radar presence
    code, res2 = _dispatch(
        mod, "POST", "/api/ingest",
        {"temp": 24.8, "humi": 51.4, "pres": 1008.5, "presence": True, "distance_cm": 64.2},
    )
    assert code == 200 and res2["ok"] is True

    code, latest = _dispatch(mod, "GET", "/api/latest")
    assert code == 200
    assert latest["online"] is True
    assert latest["temp"] == 24.8
    assert latest["humi"] == 51.4
    assert latest["pres"] == 1008.5
    assert latest["presence"] is True
    assert latest["distance_cm"] == 64.2
    assert latest["altitude_m"] is not None

    code, hist = _dispatch(mod, "GET", "/api/history?minutes=60")
    assert code == 200
    assert len(hist["data"]) == 2
    assert hist["data"][0]["presence"] is None
    assert hist["data"][1]["presence"] is True
    assert hist["data"][1]["distance_cm"] == 64.2


def test_dashboard_calibration_and_error_handling(dashboard_app):
    mod, cfg_path = dashboard_app
    _dispatch(mod, "POST", "/api/ingest", {"temp": 25.0, "humi": 50.0, "pres": 955.0})

    # Offsets
    code, cal = _dispatch(mod, "POST", "/api/calibrate", {"temp_offset": -0.5, "humi_offset": 2.0})
    assert code == 200 and cal["ok"] is True
    _, latest = _dispatch(mod, "GET", "/api/latest")
    assert latest["temp"] == 24.5
    assert latest["humi"] == 52.0

    # Manual known altitude -> computes sea-level reference pressure
    code, alt_cal = _dispatch(mod, "POST", "/api/calibrate", {"known_altitude_m": 500.0})
    assert code == 200 and alt_cal["ok"] is True
    assert alt_cal["mode"] == "manual"
    assert 1000.0 <= alt_cal["sea_level_hpa"] <= 1030.0
    saved = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert saved["mode"] == "manual"

    # Malformed ingest, non-finite numbers, oversized payloads, and unknown routes rejected cleanly
    code, bad = _dispatch(mod, "POST", "/api/ingest", {"temp": "not-a-number"})
    assert code == 400 and "error" in bad
    code, bad_nan = _dispatch(mod, "POST", "/api/ingest", {"temp": float("nan"), "humi": 50.0, "pres": 1000.0})
    assert code == 400 and "error" in bad_nan
    code, bad_inf = _dispatch(mod, "POST", "/api/ingest", {"temp": 25.0, "humi": 50.0, "pres": 1000.0, "distance_cm": float("inf")})
    assert code == 400 and "error" in bad_inf
    code, bad_cal = _dispatch(mod, "POST", "/api/calibrate", {"pad": "x" * 5000})
    assert code == 400 and "error" in bad_cal
    code, bad_loc = _dispatch(mod, "POST", "/api/location", {"pad": "x" * 5000})
    assert code == 400 and "error" in bad_loc
    code, not_found = _dispatch(mod, "POST", "/api/unknown", {})
    assert code == 404

    # Frontend guards against null lat/lon and renders radar presence badge
    _, html = _dispatch(mod, "GET", "/")
    assert "radarBadge" in html
    assert "hasCoord" in html


def test_dashboard_online_timeout_exceeds_firmware_interval_and_demo_simulator(dashboard_app):
    mod, _ = dashboard_app
    # Firmware update_interval is 30s; dashboard timeout must be comfortably larger to avoid offline flicker.
    assert mod.ONLINE_TIMEOUT_S >= 60.0

    demo_spec = importlib.util.spec_from_file_location("desk_demo_ingest", ROOT / "dashboard" / "demo_ingest.py")
    assert demo_spec and demo_spec.loader
    demo = importlib.util.module_from_spec(demo_spec)
    demo_spec.loader.exec_module(demo)

    occupied = demo.make_sample(0)
    clear = demo.make_sample(10)
    assert occupied["presence"] is True and "distance_cm" in occupied
    assert clear["presence"] is False and "distance_cm" not in clear

    code, res = _dispatch(mod, "POST", "/api/ingest", occupied)
    assert code == 200 and res["ok"] is True
    _, latest = _dispatch(mod, "GET", "/api/latest")
    assert latest["online"] is True
    assert latest["presence"] is True
    assert latest["distance_cm"] == occupied["distance_cm"]
