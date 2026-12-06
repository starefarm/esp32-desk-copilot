#!/usr/bin/env python3
"""Write SSOT-derived pinout and BOM blocks into README.md and README.zh-CN.md."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from common import ROOT, bom_rows, load_spec, validate_structure, write_bom

README_EN = ROOT / "README.md"
README_ZH = ROOT / "README.zh-CN.md"
PIN_START = "<!-- AUTO-GEN:PINOUT:START -->"
PIN_END = "<!-- AUTO-GEN:PINOUT:END -->"
BOM_START = "<!-- AUTO-GEN:BOM:START -->"
BOM_END = "<!-- AUTO-GEN:BOM:END -->"


def replace_block(text: str, start: str, end: str, content: str, label: str) -> str:
    if start not in text or end not in text:
        raise ValueError(f"{label} is missing marker {start} or {end}")
    a = text.index(start) + len(start)
    b = text.index(end)
    return text[:a] + "\n" + content.rstrip() + "\n" + text[b:]


def render_pinout(spec: dict, *, lang: str = "en") -> str:
    """Derive the complete public pinout table from firmware SSOT keys."""
    pins = spec["electrical"]["firmware_pins"]
    if lang == "zh":
        descriptions = {
            "i2c_sda": "I2C0 SDA；AHT20 0x38 / BMP280 0x77",
            "i2c_scl": "I2C0 SCL；AHT20 0x38 / BMP280 0x77",
            "uart_tx": "J2 RX；LD2410C；256000 8N1",
            "uart_rx": "J2 TX；LD2410C；256000 8N1",
            "radar_out": "J2 OUT；雷达存在检测",
            "led": "D1 状态灯；经 1kΩ 到 GND",
            "boot": "SW2 BOOT；低有效",
            "u0rx": "U0RX 测试焊盘",
            "u0tx": "U0TX 测试焊盘",
            "usb_dm": "Type-C D-",
            "usb_dp": "Type-C D+",
        }
        nc_desc = "启动 Strapping 引脚（10kΩ 上拉至 3V3，禁接外设）"
        header = ["| GPIO | SSOT 键 | 用途 |", "|---:|---|---|"]
    else:
        descriptions = {
            "i2c_sda": "I2C0 SDA (AHT20 0x38 / BMP280 0x77)",
            "i2c_scl": "I2C0 SCL (AHT20 0x38 / BMP280 0x77)",
            "uart_tx": "J2 RX (HLK-LD2410C, 256000 8N1)",
            "uart_rx": "J2 TX (HLK-LD2410C, 256000 8N1)",
            "radar_out": "J2 OUT presence output",
            "led": "D1 status LED via 1 kΩ to GND",
            "boot": "SW2 BOOT button (active low)",
            "u0rx": "U0RX debug test pad",
            "u0tx": "U0TX debug test pad",
            "usb_dm": "USB Type-C D-",
            "usb_dp": "USB Type-C D+",
        }
        nc_desc = "Strapping pin (10 kΩ pull-up to 3V3, no peripherals)"
        header = ["| GPIO | SSOT Key | Function |", "|---:|---|---|"]

    rows = []
    for key, value in pins.items():
        if key == "nc":
            for gpio in value:
                rows.append((int(gpio), f"STRAP_GPIO{gpio}", nc_desc))
        else:
            rows.append((int(value), key.upper(), descriptions.get(key, key)))
    rows.sort(key=lambda row: row[0])
    return "\n".join(header + [f"| GPIO{gpio} | `{signal}` | {desc} |" for gpio, signal, desc in rows])


def render_bom(spec: dict) -> str:
    out = ["| Ref | Qty | Value | Footprint | Side |", "|---|---:|---|---|---|"]
    for row in bom_rows(spec):
        out.append(f"| {row['Ref']} | {row['Qty']} | {row['Value']} | `{row['Footprint']}` | {row['Side']} |")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="fail if READMEs differ from generated content")
    args = ap.parse_args()
    spec = load_spec()
    validate_structure(spec)

    targets: list[tuple[Path, str]] = [(README_EN, "en")]
    if README_ZH.exists():
        targets.append((README_ZH, "zh"))

    bom_md = render_bom(spec)
    drifted: list[str] = []
    updates: list[tuple[Path, str]] = []
    for path, lang in targets:
        original = path.read_text(encoding="utf-8") if path.exists() else ""
        expected = replace_block(original, PIN_START, PIN_END, render_pinout(spec, lang=lang), path.name)
        expected = replace_block(expected, BOM_START, BOM_END, bom_md, path.name)
        if expected != original:
            drifted.append(path.name)
            updates.append((path, expected))

    if args.check:
        if drifted:
            print(
                f"README drift detected in {', '.join(drifted)}; run `make build` or `python generators/docs_gen.py`",
                file=sys.stderr,
            )
            raise SystemExit(1)
        print("README drift: clean")
        return

    write_bom(spec)
    for path, expected in updates:
        path.write_text(expected, encoding="utf-8")
        print(f"updated {path.relative_to(ROOT)}")
    if not updates:
        print("README files already up to date")


if __name__ == "__main__":
    main()
