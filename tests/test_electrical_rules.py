"""Electrical invariants and generated-firmware zero-drift checks."""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

import pytest
import yaml

from generators.common import component_by_ref, load_spec, pcb_summary

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / "build" / "kicad" / "esp32_desk_copilot.kicad_pcb"
FW = ROOT / "firmware" / "esphome" / "desk_copilot.yaml"
HDR = ROOT / "firmware" / "generated" / "pins_config.h"


class _ESPHomeLoader(yaml.SafeLoader):
    pass


_ESPHomeLoader.add_constructor("!secret", lambda loader, node: f"!secret:{loader.construct_scalar(node)}")
_ESPHomeLoader.add_constructor("!lambda", lambda loader, node: loader.construct_scalar(node))


def _load_esphome_yaml(text: str) -> dict:
    return yaml.load(text, Loader=_ESPHomeLoader)


@pytest.fixture(scope="module")
def spec():
    return load_spec()


@pytest.fixture(scope="module")
def conns(spec):
    return {(c["component"], str(c["pin"])): c["net"] for c in spec["electrical"]["connections"]}


def test_power_domains_are_isolated(spec, conns):
    cmap = component_by_ref(spec)
    u2_nets = {conns.get(("U2", str(p["number"]))) for p in cmap["U2"]["pads"]}
    assert "5V_VBUS" in u2_nets
    assert "3V3" in u2_nets
    # No pad is assigned both domains.
    assert not any(
        conns.get(("U2", str(p["number"]))) == "5V_VBUS" and conns.get(("U2", str(p["number"]))) == "3V3"
        for p in cmap["U2"]["pads"]
    )
    assert conns[("J1", "A4")] == "5V_VBUS"
    assert conns[("J1", "B9")] == "5V_VBUS"
    assert conns[("J1", "A9")] == "5V_VBUS"
    assert conns[("J1", "B4")] == "5V_VBUS"
    assert conns[("U2", "5")] == "3V3"
    pcb = pcb_summary(PCB)
    names_by_number = pcb["nets"]
    assert set(names_by_number.values()) >= {"5V_VBUS", "3V3", "GND"}
    for fp in pcb["footprints"]:
        for pad in fp["pads"]:
            if pad["net"] is None:
                continue
            assert not (pad["net"] == "5V_VBUS" and pad["net"] == "3V3")


def test_ld2410_is_5v_and_sensors_mcu_are_3v3(spec, conns):
    assert conns[("J2", "5V")] == "5V_VBUS"
    assert conns[("U1", "3")] == "3V3"
    assert conns[("U2", "5")] == "3V3"
    assert conns[("U3", "2")] == "3V3"
    assert conns[("U4", "8")] == "3V3"
    assert conns[("U4", "6")] == "3V3"


def test_gpio2_and_gpio8_have_strapping_pullups_and_no_peripherals(spec, conns):
    cmap = component_by_ref(spec)
    p = cmap["U1"]["pads"]
    assert {str(x["number"]) for x in p} >= {"5", "22"}
    assert conns[("U1", "5")] == "STRAP_GPIO2"
    assert conns[("U1", "22")] == "STRAP_GPIO8"
    assert cmap["R_GPIO2"]["value"] == "10k"
    assert cmap["R_GPIO8"]["value"] == "10k"
    assert conns[("R_GPIO2", "1")] == "STRAP_GPIO2" and conns[("R_GPIO2", "2")] == "3V3"
    assert conns[("R_GPIO8", "1")] == "STRAP_GPIO8" and conns[("R_GPIO8", "2")] == "3V3"
    rule = set(spec["electrical"]["rules"]["forbidden_gpio"])
    assert {2, 8} <= rule
    # Only U1 and its dedicated 10k strapping pull-up resistor may touch GPIO2/GPIO8.
    for (ref, pin), net in conns.items():
        if net == "STRAP_GPIO2":
            assert ref in {"U1", "R_GPIO2"}
        if net == "STRAP_GPIO8":
            assert ref in {"U1", "R_GPIO8"}


def test_cc1_cc2_have_independent_51k_termination(spec, conns):
    cmap = component_by_ref(spec)
    assert conns[("J1", "A5")] == "CC1"
    assert conns[("J1", "B5")] == "CC2"
    assert cmap["R_CC1"]["value"] == "5.1k"
    assert cmap["R_CC2"]["value"] == "5.1k"
    assert conns[("R_CC1", "1")] == "CC1" and conns[("R_CC1", "2")] == "GND"
    assert conns[("R_CC2", "1")] == "CC2" and conns[("R_CC2", "2")] == "GND"
    assert conns[("R_CC1", "1")] != conns[("R_CC2", "1")]


