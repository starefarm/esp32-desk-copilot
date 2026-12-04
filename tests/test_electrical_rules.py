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
    assert conns[("J1", "VBUS")] == "5V_VBUS"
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
    assert conns[("U1", "3V3")] == "3V3"
    assert conns[("U2", "5")] == "3V3"
    assert conns[("U3", "VDD")] == "3V3"
    assert conns[("U4", "VDD")] == "3V3"
    assert conns[("U4", "VDDIO")] == "3V3"


def test_gpio2_and_gpio8_are_unused_or_nc(spec, conns):
    cmap = component_by_ref(spec)
    p = cmap["U1"]["pads"]
    assert {str(x["number"]) for x in p} >= {"IO2", "IO8"}
    assert conns[("U1", "IO2")] == "NC_GPIO2"
    assert conns[("U1", "IO8")] == "NC_GPIO8"
    rule = set(spec["electrical"]["rules"]["forbidden_gpio"])
    assert {2, 8} <= rule
    # No external component uses these pads as a signal destination.
    for (ref, pin), net in conns.items():
        if net == "NC_GPIO2":
            assert ref == "U1"
        if net == "NC_GPIO8":
            assert ref == "U1"


def test_cc1_cc2_have_independent_51k_termination(spec, conns):
    cmap = component_by_ref(spec)
    assert conns[("J1", "CC1")] == "CC1"
    assert conns[("J1", "CC2")] == "CC2"
    assert cmap["R_CC1"]["value"] == "5.1k"
    assert cmap["R_CC2"]["value"] == "5.1k"
    assert conns[("R_CC1", "1")] == "CC1" and conns[("R_CC1", "2")] == "GND"
    assert conns[("R_CC2", "1")] == "CC2" and conns[("R_CC2", "2")] == "GND"
    assert conns[("R_CC1", "1")] != conns[("R_CC2", "1")]


def test_bmp280_csb_sdo_and_i2c_addresses(spec, conns):
    assert conns[("U4", "CSB")] == "3V3"
    assert conns[("U4", "SDO")] == "3V3"
    assert conns[("U4", "SDA")] == "I2C_SDA"
    assert conns[("U4", "SCL")] == "I2C_SCL"
    devices = spec["electrical"]["interfaces"]["i2c0"]["devices"]
    addresses = [d["address"] for d in devices]
    assert addresses == ["0x38", "0x77"]
    assert len(addresses) == len(set(addresses))


def test_uart_led_and_testpoints(spec, conns):
    assert conns[("U1", "IO6")] == "UART_TX"
    assert conns[("U1", "IO7")] == "UART_RX"
    assert conns[("U1", "IO10")] == "RADAR_OUT"
    assert conns[("J2", "TX")] == "UART_TX"
    assert conns[("J2", "RX")] == "UART_RX"
    assert conns[("J2", "OUT")] == "RADAR_OUT"
    assert conns[("U1", "IO3")] == "LED_K"
    assert conns[("R_LED", "1")] == "LED_K"
    assert conns[("R_LED", "2")] == "LED_A"
    assert conns[("D1", "A")] == "LED_A"
    assert conns[("D1", "K")] == "GND"
    assert conns[("U1", "IO20")] == "TP_U0RX"
    assert conns[("U1", "IO21")] == "TP_U0TX"
    assert conns[("U1", "IO18")] == "USB_DM"
    assert conns[("U1", "IO19")] == "USB_DP"


def test_pcb_firmware_yaml_header_pins_are_zero_drift(spec):
    pcb = pcb_summary(PCB)
    u1 = next(fp for fp in pcb["footprints"] if fp["ref"] == "U1")
    pcb_pins = {}
    for pad in u1["pads"]:
        m = re.match(r"^IO(\d+)$", str(pad["number"]))
        if m:
            pcb_pins[int(m.group(1))] = pad["net"]

    header = HDR.read_text(encoding="utf-8")
    header_pins = {
        key.lower(): int(gpio)
        for key, gpio in re.findall(r"#define PIN_([A-Z0-9_]+)\s+(?:GPIO_NUM_)?(\d+)", header)
    }

    fw_yaml = yaml.safe_load(re.sub(r"!secret\s+[A-Za-z0-9_]+", "placeholder", FW.read_text(encoding="utf-8")))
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
        "gpio2_reserved": "NC_GPIO2",
        "gpio8_reserved": "NC_GPIO8",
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
        if seg["net"] in ("5V_VBUS", "3V3"):
            assert 0.5 <= seg["width"] <= 0.6
        elif seg["net"] == "GND":
            assert 0.45 <= seg["width"] <= 0.6
        else:
            assert 0.2 <= seg["width"] <= 0.25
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


def test_generated_esphome_yaml_has_single_sensor_block():
    import re
    import yaml
    text = FW.read_text(encoding="utf-8")
    text = re.sub(r"!secret\s+[A-Za-z0-9_]+", "placeholder", text)
    config = yaml.safe_load(text)
    assert len(config["sensor"]) == 4
    assert [s.get("platform") for s in config["sensor"]] == [
        "aht20", "bmp280_i2c", "template", "ld2410"
    ]
