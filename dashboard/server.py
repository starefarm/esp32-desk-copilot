#!/usr/bin/env python3
"""Desk environment dashboard: stdlib-only HTTP + SQLite backend.

Endpoints
  POST /api/ingest            {"temp":25.3,"humi":57.5,"pres":961.1}
  GET  /api/latest            latest sample, age seconds, online flag
  GET  /api/history?minutes=  history array
  GET  /                      single-file dashboard
"""

import json
import math
import os
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HOST = os.environ.get("ENV_DASHBOARD_HOST", "127.0.0.1")
PORT = int(os.environ.get("ENV_DASHBOARD_PORT", "8765"))
DB_PATH = os.environ.get("ENV_DASHBOARD_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "env_data.sqlite3"))
WEB_INDEX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "index.html")
ONLINE_TIMEOUT_S = float(os.environ.get("ENV_DASHBOARD_ONLINE_TIMEOUT_S", "75.0"))
RETENTION_S = 24 * 3600
CONFIG_PATH = os.environ.get("ENV_DASHBOARD_CONFIG", os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"))
SEA_LEVEL_REFRESH_S = 30 * 60
DEFAULT_SEA_LEVEL_HPA = 1013.25

_default_config = {
    "city": None,
    "lat": None,
    "lon": None,
    "mode": "auto",              # auto | manual
    "sea_level_hpa": None,       # manual override or last auto value
    "sea_level_source": "default",
    "sea_level_updated": None,
    "temp_offset": 0.0,
    "humi_offset": 0.0,
}

_lock = threading.Lock()
_cfg_lock = threading.Lock()
_cfg = dict(_default_config)
_state = {
    "sea_level_hpa": DEFAULT_SEA_LEVEL_HPA,
    "source": "default",
    "updated": None,
}


def load_config():
    global _cfg
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        merged = dict(_default_config)
        merged.update({k: v for k, v in data.items() if k in merged})
        _cfg = merged
    except Exception:
        _cfg = dict(_default_config)
    if _cfg.get("sea_level_hpa"):
        _state["sea_level_hpa"] = float(_cfg["sea_level_hpa"])
        _state["source"] = _cfg.get("sea_level_source") or "manual"
        _state["updated"] = _cfg.get("sea_level_updated")


def save_config():
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(_cfg, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)


def public_config():
    with _cfg_lock:
        return dict(_cfg)
_conn = sqlite3.connect(DB_PATH, check_same_thread=False)
_conn.execute("PRAGMA journal_mode=WAL")
_conn.execute(
    """
    CREATE TABLE IF NOT EXISTS readings (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        ts          REAL NOT NULL,
        temp        REAL NOT NULL,
        humi        REAL NOT NULL,
        pres        REAL NOT NULL,
        presence    INTEGER,
        distance_cm REAL,
        remote      TEXT
    )
    """
)
_cols = {row[1] for row in _conn.execute("PRAGMA table_info(readings)").fetchall()}
if "presence" not in _cols:
    _conn.execute("ALTER TABLE readings ADD COLUMN presence INTEGER")
if "distance_cm" not in _cols:
    _conn.execute("ALTER TABLE readings ADD COLUMN distance_cm REAL")
_conn.execute("CREATE INDEX IF NOT EXISTS idx_readings_ts ON readings(ts)")
_conn.commit()


def _purge(now=None):
    now = time.time() if now is None else now
    _conn.execute("DELETE FROM readings WHERE ts < ?", (now - RETENTION_S,))
    _conn.commit()


def insert_reading(temp, humi, pres, remote=None, presence=None, distance_cm=None):
    now = time.time()
    pres_flag = None if presence is None else (1 if bool(presence) else 0)
    dist_val = None if distance_cm is None else float(distance_cm)
    with _lock:
        _conn.execute(
            "INSERT INTO readings (ts, temp, humi, pres, presence, distance_cm, remote) VALUES (?,?,?,?,?,?,?)",
            (now, temp, humi, pres, pres_flag, dist_val, remote),
        )
        _conn.commit()
        _purge(now)
    return now


def latest_reading():
    with _lock:
        row = _conn.execute(
            "SELECT ts, temp, humi, pres, presence, distance_cm FROM readings ORDER BY ts DESC LIMIT 1"
        ).fetchone()
    if not row:
        return None
    age = max(0.0, time.time() - row[0])
    temp_raw = round(row[1], 2)
    humi_raw = round(row[2], 2)
    pres = round(row[3], 2)
    with _cfg_lock:
        t_off = float(_cfg.get("temp_offset") or 0.0)
        h_off = float(_cfg.get("humi_offset") or 0.0)
    temp = round(temp_raw + t_off, 2)
    humi = round(humi_raw + h_off, 2)
    alt = altitude_from(pres)
    with _cfg_lock:
        mode = _cfg.get("mode", "auto")
    return {
        "temp": temp,
        "humi": humi,
        "temp_raw": temp_raw,
        "humi_raw": humi_raw,
        "temp_offset": t_off,
        "humi_offset": h_off,
        "pres": pres,
        "presence": None if row[4] is None else bool(row[4]),
        "distance_cm": None if row[5] is None else round(float(row[5]), 1),
        "altitude_m": None if alt is None else round(alt, 1),
        "sea_level_hpa": round(_state["sea_level_hpa"], 1),
        "sea_level_source": _state["source"],
        "sea_level_updated": _state["updated"],
        "mode": mode,
        "city": _cfg.get("city"),
        "lat": _cfg.get("lat"),
        "lon": _cfg.get("lon"),
        "timestamp": row[0],
        "age": round(age, 1),
        "online": age <= ONLINE_TIMEOUT_S,
    }


def history(minutes, limit=6000):
    minutes = max(1, min(minutes, 24 * 60))
    since = time.time() - minutes * 60
    with _lock:
        rows = _conn.execute(
            "SELECT ts, temp, humi, pres, presence, distance_cm FROM readings WHERE ts >= ? "
            "ORDER BY ts ASC LIMIT ?",
            (since, limit),
        ).fetchall()
    with _cfg_lock:
        t_off = float(_cfg.get("temp_offset") or 0.0)
        h_off = float(_cfg.get("humi_offset") or 0.0)
    return [
        {
            "t": r[0],
            "temp": round(r[1] + t_off, 2),
            "humi": round(r[2] + h_off, 2),
            "pres": round(r[3], 2),
            "presence": None if r[4] is None else bool(r[4]),
            "distance_cm": None if r[5] is None else round(float(r[5]), 1),
        }
        for r in rows
    ]


def _http_get_json(url, timeout=6.0):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "env-dashboard/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def geolocate_once():
    """Optional IP geolocation; disabled unless explicitly enabled.

    The public project never performs IP geolocation by default. Set
    ENV_DASHBOARD_GEOLOCATE=1 to opt in and provide a location through config.
    """
    if os.environ.get("ENV_DASHBOARD_GEOLOCATE", "0") != "1":
        return False
    try:
        data = _http_get_json("http://ip-api.com/json/?fields=lat,lon,city,timezone")
        if data.get("lat") is not None and data.get("lon") is not None:
            with _cfg_lock:
                _cfg["lat"] = float(data["lat"])
                _cfg["lon"] = float(data["lon"])
                save_config()
            print(f"[geo] IP location -> {data.get('city','?')} "
                  f"({_cfg['lat']:.3f}, {_cfg['lon']:.3f})", flush=True)
            return True
    except Exception as exc:
        print(f"[geo] failed: {exc}", flush=True)
    return False


def fetch_sea_level_once():
    """Fetch pressure_msl from Open-Meteo. Never blocks the HTTP server:
    runs on its own thread and only updates state on success."""
    global _cfg
    if _cfg.get("lat") is None or _cfg.get("lon") is None:
        if not geolocate_once():
            return False
    url = ("https://api.open-meteo.com/v1/forecast?latitude=%.4f&longitude=%.4f"
           "&current=pressure_msl&timezone=auto") % (_cfg["lat"], _cfg["lon"])
    try:
        data = _http_get_json(url)
        hpa = float(data["current"]["pressure_msl"])
    except Exception as exc:
        print(f"[sea-level] fetch failed: {exc}", flush=True)
        return False
    with _cfg_lock:
        if _cfg.get("mode") == "manual":
            return False          # user calibrated in the meantime
        _cfg["sea_level_hpa"] = hpa
        _cfg["sea_level_source"] = "auto"
        _cfg["sea_level_updated"] = time.time()
        save_config()
    _state["sea_level_hpa"] = hpa
    _state["source"] = "auto"
    _state["updated"] = time.time()
    print(f"[sea-level] Open-Meteo pressure_msl={hpa:.1f} hPa", flush=True)
    return True


def log_current_status(tag):
    latest = latest_reading()
    pres = latest["pres"] if latest else None
    alt = altitude_from(pres) if pres else None
    print(f"[status:{tag}] sea_level={_state['sea_level_hpa']:.1f} hPa "
          f"({_state['source']})  pres={pres if pres is not None else '--'} hPa  "
          f"altitude={('%.0f m' % alt) if alt is not None else '--'}", flush=True)


def sea_level_worker():
    # first attempt right away, then every 30 minutes
    while True:
        try:
            if _cfg.get("mode") != "manual":
                fetch_sea_level_once()
            log_current_status("refresh")
        except Exception as exc:
            print(f"[sea-level] worker error: {exc}", flush=True)
        time.sleep(SEA_LEVEL_REFRESH_S)


def altitude_from(pres):
    p0 = _state["sea_level_hpa"] or DEFAULT_SEA_LEVEL_HPA
    if not pres or pres <= 0 or p0 <= 0:
        return None
    return 44330.0 * (1.0 - (pres / p0) ** 0.1903)


class Handler(BaseHTTPRequestHandler):
    server_version = "EnvDashboard/1.0"

    def log_message(self, fmt, *args):  # quiet, timestamped
        ts = time.strftime("%H:%M:%S")
        print(f"[{ts}] {self.client_address[0]} {fmt % args}", flush=True)

    def _json(self, payload, code=200):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _html(self):
        try:
            with open(WEB_INDEX, "rb") as fh:
                body = fh.read()
        except OSError:
            self._json({"error": "web/index.html missing"}, 500)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            self._html()
            return
        if parsed.path == "/api/latest":
            latest = latest_reading()
            if latest is None:
                self._json({"online": False, "temp": None, "humi": None,
                            "pres": None, "age": None, "timestamp": None})
            else:
                self._json(latest)
            return
        if parsed.path == "/api/history":
            qs = parse_qs(parsed.query)
            try:
                minutes = int(qs.get("minutes", ["60"])[0])
            except ValueError:
                minutes = 60
            self._json({"minutes": minutes, "data": history(minutes)})
            return
        if parsed.path == "/api/config":
            self._json(public_config())
            return
        if parsed.path == "/api/health":
            self._json({"ok": True})
            return
        self._json({"error": "not found"}, 404)

    def _location(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length < 0 or length > 4096:
                self._json({"ok": False, "error": "bad content length"}, 400)
                return
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        except Exception:
            self._json({"ok": False, "error": "invalid json"}, 400)
            return
        city = (body.get("city") or "").strip()
        lat = body.get("lat")
        lon = body.get("lon")
        if city:
            try:
                import urllib.parse
                url = ("https://geocoding-api.open-meteo.com/v1/search?name="
                       + urllib.parse.quote(city) + "&count=1&language=zh&format=json")
                data = _http_get_json(url)
                hit = (data.get("results") or [None])[0]
                if not hit:
                    self._json({"ok": False, "error": "city not found"}, 404)
                    return
                lat, lon = hit["latitude"], hit["longitude"]
                city = hit.get("name") or city
            except Exception as exc:
                self._json({"ok": False, "error": f"geocode failed: {exc}"}, 502)
                return
        try:
            lat = float(lat); lon = float(lon)
            if not (math.isfinite(lat) and math.isfinite(lon) and -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
                raise ValueError("lat/lon out of range")
        except (TypeError, ValueError):
            self._json({"ok": False, "error": "provide city or lat/lon"}, 400)
            return
        with _cfg_lock:
            _cfg.update({"city": city or _cfg.get("city"),
                         "lat": lat, "lon": lon})
            save_config()
        fetched = fetch_sea_level_once() if _cfg.get("mode") != "manual" else False
        self._json({"ok": True, "city": _cfg.get("city"), "lat": lat, "lon": lon,
                    "sea_level_hpa": round(_state["sea_level_hpa"], 1),
                    "source": _state["source"], "fetched": fetched})

    def _calibrate(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._json({"ok": False, "error": "bad content length"}, 400)
            return
        if length < 0 or length > 4096:
            self._json({"ok": False, "error": "bad content length"}, 400)
            return
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        except Exception:
            self._json({"ok": False, "error": "invalid json"}, 400)
            return

        mode = body.get("mode")
        try:
            if ("temp_offset" in body) or ("humi_offset" in body):
                t_off = float(body["temp_offset"]) if "temp_offset" in body else None
                h_off = float(body["humi_offset"]) if "humi_offset" in body else None
                if (t_off is not None and not math.isfinite(t_off)) or (h_off is not None and not math.isfinite(h_off)):
                    raise ValueError("offset must be finite")
                with _cfg_lock:
                    if t_off is not None:
                        _cfg["temp_offset"] = max(-20.0, min(20.0, t_off))
                    if h_off is not None:
                        _cfg["humi_offset"] = max(-50.0, min(50.0, h_off))
                    save_config()
                self._json({"ok": True, "temp_offset": _cfg["temp_offset"],
                            "humi_offset": _cfg["humi_offset"]})
                return
            if mode == "auto":
                with _cfg_lock:
                    _cfg["mode"] = "auto"
                    save_config()
                ok = fetch_sea_level_once()
                self._json({"ok": True, "mode": "auto",
                            "fetched": ok, "sea_level_hpa": round(_state["sea_level_hpa"], 1),
                            "source": _state["source"]})
                return

            if body.get("sea_level_hpa") is not None:
                p0 = float(body["sea_level_hpa"])
                if not (850.0 <= p0 <= 1100.0):
                    raise ValueError("sea_level_hpa out of range")
                with _cfg_lock:
                    _cfg.update({"mode": "manual", "sea_level_hpa": p0,
                                 "sea_level_source": "manual",
                                 "sea_level_updated": time.time()})
                    save_config()
                _state.update({"sea_level_hpa": p0, "source": "manual",
                               "updated": time.time()})
                self._json({"ok": True, "mode": "manual",
                            "sea_level_hpa": round(p0, 1), "source": "manual"})
                return

            if body.get("known_altitude_m") is not None:
                h = float(body["known_altitude_m"])
                if not (-500.0 <= h <= 9000.0):
                    raise ValueError("known_altitude_m out of range")
                latest = latest_reading()
                pres = latest["pres"] if latest else None
                if not pres:
                    self._json({"ok": False, "error": "no measurement yet"}, 409)
                    return
                p0 = pres / ((1.0 - h / 44330.0) ** 5.255)
                with _cfg_lock:
                    _cfg.update({"mode": "manual", "sea_level_hpa": p0,
                                 "sea_level_source": "manual",
                                 "sea_level_updated": time.time()})
                    save_config()
                _state.update({"sea_level_hpa": p0, "source": "manual",
                               "updated": time.time()})
                self._json({"ok": True, "mode": "manual",
                            "sea_level_hpa": round(p0, 1),
                            "known_altitude_m": h, "pres": pres,
                            "source": "manual"})
                return

            self._json({"ok": False,
                        "error": "provide mode=auto, sea_level_hpa or known_altitude_m"}, 400)
        except (TypeError, ValueError) as exc:
            self._json({"ok": False, "error": str(exc)}, 400)

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/location":
            self._location()
            return
        if parsed.path == "/api/calibrate":
            self._calibrate()
            return
        if parsed.path != "/api/ingest":
            self._json({"error": "not found"}, 404)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > 4096:
            self._json({"error": "bad content length"}, 400)
            return
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
            temp = float(data["temp"])
            humi = float(data["humi"])
            pres = float(data["pres"])
            presence = None if data.get("presence") is None else bool(data["presence"])
            distance_cm = None if data.get("distance_cm") is None else float(data["distance_cm"])
            if not (math.isfinite(temp) and math.isfinite(humi) and math.isfinite(pres)):
                raise ValueError("non-finite reading")
            if distance_cm is not None and not math.isfinite(distance_cm):
                raise ValueError("non-finite distance_cm")
        except (UnicodeDecodeError, ValueError, KeyError, TypeError):
            self._json({"error": "invalid json"}, 400)
            return
        remote = self.client_address[0]
        ts = insert_reading(temp, humi, pres, remote, presence=presence, distance_cm=distance_cm)
        print(f"[{time.strftime('%H:%M:%S')}] ingest {remote} "
              f"temp={temp:.1f} humi={humi:.1f} pres={pres:.1f}", flush=True)
        self._json({"ok": True, "ts": ts})


def lan_ip():
    try:
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))
        ip = s.getsockname()[0]
        s.close()
        if not ip.startswith("127."):
            return ip
    except OSError:
        pass
    import subprocess
    for iface in ("en0", "en1"):
        try:
            ip = subprocess.check_output(["ipconfig", "getifaddr", iface],
                                         text=True).strip()
            if ip:
                return ip
        except subprocess.CalledProcessError:
            continue
    return "127.0.0.1"


def _free_squatted_port():
    """Return False instead of killing an unrelated process on this port."""
    return False



def main():
    _purge()
    load_config()
    t = threading.Thread(target=sea_level_worker, name="sea-level", daemon=True)
    t.start()
    ThreadingHTTPServer.allow_reuse_address = True
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        if _free_squatted_port():
            server = ThreadingHTTPServer((HOST, PORT), Handler)
        else:
            raise
    server.daemon_threads = True
    print(f"Env dashboard listening on http://{lan_ip()}:{PORT}", flush=True)
    time.sleep(0.2)
    print(f"  local: http://127.0.0.1:{PORT}", flush=True)
    print(f"  db   : {DB_PATH}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("stopped", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