def test_bmp280_csb_sdo_and_i2c_addresses(spec, conns):
    assert conns[("U4", "2")] == "3V3"  # CSB
    assert conns[("U4", "5")] == "3V3"  # SDO
    assert conns[("U4", "3")] == "I2C_SDA"
    assert conns[("U4", "4")] == "I2C_SCL"
    assert conns[("U3", "4")] == "I2C_SDA"
    assert conns[("U3", "3")] == "I2C_SCL"
    devices = spec["electrical"]["interfaces"]["i2c0"]["devices"]
    addresses = [d["address"] for d in devices]
    assert addresses == ["0x38", "0x77"]
    assert len(addresses) == len(set(addresses))


def test_uart_led_and_testpoints(spec, conns):
    assert conns[("U1", "20")] == "UART_TX"
    assert conns[("U1", "21")] == "UART_RX"
    assert conns[("U1", "16")] == "RADAR_OUT"
    # UART TX/RX must be crossed at the HLK-LD2410C header:
    # Radar TX (J2.TX) -> ESP32 RX (UART_RX / GPIO7), Radar RX (J2.RX) -> ESP32 TX (UART_TX / GPIO6).
    assert conns[("J2", "TX")] == "UART_RX"
    assert conns[("J2", "RX")] == "UART_TX"
    assert conns[("J2", "OUT")] == "RADAR_OUT"
    assert conns[("U1", "6")] == "LED_K"
    assert conns[("R_LED", "1")] == "LED_K"
    assert conns[("R_LED", "2")] == "LED_A"
    assert conns[("D1", "2")] == "LED_A"  # LED_0603_1608Metric pin 2 = Anode
    assert conns[("D1", "1")] == "GND"    # LED_0603_1608Metric pin 1 = Cathode
    assert conns[("U1", "30")] == "TP_U0RX"
    assert conns[("U1", "31")] == "TP_U0TX"
    assert conns[("U1", "26")] == "USB_DM"
    assert conns[("U1", "27")] == "USB_DP"


def test_pcb_firmware_yaml_header_pins_are_zero_drift(spec):
    pcb = pcb_summary(PCB)
    u1 = next(fp for fp in pcb["footprints"] if fp["ref"] == "U1")
    # Official Espressif ESP32-C3-MINI-1 datasheet pin number -> GPIO number
    esp32_c3_mini_pin_to_gpio = {
        "5": 2,
        "6": 3,
        "16": 10,
        "18": 4,
        "19": 5,
        "20": 6,
        "21": 7,
        "22": 8,
        "23": 9,
        "26": 18,
        "27": 19,
        "30": 20,
        "31": 21,
    }
    pcb_pins = {}
    for pad in u1["pads"]:
        pnum = str(pad["number"])
        if pnum in esp32_c3_mini_pin_to_gpio:
            pcb_pins[esp32_c3_mini_pin_to_gpio[pnum]] = pad["net"]

    header = HDR.read_text(encoding="utf-8")
    header_pins = {
        key.lower(): int(gpio)
        for key, gpio in re.findall(r"#define PIN_([A-Z0-9_]+)\s+(?:GPIO_NUM_)?(\d+)", header)
    }

    fw_yaml = _load_esphome_yaml(FW.read_text(encoding="utf-8"))
    yaml_pins = {
        key.removeprefix("pin_").lower(): int(str(value).removeprefix("GPIO"))
        for key, value in fw_yaml["substitutions"].items()
        if re.fullmatch(r"GPIO\d+", str(value))
    }

    fp = spec["electrical"]["firmware_pins"]
    ssot_pins = {
        "i2c_sda": fp["i2c_sda"],
        "i2c_scl": fp["i2c_scl"],
        "radar_uart_tx": fp["uart_tx"],
        "radar_uart_rx": fp["uart_rx"],
        "radar_out": fp["radar_out"],
        "led": fp["led"],
        "boot": fp["boot"],
        "tp_u0rx": fp["u0rx"],
        "tp_u0tx": fp["u0tx"],
        "usb_dm": fp["usb_dm"],
        "usb_dp": fp["usb_dp"],
        "gpio2_reserved": fp["nc"][0],
        "gpio8_reserved": fp["nc"][1],
    }
    assert yaml_pins == ssot_pins, f"ESPHome pin map drift: {yaml_pins} != {ssot_pins}"
    assert header_pins == ssot_pins, f"Header pin map drift: {header_pins} != {ssot_pins}"
    assert set(pcb_pins) == set(ssot_pins.values()), f"PCB pin set drift: {pcb_pins} != {ssot_pins}"

    net_by_pin = {
        "i2c_sda": "I2C_SDA",
        "i2c_scl": "I2C_SCL",
        "radar_uart_tx": "UART_TX",
        "radar_uart_rx": "UART_RX",
        "radar_out": "RADAR_OUT",
        "led": "LED_K",
        "boot": "BOOT",
        "tp_u0rx": "TP_U0RX",
        "tp_u0tx": "TP_U0TX",
        "usb_dm": "USB_DM",
        "usb_dp": "USB_DP",
        "gpio2_reserved": "STRAP_GPIO2",
        "gpio8_reserved": "STRAP_GPIO8",
    }
    for key, gpio in ssot_pins.items():
        assert pcb_pins[gpio] == net_by_pin[key], f"PCB net drift on GPIO{gpio}"



