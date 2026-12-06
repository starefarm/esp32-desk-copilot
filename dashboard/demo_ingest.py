#!/usr/bin/env python3
"""Zero-dependency telemetry simulator for the local Desk Environment Dashboard.

Allows testing the Web UI and macOS menu-bar companion without physical ESP32
hardware by posting realistic AHT20 + BMP280 + HLK-LD2410C samples to
POST /api/ingest.

Usage:
  python3 dashboard/demo_ingest.py                 # stream every 3s until Ctrl-C
  python3 dashboard/demo_ingest.py --once          # send one sample and exit
  python3 dashboard/demo_ingest.py --count 20 --interval 0.5
"""
from __future__ import annotations

import argparse
import json
import math
import time
import urllib.request
from typing import Any


def make_sample(step: int) -> dict[str, Any]:
    """Generate a deterministic, realistic desk environment + radar sample."""
    phase = step * 0.25
    temp = round(24.2 + 0.6 * math.sin(phase), 2)
    humi = round(49.5 + 2.5 * math.cos(phase * 0.7), 2)
    pres = round(1012.4 + 0.4 * math.sin(phase * 0.3), 2)
    # Alternate desk presence periods so both "occupied" and "clear" UI states appear
    presence = (step % 12) < 9
    sample: dict[str, Any] = {
        "temp": temp,
        "humi": humi,
        "pres": pres,
        "presence": presence,
    }
    if presence:
        sample["distance_cm"] = round(68.0 + 14.0 * math.sin(phase * 1.1), 1)
    return sample


def post_sample(url: str, sample: dict[str, Any], timeout: float = 5.0) -> dict[str, Any]:
    body = json.dumps(sample).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "esp32-desk-copilot-demo/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> None:
    ap = argparse.ArgumentParser(description="Simulate ESP32 Desk Copilot telemetry against dashboard/server.py.")
    ap.add_argument("--url", default="http://127.0.0.1:8765/api/ingest", help="Dashboard ingest endpoint URL")
    ap.add_argument("--interval", type=float, default=3.0, help="Seconds between samples")
    ap.add_argument("--count", type=int, default=0, help="Number of samples to send (0 = infinite)")
    ap.add_argument("--once", action="store_true", help="Send a single sample and exit")
    args = ap.parse_args()

    total = 1 if args.once else args.count
    step = 0
    try:
        while True:
            sample = make_sample(step)
            res = post_sample(args.url, sample)
            dist = f" {sample['distance_cm']:.1f}cm" if "distance_cm" in sample else ""
            state = "PRESENT" if sample["presence"] else "CLEAR"
            print(
                f"[demo #{step + 1}] temp={sample['temp']:.2f}C humi={sample['humi']:.2f}% "
                f"pres={sample['pres']:.2f}hPa radar={state}{dist} -> ok={res.get('ok')}",
                flush=True,
            )
            step += 1
            if total and step >= total:
                break
            time.sleep(max(0.05, args.interval))
    except KeyboardInterrupt:
        print("stopped", flush=True)


if __name__ == "__main__":
    main()