def test_firmware_pins_are_not_hardcoded_in_generator():
    """Generated firmware must use SSOT keys, not literal GPIO assignments."""
    src = (ROOT / "generators" / "firmware_gen.py").read_text(encoding="utf-8")
    for line in src.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if "GPIO" in line and ("f\"GPIO" in line or "pin: GPIO" in line):
            assert "pins[" in line, f"hardcoded GPIO in generated firmware template: {line}"


def test_routing_plan_uses_both_layers_and_required_widths(spec):
    routing = spec["electrical"]["routing"]
    segments = routing["segments"]
    vias = routing["vias"]
    assert segments and vias
    assert {s["layer"] for s in segments} == {"F.Cu", "B.Cu"}
    nets = {n["name"] for n in spec["electrical"]["nets"]}
    for seg in segments:
        assert seg["net"] in nets
        if seg["net"] == "5V_VBUS":
            assert 0.45 <= seg["width"] <= 0.6
        elif seg["net"] == "3V3":
            # Main 3V3 trunks are 0.5 mm; short 0.35 mm fanout neckdowns match 0.35 mm BMP280 pads.
            assert 0.35 <= seg["width"] <= 0.6
        elif seg["net"] == "GND":
            # Main GND trunks are 0.45 mm; short fine-pitch neckdowns (0.27-0.35 mm) exit 0.65 mm pitch BMP280 pads.
            assert 0.25 <= seg["width"] <= 0.6
        else:
            assert 0.15 <= seg["width"] <= 0.25
    for via in vias:
        assert via["net"] in nets
        assert via["size"] == 0.6
        assert via["drill"] == 0.3


def test_four_sensor_nets_cross_thermal_bridge(spec):
    routing = spec["electrical"]["routing"]
    bridge = spec["keepouts"]["thermal"]["bridge"]
    x1, x2 = bridge["x1_mm"], bridge["x2_mm"]
    y1, y2 = spec["keepouts"]["thermal"]["slot"]["y1_mm"], spec["keepouts"]["thermal"]["slot"]["y2_mm"]
    for net in ("I2C_SDA", "I2C_SCL", "3V3", "GND"):
        crossers = []
        for s in routing["segments"]:
            if s["net"] != net:
                continue
            xmin, xmax = sorted((s["x1"], s["x2"]))
            ymin, ymax = sorted((s["y1"], s["y2"]))
            if ymin <= y2 and ymax >= y1 and xmin >= x1 - 0.8 and xmax <= x2 + 0.8:
                crossers.append(s)
        assert crossers, f"{net} does not cross the 4 mm thermal bridge"


def test_antenna_band_excludes_module_pads(spec):
    u1 = next(c for c in component_by_ref(spec).values() if c["ref"] == "U1")
    from generators.common import pad_center
    for pad in u1["pads"]:
        x, y = pad_center(u1, pad)
        assert y - pad["h_mm"] / 2 > 6.0, f"U1 pad {pad['number']} enters antenna keepout"


def test_generated_esphome_yaml_is_valid_and_compile_safe(tmp_path):
    import shutil
    import subprocess
    text = FW.read_text(encoding="utf-8")
    assert "id(radar).distance" not in text
    config = _load_esphome_yaml(text)
    assert len(config["sensor"]) == 3
    assert [s.get("platform") for s in config["sensor"]] == [
        "aht10", "bmp280_i2c", "ld2410"
    ]
    aht, bmp, ld = config["sensor"]
    assert aht.get("variant") == "AHT20"
    assert "update_interval" in aht and "update_interval" not in aht["temperature"]
    assert "update_interval" in bmp and "update_interval" not in bmp["temperature"]
    assert "throttle" not in config["ld2410"]
    assert ld["detection_distance"].get("filters") == [{"throttle": "1s"}]
    assert "debug" not in config["uart"][0]
    boot_bs = next(b for b in config["binary_sensor"] if b.get("name") == "BOOT Button")
    assert boot_bs["pin"]["mode"]["pullup"] is True
    assert boot_bs["pin"]["inverted"] is True
    assert "http_request" in config
    assert "interval" in config and config["interval"][0]["interval"] == "30s"
    assert "dashboard_ingest_url" in config["substitutions"]
    radar_bs = next(b for b in config["binary_sensor"] if b.get("platform") == "ld2410")
    assert radar_bs["has_target"]["id"] == "radar_presence"

    esphome_bin = shutil.which("esphome") or str(Path.home() / ".local" / "bin" / "esphome")
    if Path(esphome_bin).is_file():
        cfg_copy = tmp_path / "desk_copilot.yaml"
        sec_copy = tmp_path / "secrets.yaml"
        cfg_copy.write_text(text, encoding="utf-8")
        sec_copy.write_text((FW.parent / "secrets.yaml.example").read_text(encoding="utf-8"), encoding="utf-8")
        r = subprocess.run([esphome_bin, "config", str(cfg_copy)], capture_output=True, text=True)
        assert r.returncode == 0, f"esphome config failed:\n{r.stdout}\n{r.stderr}"


def test_revc_j2_back_view_pin_order_for_antenna_outward_plug_in(spec):
    """In back view (mirrored X), J2 reads TX/RX/OUT/GND/5V left-to-right so HLK-LD2410C plugs in antenna-outward."""
    j2 = component_by_ref(spec)["J2"]
    xs = {str(p["number"]): float(p["x_mm"]) for p in j2["pads"]}
    assert xs["TX"] > xs["RX"] > xs["OUT"] > xs["GND"] > xs["5V"]


def test_revc_decoupling_proximity_and_gnd_thermal_stitching_vias(spec):
    import math
    from generators.common import pad_center
    cmap = component_by_ref(spec)
    u1_3v3 = pad_center(cmap["U1"], next(p for p in cmap["U1"]["pads"] if str(p["number"]) == "3"))
    c_esp = cmap["C_ESP"]
    assert math.hypot(u1_3v3[0] - c_esp["x_mm"], u1_3v3[1] - c_esp["y_mm"]) < 4.0

    u2 = cmap["U2"]
    for ref in ("C_VBUS", "C_3V3"):
        c = cmap[ref]
        assert math.hypot(u2["x_mm"] - c["x_mm"], u2["y_mm"] - c["y_mm"]) < 7.0

    j2_5v = pad_center(cmap["J2"], next(p for p in cmap["J2"]["pads"] if str(p["number"]) == "5V"))
    c_radar = cmap["C_RADAR"]
    assert math.hypot(j2_5v[0] - c_radar["x_mm"], j2_5v[1] - c_radar["y_mm"]) < 5.0

    gnd_vias = [v for v in spec["electrical"]["routing"]["vias"] if v["net"] == "GND"]
    assert len(gnd_vias) >= 10, f"Expected >=10 GND stitching/thermal vias, got {len(gnd_vias)}"
    # At least 5 thermal vias inside U1 central ground pad area (x=11..17, y=8.5..14.5)
    u1_thermal_vias = [v for v in gnd_vias if 11.0 <= v["x"] <= 17.0 and 8.5 <= v["y"] <= 14.5]
    assert len(u1_thermal_vias) >= 5, f"Expected >=5 thermal vias under U1 central pad, got {len(u1_thermal_vias)}"


def test_revc_aht20_body_has_no_traces_underneath(spec):
    """ASAIR AHT20 datasheet forbids routing traces directly under the sensor body center."""
    u3 = component_by_ref(spec)["U3"]
    kx1, kx2 = u3["x_mm"] - 0.65, u3["x_mm"] + 0.65
    ky1, ky2 = u3["y_mm"] - 1.15, u3["y_mm"] + 1.15
    for seg in spec["electrical"]["routing"]["segments"]:
        if seg["layer"] != "F.Cu":
            continue
        sx1, sx2 = sorted((seg["x1"], seg["x2"]))
        sy1, sy2 = sorted((seg["y1"], seg["y2"]))
        overlaps = not (sx2 < kx1 or sx1 > kx2 or sy2 < ky1 or sy1 > ky2)
        assert not overlaps, f"F.Cu trace passes under AHT20 body: {seg}"
