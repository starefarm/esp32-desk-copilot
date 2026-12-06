#!/usr/bin/env python3
"""Generate a complete, ERC-clean KiCad 8/10 graphical schematic from spec/hardware.yaml.

Every component reference, value, footprint, pin number, and net comes from
spec/hardware.yaml. All symbols are self-contained inside (lib_symbols ...),
so the schematic opens, runs ERC, exports netlists, and renders cleanly on any
KiCad 8 or KiCad 10 installation without external library dependencies.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Any

from common import (
    BUILD,
    KICAD_BUILD,
    KICAD_SCH_VERSION,
    KICAD_STEM,
    ROOT,
    SNode,
    component_by_ref,
    components,
    connection_map,
    find_kicad_cli,
    kicad_connection_map,
    kicad_pad_number,
    load_spec,
    q,
    run_kicad_cli,
    sexpr,
    uid,
    validate_structure,
)

SCH = KICAD_STEM.with_suffix(".kicad_sch")
SCH_SVG = BUILD / "schematic.svg"
SCH_PDF = BUILD / "schematic.pdf"
SCH_PNG = BUILD / "schematic.png"
ERC_JSON = BUILD / "erc.json"
ERC_RPT = BUILD / "erc.rpt"
ROOT_UUID = "00000000-0000-0000-0000-000000000001"

GRID = 2.54  # 100 mil standard KiCad schematic grid


def g(units: float) -> float:
    """Convert grid units (2.54 mm) to exact mm rounded to 2 decimals."""
    return round(units * GRID, 2)


def _stroke(width: float = 0.254, style: str = "default", color: tuple[int, int, int, float] | None = None) -> SNode:
    node = SNode(["stroke", SNode(["width", width]), SNode(["type", style])])
    if color is not None:
        node.append(SNode(["color", *color]))
    return node


def _fill(kind: str = "background") -> SNode:
    return SNode(["fill", SNode(["type", kind])])


def _effects(size: float = 1.27, *, justify: str | None = None, hide: bool = False, bold: bool = False, color: tuple[int, int, int, float] | None = None) -> SNode:
    font = SNode(["font", SNode(["size", size, size])])
    if bold:
        font.append(SNode(["bold", "yes"]))
    if color is not None:
        font.append(SNode(["color", *color]))
    eff = SNode(["effects", font])
    if justify:
        eff.append(SNode(["justify", *justify.split()]))
    if hide:
        eff.append(SNode(["hide", "yes"]))
    return eff


def _prop(
    key: str,
    val: str,
    x: float,
    y: float,
    angle: float = 0,
    *,
    size: float = 1.27,
    justify: str | None = None,
    hide: bool = False,
) -> SNode:
    return SNode([
        "property",
        q(key),
        q(val),
        SNode(["at", round(x, 2), round(y, 2), angle]),
        _effects(size, justify=justify, hide=hide),
    ])


def _pin(
    etype: str,
    x: float,
    y: float,
    angle: float,
    length: float,
    name: str,
    number: str,
    *,
    hide: bool = False,
) -> SNode:
    # KiCad 8 (20231120) uses bare `hide` on hidden stacked pins and controls
    # pin name/number visibility at the symbol level, not inside pin effects.
    node = SNode([
        "pin",
        etype,
        "line",
        SNode(["at", round(x, 2), round(y, 2), angle]),
        SNode(["length", round(length, 2)]),
    ])
    if hide:
        node.append("hide")
    node.append(SNode(["name", q(name), _effects(1.1)]))
    node.append(SNode(["number", q(number), _effects(1.0)]))
    return node


# ---------------------------------------------------------------------------
# Self-contained lib_symbols builders


def _sym_power_rail(lib_id: str, net_name: str, *, is_gnd: bool = False) -> SNode:
    """Create a standard KiCad power symbol (rail up or GND down)."""
    short = lib_id.split(":", 1)[1]
    sym = SNode([
        "symbol", q(lib_id),
        SNode(["power"]),
        SNode(["pin_numbers", "hide"]),
        SNode(["pin_names", SNode(["offset", 0]), "hide"]),
        SNode(["exclude_from_sim", "no"]),
        SNode(["in_bom", "yes"]),
        SNode(["on_board", "yes"]),
        _prop("Reference", "#PWR", 0, -3.81 if is_gnd else 3.81, hide=True),
        _prop("Value", net_name, 0, -3.5 if is_gnd else 3.81, size=1.15),
        _prop("Footprint", "", 0, 0, hide=True),
        _prop("Datasheet", "", 0, 0, hide=True),
    ])
    g0 = SNode(["symbol", q(f"{short}_0_1")])
    if is_gnd:
        g0.append(SNode([
            "polyline",
            SNode(["pts", SNode(["xy", 0, 0]), SNode(["xy", 0, -1.27]), SNode(["xy", 1.27, -1.27]), SNode(["xy", 0, -2.54]), SNode(["xy", -1.27, -1.27]), SNode(["xy", 0, -1.27])]),
            _stroke(0), _fill("none"),
        ]))
    else:
        g0.append(SNode([
            "polyline",
            SNode(["pts", SNode(["xy", -0.76, 1.27]), SNode(["xy", 0, 2.54])]),
            _stroke(0), _fill("none"),
        ]))
        g0.append(SNode([
            "polyline",
            SNode(["pts", SNode(["xy", 0, 0]), SNode(["xy", 0, 2.54])]),
            _stroke(0), _fill("none"),
        ]))
        g0.append(SNode([
            "polyline",
            SNode(["pts", SNode(["xy", 0, 2.54]), SNode(["xy", 0.76, 1.27])]),
            _stroke(0), _fill("none"),
        ]))
    sym.append(g0)
    g1 = SNode(["symbol", q(f"{short}_1_1")])
    g1.append(_pin("power_in", 0, 0, 270 if is_gnd else 90, 0, net_name, "1"))
    sym.append(g1)
    return sym


def _sym_pwr_flag() -> SNode:
    sym = SNode([
        "symbol", q("power:PWR_FLAG"),
        SNode(["power"]),
        SNode(["pin_numbers", "hide"]),
        SNode(["pin_names", SNode(["offset", 0]), "hide"]),
        SNode(["exclude_from_sim", "no"]),
        SNode(["in_bom", "yes"]),
        SNode(["on_board", "yes"]),
        _prop("Reference", "#FLG", 0, 1.9, hide=True),
        _prop("Value", "PWR_FLAG", 0, 3.81, size=1.0),
        _prop("Footprint", "", 0, 0, hide=True),
        _prop("Datasheet", "", 0, 0, hide=True),
    ])
    g0 = SNode(["symbol", q("PWR_FLAG_0_0")])
    g0.append(SNode([
        "polyline",
        SNode(["pts", SNode(["xy", 0, 0]), SNode(["xy", 0, 1.27]), SNode(["xy", -1.02, 1.9]), SNode(["xy", 0, 2.54]), SNode(["xy", 1.02, 1.9]), SNode(["xy", 0, 1.27])]),
        _stroke(0), _fill("none"),
    ]))
    sym.append(g0)
    g1 = SNode(["symbol", q("PWR_FLAG_0_1")])
    g1.append(_pin("power_out", 0, 0, 90, 0, "pwr", "1"))
    sym.append(g1)
    return sym


def _sym_resistor(vertical: bool = True, *, pin2_top: bool = False) -> SNode:
    if vertical and pin2_top:
        name = "DC:R_V_PU"
    else:
        name = "DC:R_V" if vertical else "DC:R_H"
    short = name.split(":", 1)[1]
    sym = SNode([
        "symbol", q(name),
        SNode(["pin_numbers", "hide"]),
        SNode(["pin_names", SNode(["offset", 0]), "hide"]),
        SNode(["exclude_from_sim", "no"]),
        SNode(["in_bom", "yes"]),
        SNode(["on_board", "yes"]),
        _prop("Reference", "R", 2.03 if vertical else 0, 0.8 if vertical else 2.29, justify="left" if vertical else None),
        _prop("Value", "R", 2.03 if vertical else 0, -1.0 if vertical else -2.29, justify="left" if vertical else None),
        _prop("Footprint", "", 0, 0, hide=True),
        _prop("Datasheet", "", 0, 0, hide=True),
    ])
    g0 = SNode(["symbol", q(f"{short}_0_1")])
    if vertical:
        g0.append(SNode(["rectangle", SNode(["start", -1.02, -2.54]), SNode(["end", 1.02, 2.54]), _stroke(0.254), _fill("none")]))
    else:
        g0.append(SNode(["rectangle", SNode(["start", -2.54, -1.02]), SNode(["end", 2.54, 1.02]), _stroke(0.254), _fill("none")]))
    sym.append(g0)
    g1 = SNode(["symbol", q(f"{short}_1_1")])
    if vertical:
        top_num, bot_num = ("2", "1") if pin2_top else ("1", "2")
        g1.append(_pin("passive", 0, 3.81, 270, 1.27, "~", top_num))
        g1.append(_pin("passive", 0, -3.81, 90, 1.27, "~", bot_num))
    else:
        g1.append(_pin("passive", -3.81, 0, 0, 1.27, "~", "1"))
        g1.append(_pin("passive", 3.81, 0, 180, 1.27, "~", "2"))
    sym.append(g1)
    return sym


def _sym_capacitor() -> SNode:
    sym = SNode([
        "symbol", q("DC:C_V"),
        SNode(["pin_numbers", "hide"]),
        SNode(["pin_names", SNode(["offset", 0]), "hide"]),
        SNode(["exclude_from_sim", "no"]),
        SNode(["in_bom", "yes"]),
        SNode(["on_board", "yes"]),
        _prop("Reference", "C", 2.29, 0.8, justify="left"),
        _prop("Value", "C", 2.29, -1.0, justify="left"),
        _prop("Footprint", "", 0, 0, hide=True),
        _prop("Datasheet", "", 0, 0, hide=True),
    ])
    g0 = SNode(["symbol", q("C_V_0_1")])
    g0.append(SNode(["polyline", SNode(["pts", SNode(["xy", -1.78, 0.76]), SNode(["xy", 1.78, 0.76])]), _stroke(0.35), _fill("none")]))
    g0.append(SNode(["polyline", SNode(["pts", SNode(["xy", -1.78, -0.76]), SNode(["xy", 1.78, -0.76])]), _stroke(0.35), _fill("none")]))
    sym.append(g0)
    g1 = SNode(["symbol", q("C_V_1_1")])
    g1.append(_pin("passive", 0, 3.81, 270, 3.05, "~", "1"))
    g1.append(_pin("passive", 0, -3.81, 90, 3.05, "~", "2"))
    sym.append(g1)
    return sym


def _sym_led() -> SNode:
    """Horizontal LED symbol: A (pin 2) on left (-3.81, 0), K (pin 1) on right (+3.81, 0)."""
    sym = SNode([
        "symbol", q("DC:LED_H"),
        SNode(["pin_names", SNode(["offset", 0.5]), "hide"]),
        SNode(["exclude_from_sim", "no"]),
        SNode(["in_bom", "yes"]),
        SNode(["on_board", "yes"]),
        _prop("Reference", "D", 0, 2.54),
        _prop("Value", "LED", 0, -2.54),
        _prop("Footprint", "", 0, 0, hide=True),
        _prop("Datasheet", "", 0, 0, hide=True),
    ])
    g0 = SNode(["symbol", q("LED_H_0_1")])
    # Triangle pointing right (A -> K)
    g0.append(SNode(["polyline", SNode(["pts", SNode(["xy", -1.27, 1.27]), SNode(["xy", -1.27, -1.27]), SNode(["xy", 1.27, 0]), SNode(["xy", -1.27, 1.27])]), _stroke(0.254), _fill("none")]))
    # Cathode bar
    g0.append(SNode(["polyline", SNode(["pts", SNode(["xy", 1.27, 1.27]), SNode(["xy", 1.27, -1.27])]), _stroke(0.3), _fill("none")]))
    # Two emission arrows
    g0.append(SNode(["polyline", SNode(["pts", SNode(["xy", -0.25, 1.78]), SNode(["xy", 0.76, 2.79])]), _stroke(0.18), _fill("none")]))
    g0.append(SNode(["polyline", SNode(["pts", SNode(["xy", 0.64, 1.52]), SNode(["xy", 1.65, 2.54])]), _stroke(0.18), _fill("none")]))
    sym.append(g0)
    g1 = SNode(["symbol", q("LED_H_1_1")])
    g1.append(_pin("passive", -3.81, 0, 0, 2.54, "A", "2"))
    g1.append(_pin("passive", 3.81, 0, 180, 2.54, "K", "1"))
    sym.append(g1)
    return sym


def _sym_switch() -> SNode:
    """Vertical tactile pushbutton: pin 1 top (0, +3.81), pin 2 bottom (0, -3.81)."""
    sym = SNode([
        "symbol", q("DC:SW_V"),
        SNode(["pin_numbers", "hide"]),
        SNode(["pin_names", SNode(["offset", 0]), "hide"]),
        SNode(["exclude_from_sim", "no"]),
        SNode(["in_bom", "yes"]),
        SNode(["on_board", "yes"]),
        _prop("Reference", "SW", 2.54, 1.0, justify="left"),
        _prop("Value", "SW", 2.54, -1.0, justify="left"),
        _prop("Footprint", "", 0, 0, hide=True),
        _prop("Datasheet", "", 0, 0, hide=True),
    ])
    g0 = SNode(["symbol", q("SW_V_0_1")])
    g0.append(SNode(["circle", SNode(["center", 0, 1.52]), SNode(["radius", 0.45]), _stroke(0.254), _fill("none")]))
    g0.append(SNode(["circle", SNode(["center", 0, -1.52]), SNode(["radius", 0.45]), _stroke(0.254), _fill("none")]))
    g0.append(SNode(["polyline", SNode(["pts", SNode(["xy", 0.35, -1.27]), SNode(["xy", 1.65, 1.27])]), _stroke(0.254), _fill("none")]))
    sym.append(g0)
    g1 = SNode(["symbol", q("SW_V_1_1")])
    g1.append(_pin("passive", 0, 3.81, 270, 1.78, "1", "1"))
    g1.append(_pin("passive", 0, -3.81, 90, 1.78, "2", "2"))
    sym.append(g1)
    return sym


def _sym_testpoint() -> SNode:
    sym = SNode([
        "symbol", q("DC:TP"),
        SNode(["pin_numbers", "hide"]),
        SNode(["pin_names", SNode(["offset", 0]), "hide"]),
        SNode(["exclude_from_sim", "no"]),
        SNode(["in_bom", "yes"]),
        SNode(["on_board", "yes"]),
        _prop("Reference", "TP", 2.03, 0.8, justify="left"),
        _prop("Value", "TP", 2.03, -0.9, justify="left"),
        _prop("Footprint", "", 0, 0, hide=True),
        _prop("Datasheet", "", 0, 0, hide=True),
    ])
    g0 = SNode(["symbol", q("TP_0_1")])
    g0.append(SNode(["circle", SNode(["center", 0, 0]), SNode(["radius", 0.76]), _stroke(0.254), _fill("background")]))
    sym.append(g0)
    g1 = SNode(["symbol", q("TP_1_1")])
    g1.append(_pin("passive", -2.54, 0, 0, 1.78, "1", "1"))
    sym.append(g1)
    return sym


def _sym_mounting_hole() -> SNode:
    sym = SNode([
        "symbol", q("DC:MH"),
        SNode(["pin_numbers", "hide"]),
        SNode(["pin_names", SNode(["offset", 0]), "hide"]),
        SNode(["exclude_from_sim", "yes"]),
        SNode(["in_bom", "no"]),
        SNode(["on_board", "yes"]),
        _prop("Reference", "H", 0, 2.54),
        _prop("Value", "M2", 0, -2.54),
        _prop("Footprint", "", 0, 0, hide=True),
        _prop("Datasheet", "", 0, 0, hide=True),
    ])
    g0 = SNode(["symbol", q("MH_0_1")])
    g0.append(SNode(["circle", SNode(["center", 0, 0]), SNode(["radius", 1.52]), _stroke(0.254), _fill("none")]))
    g0.append(SNode(["circle", SNode(["center", 0, 0]), SNode(["radius", 0.89]), _stroke(0.2), _fill("none")]))
    sym.append(g0)
    g1 = SNode(["symbol", q("MH_1_1")])
    g1.append(_pin("passive", 0, -2.54, 90, 1.02, "1", "1"))
    sym.append(g1)
    return sym


def _sym_box(
    lib_id: str,
    prefix: str,
    half_w: float,
    half_h: float,
    left_pins: list[tuple[str, str, str, float]],   # (number, label, etype, y_sym)
    right_pins: list[tuple[str, str, str, float]],  # (number, label, etype, y_sym)
    *,
    bottom_pins: list[tuple[str, str, str, float]] | None = None,  # (number, label, etype, x_sym)
    pin_len: float = 3.81,
    hide_pin_numbers: bool = False,
) -> SNode:
    """Create a clean rectangular IC/connector symbol with left, right, and optional bottom pins."""
    short = lib_id.split(":", 1)[1]
    sym = SNode([
        "symbol", q(lib_id),
        *([SNode(["pin_numbers", "hide"])] if hide_pin_numbers else []),
        SNode(["pin_names", SNode(["offset", 1.016])]),
        SNode(["exclude_from_sim", "no"]),
        SNode(["in_bom", "yes"]),
        SNode(["on_board", "yes"]),
        _prop("Reference", prefix, -half_w, half_h + 1.5, justify="left"),
        _prop("Value", short, half_w, half_h + 1.5, justify="right"),
        _prop("Footprint", "", 0, -half_h - 2.0, hide=True),
        _prop("Datasheet", "", 0, -half_h - 3.5, hide=True),
    ])
    g0 = SNode(["symbol", q(f"{short}_0_1")])
    g0.append(SNode(["rectangle", SNode(["start", -half_w, half_h]), SNode(["end", half_w, -half_h]), _stroke(0.254), _fill("background")]))
    sym.append(g0)
    g1 = SNode(["symbol", q(f"{short}_1_1")])
    for pin_def in left_pins:
        num, label, etype, py = pin_def[:4]
        is_hidden = bool(pin_def[4]) if len(pin_def) > 4 else False
        g1.append(_pin(etype, -(half_w + pin_len), py, 0, pin_len, label, num, hide=is_hidden))
    for pin_def in right_pins:
        num, label, etype, py = pin_def[:4]
        is_hidden = bool(pin_def[4]) if len(pin_def) > 4 else False
        g1.append(_pin(etype, half_w + pin_len, py, 180, pin_len, label, num, hide=is_hidden))
    for pin_def in (bottom_pins or []):
        num, label, etype, px = pin_def[:4]
        is_hidden = bool(pin_def[4]) if len(pin_def) > 4 else False
        g1.append(_pin(etype, px, -(half_h + pin_len), 90, pin_len, label, num, hide=is_hidden))
    sym.append(g1)
    return sym


# ---------------------------------------------------------------------------
# Sheet primitives


class SheetBuilder:
    def __init__(self, spec: dict[str, Any]) -> None:
        self.spec = spec
        self.cmap = component_by_ref(spec)
        self.conns = kicad_connection_map(spec)
        self.items: list[SNode] = []
        self.pwr_idx = 0
        self.flg_idx = 0

    def wire(self, x1: float, y1: float, x2: float, y2: float) -> None:
        x1, y1, x2, y2 = round(x1, 2), round(y1, 2), round(x2, 2), round(y2, 2)
        if x1 == x2 and y1 == y2:
            return
        self.items.append(SNode([
            "wire",
            SNode(["pts", SNode(["xy", x1, y1]), SNode(["xy", x2, y2])]),
            _stroke(0),
            SNode(["uuid", uid()]),
        ]))

    def junction(self, x: float, y: float) -> None:
        self.items.append(SNode([
            "junction",
            SNode(["at", round(x, 2), round(y, 2)]),
            SNode(["diameter", 0]),
            SNode(["color", 0, 0, 0, 0]),
            SNode(["uuid", uid()]),
        ]))

    def label(self, text: str, x: float, y: float, angle: float = 0, justify: str = "left bottom") -> None:
        self.items.append(SNode([
            "label",
            q(text),
            SNode(["at", round(x, 2), round(y, 2), angle]),
            SNode(["fields_autoplaced", "yes"]),
            _effects(1.2, justify=justify),
            SNode(["uuid", uid()]),
        ]))

    def no_connect(self, x: float, y: float) -> None:
        self.items.append(SNode([
            "no_connect",
            SNode(["at", round(x, 2), round(y, 2)]),
            SNode(["uuid", uid()]),
        ]))

    def text(self, content: str, x: float, y: float, size: float = 1.4, *, bold: bool = False, color: tuple[int, int, int, float] | None = None) -> None:
        escaped = content.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        self.items.append(SNode([
            "text",
            f'"{escaped}"',
            SNode(["at", round(x, 2), round(y, 2), 0]),
            _effects(size, justify="left", bold=bold, color=color),
            SNode(["uuid", uid()]),
        ]))

    def frame(self, x1: float, y1: float, x2: float, y2: float, title: str) -> None:
        x1, y1, x2, y2 = round(x1, 2), round(y1, 2), round(x2, 2), round(y2, 2)
        self.items.append(SNode([
            "polyline",
            SNode(["pts", SNode(["xy", x1, y1]), SNode(["xy", x2, y1]), SNode(["xy", x2, y2]), SNode(["xy", x1, y2]), SNode(["xy", x1, y1])]),
            _stroke(0.25, "dash", (90, 110, 130, 1)),
            SNode(["uuid", uid()]),
        ]))
        self.text(title, x1 + 2.54, y1 + 4.0, size=1.8, bold=True, color=(30, 65, 115, 1))

    def place_power(self, net_name: str, x: float, y: float) -> None:
        self.pwr_idx += 1
        ref = f"#PWR{self.pwr_idx:02d}"
        lib_id = f"power:{net_name}"
        is_gnd = net_name == "GND"
        node = SNode([
            "symbol",
            SNode(["lib_id", q(lib_id)]),
            SNode(["at", round(x, 2), round(y, 2), 0]),
            SNode(["unit", 1]),
            SNode(["exclude_from_sim", "no"]),
            SNode(["in_bom", "yes"]),
            SNode(["on_board", "yes"]),
            SNode(["dnp", "no"]),
            SNode(["uuid", uid()]),
            _prop("Reference", ref, x, y + (3.81 if is_gnd else -3.81), hide=True),
            _prop("Value", net_name, x, y + (3.81 if is_gnd else -3.81), size=1.15),
            _prop("Footprint", "", x, y, hide=True),
            _prop("Datasheet", "", x, y, hide=True),
            SNode(["pin", q("1"), SNode(["uuid", uid()])]),
            SNode(["instances", SNode(["project", q(self.spec["project"]["name"]), SNode(["path", q(f"/{ROOT_UUID}"), SNode(["reference", q(ref)]), SNode(["unit", 1])])])]),
        ])
        self.items.append(node)

    def place_pwr_flag(self, x: float, y: float) -> None:
        self.flg_idx += 1
        ref = f"#FLG{self.flg_idx:02d}"
        node = SNode([
            "symbol",
            SNode(["lib_id", q("power:PWR_FLAG")]),
            SNode(["at", round(x, 2), round(y, 2), 0]),
            SNode(["unit", 1]),
            SNode(["exclude_from_sim", "no"]),
            SNode(["in_bom", "yes"]),
            SNode(["on_board", "yes"]),
            SNode(["dnp", "no"]),
            SNode(["uuid", uid()]),
            _prop("Reference", ref, x, y - 1.9, hide=True),
            _prop("Value", "PWR_FLAG", x, y - 3.81, size=0.95),
            _prop("Footprint", "", x, y, hide=True),
            _prop("Datasheet", "", x, y, hide=True),
            SNode(["pin", q("1"), SNode(["uuid", uid()])]),
            SNode(["instances", SNode(["project", q(self.spec["project"]["name"]), SNode(["path", q(f"/{ROOT_UUID}"), SNode(["reference", q(ref)]), SNode(["unit", 1])])])]),
        ])
        self.items.append(node)

    def place_component(
        self,
        ref: str,
        lib_id: str,
        x: float,
        y: float,
        *,
        ref_xy: tuple[float, float] | None = None,
        val_xy: tuple[float, float] | None = None,
        ref_justify: str | None = None,
        val_justify: str | None = None,
        in_bom: bool = True,
    ) -> dict[str, tuple[float, float]]:
        """Place a component from SSOT and return nothing here (pin map computed by caller)."""
        comp = self.cmap[ref]
        rx, ry = ref_xy if ref_xy else (x + 2.54, y - 1.27)
        vx, vy = val_xy if val_xy else (x + 2.54, y + 1.27)
        node = SNode([
            "symbol",
            SNode(["lib_id", q(lib_id)]),
            SNode(["at", round(x, 2), round(y, 2), 0]),
            SNode(["unit", 1]),
            SNode(["exclude_from_sim", "yes" if not in_bom else "no"]),
            SNode(["in_bom", "yes" if in_bom else "no"]),
            SNode(["on_board", "yes"]),
            SNode(["dnp", "no"]),
            SNode(["uuid", uid()]),
            _prop("Reference", ref, rx, ry, size=1.27, justify=ref_justify),
            _prop("Value", comp["value"], vx, vy, size=1.15, justify=val_justify),
            _prop("Footprint", comp["footprint"], x, y, hide=True),
            _prop("Datasheet", "", x, y, hide=True),
        ])
        seen_knums: set[str] = set()
        for pad in comp["pads"]:
            knum = kicad_pad_number(pad)
            if not knum or knum in seen_knums:
                continue
            seen_knums.add(knum)
            node.append(SNode(["pin", q(knum), SNode(["uuid", uid()])]))
        node.append(SNode([
            "instances",
            SNode([
                "project", q(self.spec["project"]["name"]),
                SNode(["path", q(f"/{ROOT_UUID}"), SNode(["reference", q(ref)]), SNode(["unit", 1])]),
            ]),
        ]))
        self.items.append(node)
        return {}

    def split_wires_at_junctions(self) -> list[SNode]:
        """Split orthogonal wires at every interior junction for KiCad 8 compatibility."""
        junctions: list[tuple[float, float]] = []
        for node in self.items:
            if isinstance(node, SNode) and node and node[0] == "junction":
                at = next((c for c in node[1:] if isinstance(c, SNode) and c and c[0] == "at"), None)
                if at and len(at) >= 3:
                    junctions.append((round(float(at[1]), 2), round(float(at[2]), 2)))

        out: list[SNode] = []
        for node in self.items:
            if not (isinstance(node, SNode) and node and node[0] == "wire"):
                out.append(node)
                continue
            pts = next((c for c in node[1:] if isinstance(c, SNode) and c and c[0] == "pts"), None)
            if not pts or len(pts) < 3:
                out.append(node)
                continue
            x1, y1 = round(float(pts[1][1]), 2), round(float(pts[1][2]), 2)
            x2, y2 = round(float(pts[2][1]), 2), round(float(pts[2][2]), 2)
            splits: list[tuple[float, float]] = []
            if y1 == y2:
                lo, hi = sorted((x1, x2))
                splits = sorted((jx, jy) for jx, jy in junctions if jy == y1 and lo < jx < hi)
                if x1 > x2:
                    splits.reverse()
            elif x1 == x2:
                lo, hi = sorted((y1, y2))
                splits = sorted((jx, jy) for jx, jy in junctions if jx == x1 and lo < jy < hi)
                if y1 > y2:
                    splits.reverse()
            if not splits:
                out.append(node)
                continue
            chain = [(x1, y1), *splits, (x2, y2)]
            for (ax, ay), (bx, by) in zip(chain, chain[1:]):
                out.append(SNode([
                    "wire",
                    SNode(["pts", SNode(["xy", ax, ay]), SNode(["xy", bx, by])]),
                    _stroke(0),
                    SNode(["uuid", uid()]),
                ]))
        return out

    def connect_pin(
        self,
        ref: str,
        pin_num: str,
        px: float,
        py: float,
        side: str,  # "left" | "right" | "top" | "bottom"
        stub: float = 5.08,
        *,
        skip_power_stub: bool = False,
    ) -> tuple[float, float]:
        """Connect a component pin strictly according to spec/hardware.yaml connections."""
        net = self.conns.get((ref, pin_num))
        if net is None or net.startswith("NC_"):
            self.no_connect(px, py)
            return px, py

        dx, dy = {"left": (-stub, 0.0), "right": (stub, 0.0), "top": (0.0, -stub), "bottom": (0.0, stub)}[side]
        ex, ey = round(px + dx, 2), round(py + dy, 2)
        if not skip_power_stub:
            self.wire(px, py, ex, ey)
        else:
            ex, ey = px, py

        if net in ("5V_VBUS", "3V3"):
            if side in ("left", "right"):
                self.wire(ex, ey, ex, ey - 2.54)
                self.place_power(net, ex, ey - 2.54)
            else:
                self.place_power(net, ex, ey)
        elif net == "GND":
            if side in ("left", "right"):
                self.wire(ex, ey, ex, ey + 2.54)
                self.place_power("GND", ex, ey + 2.54)
            else:
                self.place_power("GND", ex, ey)
        else:
            if side == "left":
                self.label(net, ex, ey, 0, "left bottom")
            elif side == "right":
                self.label(net, ex, ey, 0, "right bottom")
            elif side == "top":
                self.label(net, ex, ey, 0, "left bottom")
            else:
                self.label(net, ex, ey, 0, "left top")
        return ex, ey


def _u1_pin_layout(
    spec: dict[str, Any],
) -> tuple[
    list[tuple[str, str, str, float]],
    list[tuple[str, str, str, float]],
    list[tuple[str, str, str, float]],
]:
    """Derive U1 symbol left/right/bottom pins from official Rev B 53-pin ESP32-C3-MINI-1."""
    u1 = component_by_ref(spec)["U1"]
    conns = kicad_connection_map(spec)
    pad_knums = {kicad_pad_number(p) for p in u1["pads"] if kicad_pad_number(p)}

    pin_names = {
        "3": "3V3",
        "5": "IO2",
        "6": "IO3",
        "8": "EN",
        "16": "IO10",
        "18": "IO4",
        "19": "IO5",
        "20": "IO6",
        "21": "IO7",
        "22": "IO8",
        "23": "IO9",
        "26": "IO18",
        "27": "IO19",
        "30": "IO20",
        "31": "IO21",
    }
    gnd_pins = ["1", "2", "11", "14", *(str(p) for p in range(36, 54))]
    left_main = ["3", "8", "23", "26", "27"]
    right_order = ["18", "19", "20", "21", "16", "6", "30", "31", "5", "22"]
    nc_bottom = ["4", "7", "9", "10", "12", "13", "15", "17", "24", "25", "28", "29", "32", "33", "34", "35"]

    all_sym = set(left_main) | set(gnd_pins) | set(right_order) | set(nc_bottom)
    assert all_sym == pad_knums, (
        f"U1 schematic pin list mismatch with SSOT pads: {pad_knums ^ all_sym}"
    )

    def etype_for(pin: str) -> str:
        if pin == "3" or pin in gnd_pins:
            return "power_in"
        if pin in ("8", "5", "22") or pin in nc_bottom:
            return "passive"
        return "bidirectional"

    def label_for(pin: str) -> str:
        if pin in gnd_pins:
            return "GND"
        if pin in nc_bottom:
            return "NC"
        pname = pin_names[pin]
        net = conns.get(("U1", pin), "")
        if net.startswith("NC_"):
            return f"{pname} (NC)"
        if pname in ("3V3", "EN"):
            return pname
        return f"{pname}/{net}" if net else pname

    # Spread active pins cleanly on left & right; stack all 22 GND pads at y = -22.86
    # with pin 1 visible and the 21 extra stacked GND pins hidden per KiCad convention.
    left_pins: list[tuple] = [
        (p, label_for(p), etype_for(p), round(22.86 - i * 7.62, 2), False)
        for i, p in enumerate(left_main)
    ]
    for idx, gp in enumerate(gnd_pins):
        left_pins.append((gp, "GND", "power_in" if idx == 0 else "passive", -22.86, idx > 0))

    right_pins: list[tuple[str, str, str, float]] = [
        (p, label_for(p), etype_for(p), round(22.86 - i * 5.08, 2))
        for i, p in enumerate(right_order)
    ]
    # Place the 16 unused module LGA pads cleanly along the bottom on a 2.54 mm grid
    bottom_pins: list[tuple[str, str, str, float]] = [
        (p, "NC", "passive", round(-20.32 + i * 2.54, 2))
        for i, p in enumerate(nc_bottom)
    ]
    return left_pins, right_pins, bottom_pins


def build_schematic(spec: dict[str, Any], out_path: Path = SCH) -> Path:
    validate_structure(spec)
    cmap = component_by_ref(spec)
    conns = kicad_connection_map(spec)

    # ---- Define lib_symbols ----
    u1_left, u1_right, u1_bottom = _u1_pin_layout(spec)

    # J1: Official GCT USB4110 (all-SMD 16P Type-C; paired pins stacked per KiCad standard)
    j1_right = [
        ("A4", "VBUS", "passive", 15.24),
        ("B9", "VBUS", "passive", 15.24),
        ("A9", "VBUS", "passive", 15.24),
        ("B4", "VBUS", "passive", 15.24),
        ("A5", "CC1", "passive", 10.16),
        ("B5", "CC2", "passive", 5.08),
        ("A7", "D-", "passive", 0.0),
        ("B7", "D-", "passive", 0.0),
        ("A6", "D+", "passive", -5.08),
        ("B6", "D+", "passive", -5.08),
        ("A8", "SBU1", "passive", -10.16),
        ("B8", "SBU2", "passive", -12.7),
        ("A1", "GND", "passive", -15.24),
        ("B12", "GND", "passive", -15.24),
        ("A12", "GND", "passive", -15.24),
        ("B1", "GND", "passive", -15.24),
        ("SH", "SHIELD", "passive", -17.78),
    ]
    j1_knums = {kicad_pad_number(p) for p in cmap["J1"]["pads"] if kicad_pad_number(p)}
    assert {p[0] for p in j1_right} == j1_knums, f"J1 pin mismatch: {j1_knums ^ {p[0] for p in j1_right}}"

    u2_left = [
        ("1", "VIN", "power_in", 5.08),
        ("3", "EN", "passive", 0.0),
        ("2", "GND", "power_in", -5.08),
    ]
    u2_right = [
        ("5", "VOUT", "power_out", 5.08),
        ("4", "NC", "passive", -5.08),
    ]
    assert {p[0] for p in u2_left + u2_right} == {kicad_pad_number(p) for p in cmap["U2"]["pads"]}

    # U3: Official ASAIR AHT20 SMD-6 (1=NC, 2=VDD, 3=SCL, 4=SDA, 5=GND, 6=NC)
    u3_left = [
        ("2", "VDD", "power_in", 5.08),
        ("4", "SDA", "bidirectional", 0.0),
        ("3", "SCL", "bidirectional", -5.08),
    ]
    u3_right = [
        ("5", "GND", "power_in", 5.08),
        ("1", "NC", "passive", 0.0),
        ("6", "NC", "passive", -5.08),
    ]
    assert {p[0] for p in u3_left + u3_right} == {kicad_pad_number(p) for p in cmap["U3"]["pads"]}

    # U4: Official Bosch BMP280 LGA-8 (1=GND, 2=CSB, 3=SDA, 4=SCL, 5=SDO, 6=VDDIO, 7=GND, 8=VDD)
    u4_left = [
        ("8", "VDD", "power_in", 7.62),
        ("6", "VDDIO", "power_in", 2.54),
        ("3", "SDA", "bidirectional", -2.54),
        ("4", "SCL", "bidirectional", -7.62),
    ]
    u4_right = [
        ("2", "CSB", "input", 7.62),
        ("5", "SDO", "input", 2.54),
        ("1", "GND", "power_in", -2.54),
        ("7", "GND", "power_in", -7.62),
    ]
    assert {p[0] for p in u4_left + u4_right} == {kicad_pad_number(p) for p in cmap["U4"]["pads"]}

    j2_left = [
        ("TX", "1:TX", "passive", 10.16),
        ("RX", "2:RX", "passive", 5.08),
        ("OUT", "3:OUT", "passive", 0.0),
        ("GND", "4:GND", "passive", -5.08),
        ("5V", "5:5V", "passive", -10.16),
    ]
    assert {p[0] for p in j2_left} == {kicad_pad_number(p) for p in cmap["J2"]["pads"]}

    lib_symbols = SNode([
        "lib_symbols",
        _sym_power_rail("power:5V_VBUS", "5V_VBUS", is_gnd=False),
        _sym_power_rail("power:3V3", "3V3", is_gnd=False),
        _sym_power_rail("power:GND", "GND", is_gnd=True),
        _sym_pwr_flag(),
        _sym_resistor(vertical=True),
        _sym_resistor(vertical=True, pin2_top=True),
        _sym_resistor(vertical=False),
        _sym_capacitor(),
        _sym_led(),
        _sym_switch(),
        _sym_testpoint(),
        _sym_mounting_hole(),
        _sym_box("DC:USB_C_16P", "J", 6.35, 22.86, [], j1_right, hide_pin_numbers=True),
        _sym_box("DC:AP2112K_3V3", "U", 8.89, 8.89, u2_left, u2_right),
        _sym_box("DC:ESP32_C3_MINI_1", "U", 22.86, 27.94, u1_left, u1_right, bottom_pins=u1_bottom),
        _sym_box("DC:AHT20", "U", 7.62, 8.89, u3_left, u3_right),
        _sym_box("DC:BMP280", "U", 7.62, 11.43, u4_left, u4_right),
        _sym_box("DC:LD2410C_HDR", "J", 7.62, 12.7, j2_left, [], hide_pin_numbers=True),
    ])

    sb = SheetBuilder(spec)

    # =========================================================================
    # SECTION 1: USB-C & 3.3V LDO POWER (Top-Left)
    # =========================================================================
    sb.frame(17.78, 17.78, 149.86, 142.24, "1. USB-C INPUT & 3.3V LDO POWER")

    # J1 USB Type-C (GCT USB4110)
    j1_x, j1_y = 33.02, 71.12
    sb.place_component("J1", "DC:USB_C_16P", j1_x, j1_y, ref_xy=(j1_x - 6.35, j1_y - 24.5), val_xy=(22.86, 124.46), ref_justify="left", val_justify="left")
    j1_px = round(j1_x + 6.35 + 3.81, 2)  # 43.18

    # VBUS rail from J1.A4/B9/A9/B4 across to U2.VIN / U2.EN and C_VBUS
    vbus_y = round(j1_y - 15.24, 2)  # 55.88
    u2_x, u2_y = 114.3, 60.96
    u2_lpx = round(u2_x - 8.89 - 3.81, 2)  # 101.6
    u2_rpx = round(u2_x + 8.89 + 3.81, 2)  # 127.0
    sb.wire(j1_px, vbus_y, u2_lpx, vbus_y)
    # 5V_VBUS rail + PWR_FLAG
    sb.wire(53.34, vbus_y, 53.34, vbus_y - 5.08)
    sb.junction(53.34, vbus_y)
    sb.place_power("5V_VBUS", 53.34, vbus_y - 5.08)
    sb.wire(66.04, vbus_y, 66.04, vbus_y - 5.08)
    sb.junction(66.04, vbus_y)
    sb.place_pwr_flag(66.04, vbus_y - 5.08)

    # C_VBUS (22uF) hanging off VBUS
    cv_x, cv_y = 86.36, 73.66
    sb.place_component("C_VBUS", "DC:C_V", cv_x, cv_y, ref_xy=(cv_x - 2.54, cv_y - 1.27), val_xy=(cv_x - 2.54, cv_y + 1.27), ref_justify="right", val_justify="right")
    sb.wire(cv_x, vbus_y, cv_x, round(cv_y - 3.81, 2))
    sb.junction(cv_x, vbus_y)
    sb.wire(cv_x, round(cv_y + 3.81, 2), cv_x, round(cv_y + 7.62, 2))
    sb.place_power("GND", cv_x, round(cv_y + 7.62, 2))

    # CC1 (A5) -> R_CC1 -> GND, CC2 (B5) -> R_CC2 -> GND
    cc1_y = round(j1_y - 10.16, 2)  # 60.96
    cc2_y = round(j1_y - 5.08, 2)   # 66.04
    rcc1_x, rcc1_y = 58.42, 109.22
    rcc2_x, rcc2_y = 76.2, 109.22
    sb.place_component("R_CC1", "DC:R_V", rcc1_x, rcc1_y, ref_xy=(rcc1_x + 2.03, rcc1_y - 1.0), val_xy=(rcc1_x + 2.03, rcc1_y + 1.0), ref_justify="left", val_justify="left")
    sb.place_component("R_CC2", "DC:R_V", rcc2_x, rcc2_y, ref_xy=(rcc2_x + 2.03, rcc2_y - 1.0), val_xy=(rcc2_x + 2.03, rcc2_y + 1.0), ref_justify="left", val_justify="left")
    sb.wire(j1_px, cc1_y, rcc1_x, cc1_y)
    sb.label(conns[("J1", "A5")], 48.26, cc1_y, 0, "left bottom")
    sb.wire(rcc1_x, cc1_y, rcc1_x, round(rcc1_y - 3.81, 2))
    sb.wire(rcc1_x, round(rcc1_y + 3.81, 2), rcc1_x, round(rcc1_y + 7.62, 2))
    sb.place_power("GND", rcc1_x, round(rcc1_y + 7.62, 2))

    sb.wire(j1_px, cc2_y, rcc2_x, cc2_y)
    sb.label(conns[("J1", "B5")], 63.5, cc2_y, 0, "left bottom")
    sb.wire(rcc2_x, cc2_y, rcc2_x, round(rcc2_y - 3.81, 2))
    sb.wire(rcc2_x, round(rcc2_y + 3.81, 2), rcc2_x, round(rcc2_y + 7.62, 2))
    sb.place_power("GND", rcc2_x, round(rcc2_y + 7.62, 2))

    # USB D- (A7/B7) / D+ (A6/B6) labels
    dm_y = round(j1_y, 2)
    dp_y = round(j1_y + 5.08, 2)
    sb.wire(j1_px, dm_y, round(j1_px + 10.16, 2), dm_y)
    sb.label(conns[("J1", "A7")], round(j1_px + 10.16, 2), dm_y, 0, "right bottom")
    sb.wire(j1_px, dp_y, round(j1_px + 10.16, 2), dp_y)
    sb.label(conns[("J1", "A6")], round(j1_px + 10.16, 2), dp_y, 0, "right bottom")

    # SBU1 (A8) & SBU2 (B8) unused on USB 2.0
    sb.no_connect(j1_px, round(j1_y + 10.16, 2))
    sb.no_connect(j1_px, round(j1_y + 12.7, 2))

    # J1 GND + SHIELD bus to GND + PWR_FLAG
    gnd_bus_x = round(j1_px + 5.08, 2)  # 48.26
    gnd_y1 = round(j1_y + 15.24, 2)
    gnd_y2 = round(j1_y + 17.78, 2)
    for gy in (gnd_y1, gnd_y2):
        sb.wire(j1_px, gy, gnd_bus_x, gy)
    sb.wire(gnd_bus_x, gnd_y1, gnd_bus_x, round(gnd_y2 + 17.78, 2))
    sb.junction(gnd_bus_x, gnd_y2)
    sb.place_power("GND", gnd_bus_x, round(gnd_y2 + 17.78, 2))
    flg_y = round(gnd_y2 + 12.7, 2)
    sb.wire(gnd_bus_x, flg_y, round(gnd_bus_x - 10.16, 2), flg_y)
    sb.junction(gnd_bus_x, flg_y)
    sb.place_pwr_flag(round(gnd_bus_x - 10.16, 2), flg_y)

    # U2 AP2112K-3.3 LDO
    sb.place_component("U2", "DC:AP2112K_3V3", u2_x, u2_y, ref_xy=(u2_x - 8.89, u2_y - 10.5), val_xy=(u2_x + 8.89, u2_y - 10.5), ref_justify="left", val_justify="right")
    # Tie U2.EN (pin 3) to VIN (5V_VBUS)
    en_tie_x = round(u2_lpx - 5.08, 2)  # 96.52
    sb.wire(u2_lpx, u2_y, en_tie_x, u2_y)
    sb.wire(en_tie_x, u2_y, en_tie_x, vbus_y)
    sb.junction(en_tie_x, vbus_y)
    # U2.GND (pin 2)
    u2_gnd_y = round(u2_y + 5.08, 2)
    sb.wire(u2_lpx, u2_gnd_y, en_tie_x, u2_gnd_y)
    sb.wire(en_tie_x, u2_gnd_y, en_tie_x, round(u2_gnd_y + 7.62, 2))
    sb.place_power("GND", en_tie_x, round(u2_gnd_y + 7.62, 2))
    # U2.NC (pin 4)
    sb.no_connect(u2_rpx, round(u2_y + 5.08, 2))
    # U2.VOUT (pin 5) -> 3V3 rail + C_3V3 (10uF)
    vout_y = round(u2_y - 5.08, 2)  # 55.88
    c3_x, c3_y = 134.62, 73.66
    sb.wire(u2_rpx, vout_y, c3_x, vout_y)
    sb.wire(c3_x, vout_y, c3_x, round(vout_y - 5.08, 2))
    sb.junction(c3_x, vout_y)
    sb.place_power("3V3", c3_x, round(vout_y - 5.08, 2))
    sb.place_component("C_3V3", "DC:C_V", c3_x, c3_y, ref_xy=(c3_x + 2.54, c3_y - 1.27), val_xy=(c3_x + 2.54, c3_y + 1.27), ref_justify="left", val_justify="left")
    sb.wire(c3_x, vout_y, c3_x, round(c3_y - 3.81, 2))
    sb.wire(c3_x, round(c3_y + 3.81, 2), c3_x, round(c3_y + 7.62, 2))
    sb.place_power("GND", c3_x, round(c3_y + 7.62, 2))

    sb.text("Independent 5.1k CC1/CC2 pull-downs for USB-C 5V sink (GCT USB4110 all-SMD).\nAP2112K-3.3 provides up to 600 mA for ESP32-C3 + I2C sensors.", 22.86, 132.08, size=1.15, color=(70, 80, 95, 1))

    # =========================================================================
    # SECTION 2: RESET, BOOT, STRAPPING, STATUS LED & DEBUG (Bottom-Left)
    # =========================================================================
    sb.frame(17.78, 149.86, 149.86, 274.32, "2. RESET, BOOT, STRAPPING, LED & DEBUG")

    # Reset RC + SW1 circuit: 3V3 -> R_EN (pin 2=3V3, pin 1=EN) -> EN node -> (C_EN || SW1) -> GND
    en_y = 185.42
    ren_x, ren_y = 33.02, 172.72
    cen_x, cen_y = 33.02, 198.12
    sw1_x, sw1_y = 53.34, 198.12
    sb.place_component("R_EN", "DC:R_V_PU", ren_x, ren_y, ref_xy=(ren_x + 2.03, ren_y - 1.0), val_xy=(ren_x + 2.03, ren_y + 1.0), ref_justify="left", val_justify="left")
    sb.wire(ren_x, round(ren_y - 3.81, 2), ren_x, round(ren_y - 7.62, 2))
    sb.place_power(conns[("R_EN", "2")], ren_x, round(ren_y - 7.62, 2))
    sb.wire(ren_x, round(ren_y + 3.81, 2), ren_x, en_y)

    sb.place_component("C_EN", "DC:C_V", cen_x, cen_y, ref_xy=(cen_x + 2.54, cen_y - 1.27), val_xy=(cen_x + 2.54, cen_y + 1.27), ref_justify="left", val_justify="left")
    sb.wire(cen_x, en_y, cen_x, round(cen_y - 3.81, 2))
    sb.wire(cen_x, round(cen_y + 3.81, 2), cen_x, round(cen_y + 7.62, 2))
    sb.place_power("GND", cen_x, round(cen_y + 7.62, 2))

    sb.place_component("SW1", "DC:SW_V", sw1_x, sw1_y, ref_xy=(sw1_x + 2.54, sw1_y - 1.0), val_xy=(sw1_x + 2.54, sw1_y + 1.0), ref_justify="left", val_justify="left")
    sb.wire(ren_x, en_y, round(sw1_x + 12.7, 2), en_y)
    sb.junction(ren_x, en_y)
    sb.junction(sw1_x, en_y)
    sb.wire(sw1_x, en_y, sw1_x, round(sw1_y - 3.81, 2))
    sb.wire(sw1_x, round(sw1_y + 3.81, 2), sw1_x, round(sw1_y + 7.62, 2))
    sb.place_power("GND", sw1_x, round(sw1_y + 7.62, 2))
    sb.label(conns[("SW1", "1")], round(sw1_x + 12.7, 2), en_y, 0, "right bottom")

    # BOOT button (SW2 -> GND)
    sw2_x, sw2_y = 93.98, 198.12
    sb.place_component("SW2", "DC:SW_V", sw2_x, sw2_y, ref_xy=(sw2_x + 2.54, sw2_y - 1.0), val_xy=(sw2_x + 2.54, sw2_y + 1.0), ref_justify="left", val_justify="left")
    sb.wire(sw2_x, en_y, sw2_x, round(sw2_y - 3.81, 2))
    sb.wire(sw2_x, en_y, round(sw2_x + 12.7, 2), en_y)
    sb.label(conns[("SW2", "1")], round(sw2_x + 12.7, 2), en_y, 0, "right bottom")
    sb.wire(sw2_x, round(sw2_y + 3.81, 2), sw2_x, round(sw2_y + 7.62, 2))
    sb.place_power("GND", sw2_x, round(sw2_y + 7.62, 2))

    # ESP32-C3 strapping pull-ups (GPIO2 & GPIO8 must be HIGH for reliable SPI & USB Download Boot)
    for rref, rx, ry in (("R_GPIO2", 119.38, 172.72), ("R_GPIO8", 119.38, 200.66)):
        if rref not in cmap:
            continue
        sb.place_component(rref, "DC:R_V_PU", rx, ry, ref_xy=(rx + 2.03, ry - 1.0), val_xy=(rx + 2.03, ry + 1.0), ref_justify="left", val_justify="left")
        sb.wire(rx, round(ry - 3.81, 2), rx, round(ry - 7.62, 2))
        sb.place_power(conns[(rref, "2")], rx, round(ry - 7.62, 2))
        sb.wire(rx, round(ry + 3.81, 2), rx, round(ry + 7.62, 2))
        sb.wire(rx, round(ry + 7.62, 2), round(rx + 20.32, 2), round(ry + 7.62, 2))
        sb.label(conns[(rref, "1")], round(rx + 20.32, 2), round(ry + 7.62, 2), 0, "right bottom")

    # Status LED: LED_K (GPIO3) -> R_LED (1k) -> LED_A -> D1 (pin 2=A, pin 1=K) -> GND
    led_y = 236.22
    rled_x, d1_x = 45.72, 68.58
    sb.place_component("R_LED", "DC:R_H", rled_x, led_y, ref_xy=(rled_x, led_y - 2.54), val_xy=(rled_x, led_y + 2.54))
    sb.wire(round(rled_x - 12.7, 2), led_y, round(rled_x - 3.81, 2), led_y)
    sb.label(conns[("R_LED", "1")], round(rled_x - 12.7, 2), led_y, 0, "left bottom")
    sb.place_component("D1", "DC:LED_H", d1_x, led_y, ref_xy=(d1_x, led_y - 4.2), val_xy=(d1_x, led_y + 2.54))
    sb.wire(round(rled_x + 3.81, 2), led_y, round(d1_x - 3.81, 2), led_y)
    sb.label(conns[("R_LED", "2")], round((rled_x + d1_x) / 2 - 2.54, 2), led_y, 0, "left bottom")
    sb.wire(round(d1_x + 3.81, 2), led_y, round(d1_x + 8.89, 2), led_y)
    sb.wire(round(d1_x + 8.89, 2), led_y, round(d1_x + 8.89, 2), round(led_y + 5.08, 2))
    sb.place_power("GND", round(d1_x + 8.89, 2), round(led_y + 5.08, 2))

    # Debug test points TP_U0RX, TP_U0TX
    tp_x = 121.92
    for idx, tp_ref in enumerate(("TP_U0RX", "TP_U0TX")):
        ty = round(228.6 + idx * 12.7, 2)
        sb.place_component(tp_ref, "DC:TP", tp_x, ty, ref_xy=(tp_x + 2.03, ty - 0.9), val_xy=(tp_x + 2.03, ty + 1.1), ref_justify="left", val_justify="left")
        sb.wire(round(tp_x - 12.7, 2), ty, round(tp_x - 2.54, 2), ty)
        sb.label(conns[(tp_ref, "1")], round(tp_x - 12.7, 2), ty, 0, "left bottom")

    sb.text("SW1 resets ESP32-C3 (10k + 1uF power-on delay). SW2 pulls GPIO9 low for USB download mode.\nR_GPIO2 & R_GPIO8 (10k to 3V3) keep strapping pins HIGH per Espressif guidelines.", 22.86, 264.16, size=1.15, color=(70, 80, 95, 1))

    # =========================================================================
    # SECTION 3: MCU CORE — ESP32-C3-MINI-1-N4 (Center)
    # =========================================================================
    sb.frame(157.48, 17.78, 274.32, 218.44, "3. MCU CORE — ESP32-C3-MINI-1-N4 (53-PIN LGA)")

    u1_x, u1_y = 215.9, 104.14
    sb.place_component("U1", "DC:ESP32_C3_MINI_1", u1_x, u1_y, ref_xy=(u1_x - 22.86, u1_y - 29.5), val_xy=(u1_x + 22.86, u1_y - 29.5), ref_justify="left", val_justify="right")
    u1_lpx = round(u1_x - 22.86 - 3.81, 2)  # 189.23
    u1_rpx = round(u1_x + 22.86 + 3.81, 2)  # 242.57
    u1_bpy = round(u1_y + 27.94 + 3.81, 2)  # 135.89

    u1_left_map = {p[0]: round(u1_y - p[3], 2) for p in u1_left}
    u1_right_map = {p[0]: round(u1_y - p[3], 2) for p in u1_right}

    # U1.3 (3V3) + C_ESP decoupling right beside MCU
    cesp_x, cesp_y = 170.18, 93.98
    u1_3v3_y = u1_left_map["3"]  # 81.28
    sb.wire(u1_lpx, u1_3v3_y, cesp_x, u1_3v3_y)
    sb.wire(cesp_x, u1_3v3_y, cesp_x, round(u1_3v3_y - 5.08, 2))
    sb.junction(cesp_x, u1_3v3_y)
    sb.place_power("3V3", cesp_x, round(u1_3v3_y - 5.08, 2))
    sb.place_component("C_ESP", "DC:C_V", cesp_x, cesp_y, ref_xy=(cesp_x - 2.54, cesp_y - 1.27), val_xy=(cesp_x - 2.54, cesp_y + 1.27), ref_justify="right", val_justify="right")
    sb.wire(cesp_x, u1_3v3_y, cesp_x, round(cesp_y - 3.81, 2))
    sb.wire(cesp_x, round(cesp_y + 3.81, 2), cesp_x, round(cesp_y + 7.62, 2))
    sb.place_power("GND", cesp_x, round(cesp_y + 7.62, 2))

    # U1 active left pins: EN (8), IO9/BOOT (23), IO18/USB_DM (26), IO19/USB_DP (27), stacked GND (1,2,11,14,36..53)
    sb.connect_pin("U1", "8", u1_lpx, u1_left_map["8"], "left", stub=10.16)
    sb.connect_pin("U1", "23", u1_lpx, u1_left_map["23"], "left", stub=12.7)
    sb.connect_pin("U1", "26", u1_lpx, u1_left_map["26"], "left", stub=12.7)
    sb.connect_pin("U1", "27", u1_lpx, u1_left_map["27"], "left", stub=12.7)
    sb.connect_pin("U1", "1", u1_lpx, u1_left_map["1"], "left", stub=5.08)

    # U1 right pins: I2C, UART, RADAR_OUT, LED, TP, NC_GPIO2, NC_GPIO8
    for pnum, _, _, _ in u1_right:
        sb.connect_pin("U1", pnum, u1_rpx, u1_right_map[pnum], "right", stub=12.7)

    # U1 bottom unused NC LGA pins
    for _, _, _, px in u1_bottom:
        sb.no_connect(round(u1_x + px, 2), u1_bpy)

    # Design note inside MCU section
    i2c_devs = ", ".join(f"{d['part']} ({d['address']})" for d in spec["electrical"]["interfaces"]["i2c0"]["devices"])
    sb.text(
        f"SSOT Pin Map Summary (Rev {spec['project']['revision']} Official Datasheet Pins):\n"
        f"- I2C0: SDA=GPIO{spec['electrical']['firmware_pins']['i2c_sda']} (pin 18), SCL=GPIO{spec['electrical']['firmware_pins']['i2c_scl']} (pin 19) -> {i2c_devs}\n"
        f"- UART1 (LD2410C 256000 8N1, crossed): TX=GPIO{spec['electrical']['firmware_pins']['uart_tx']}->J2.RX, RX=GPIO{spec['electrical']['firmware_pins']['uart_rx']}->J2.TX, OUT=GPIO{spec['electrical']['firmware_pins']['radar_out']}\n"
        f"- USB Serial/JTAG: D-=GPIO{spec['electrical']['firmware_pins']['usb_dm']} (pin 26), D+=GPIO{spec['electrical']['firmware_pins']['usb_dp']} (pin 27)\n"
        f"- Strapping pins: GPIO{spec['electrical']['firmware_pins']['nc'][0]} (pin 5), GPIO{spec['electrical']['firmware_pins']['nc'][1]} (pin 22) pulled HIGH via 10k to 3V3 (no peripherals)\n"
        f"- RF Keepout: Y=0..6 mm copper-free on F.Cu & B.Cu",
        162.56, 187.96, size=1.15, color=(55, 70, 90, 1),
    )

    # =========================================================================
    # SECTION 4: THERMAL ISLAND — I2C0 SENSORS (Top-Right)
    # =========================================================================
    sb.frame(281.94, 17.78, 403.86, 154.94, "4. THERMAL ISLAND — I2C0 SENSORS")

    # I2C pull-up resistors R_SDA, R_SCL (pin 2=3V3 at top, pin 1=signal at bottom)
    rsda_x, rsda_y = 299.72, 43.18
    rscl_x, rscl_y = 327.66, 43.18
    for rref, rx, ry in (("R_SDA", rsda_x, rsda_y), ("R_SCL", rscl_x, rscl_y)):
        sb.place_component(rref, "DC:R_V_PU", rx, ry, ref_xy=(rx + 2.03, ry - 1.0), val_xy=(rx + 2.03, ry + 1.0), ref_justify="left", val_justify="left")
        sb.wire(rx, round(ry - 3.81, 2), rx, round(ry - 7.62, 2))
        sb.place_power(conns[(rref, "2")], rx, round(ry - 7.62, 2))
        sb.wire(rx, round(ry + 3.81, 2), rx, round(ry + 7.62, 2))
        sb.wire(rx, round(ry + 7.62, 2), round(rx + 12.7, 2), round(ry + 7.62, 2))
        sb.label(conns[(rref, "1")], round(rx + 12.7, 2), round(ry + 7.62, 2), 0, "right bottom")

    # U3 AHT20 (0x38) + C_AHT20
    u3_x, u3_y = 312.42, 86.36
    sb.place_component("U3", "DC:AHT20", u3_x, u3_y, ref_xy=(u3_x - 7.62, u3_y - 10.5), val_xy=(u3_x + 7.62, u3_y - 10.5), ref_justify="left", val_justify="right")
    u3_lpx = round(u3_x - 7.62 - 3.81, 2)
    u3_rpx = round(u3_x + 7.62 + 3.81, 2)
    for num, _, _, py in u3_left:
        sb.connect_pin("U3", num, u3_lpx, round(u3_y - py, 2), "left", stub=10.16)
    for num, _, _, py in u3_right:
        sb.connect_pin("U3", num, u3_rpx, round(u3_y - py, 2), "right", stub=5.08)

    ca_x, ca_y = 312.42, 121.92
    sb.place_component("C_AHT20", "DC:C_V", ca_x, ca_y, ref_xy=(ca_x + 2.54, ca_y - 1.27), val_xy=(ca_x + 2.54, ca_y + 1.27), ref_justify="left", val_justify="left")
    sb.wire(ca_x, round(ca_y - 3.81, 2), ca_x, round(ca_y - 7.62, 2))
    sb.place_power(conns[("C_AHT20", "1")], ca_x, round(ca_y - 7.62, 2))
    sb.wire(ca_x, round(ca_y + 3.81, 2), ca_x, round(ca_y + 7.62, 2))
    sb.place_power(conns[("C_AHT20", "2")], ca_x, round(ca_y + 7.62, 2))

    # U4 BMP280 (0x77) + C_BMP280
    u4_x, u4_y = 370.84, 86.36
    sb.place_component("U4", "DC:BMP280", u4_x, u4_y, ref_xy=(u4_x - 7.62, u4_y - 13.0), val_xy=(u4_x + 7.62, u4_y - 13.0), ref_justify="left", val_justify="right")
    u4_lpx = round(u4_x - 7.62 - 3.81, 2)
    u4_rpx = round(u4_x + 7.62 + 3.81, 2)
    # Tie VDD (8) + VDDIO (6) together to 3V3
    u4_vdd_y = round(u4_y - 7.62, 2)
    u4_vddio_y = round(u4_y - 2.54, 2)
    u4_p_x = round(u4_lpx - 5.08, 2)
    sb.wire(u4_lpx, u4_vdd_y, u4_p_x, u4_vdd_y)
    sb.wire(u4_lpx, u4_vddio_y, u4_p_x, u4_vddio_y)
    sb.wire(u4_p_x, u4_vdd_y, u4_p_x, u4_vddio_y)
    sb.wire(u4_p_x, u4_vdd_y, u4_p_x, round(u4_vdd_y - 5.08, 2))
    sb.junction(u4_p_x, u4_vdd_y)
    sb.place_power(conns[("U4", "8")], u4_p_x, round(u4_vdd_y - 5.08, 2))
    # SDA (3) / SCL (4)
    sb.connect_pin("U4", "3", u4_lpx, round(u4_y + 2.54, 2), "left", stub=10.16)
    sb.connect_pin("U4", "4", u4_lpx, round(u4_y + 7.62, 2), "left", stub=10.16)
    # Tie CSB (2) + SDO (5) together to 3V3 (I2C mode, addr 0x77)
    u4_csb_y = round(u4_y - 7.62, 2)
    u4_sdo_y = round(u4_y - 2.54, 2)
    u4_r_x = round(u4_rpx + 5.08, 2)
    sb.wire(u4_rpx, u4_csb_y, u4_r_x, u4_csb_y)
    sb.wire(u4_rpx, u4_sdo_y, u4_r_x, u4_sdo_y)
    sb.wire(u4_r_x, u4_csb_y, u4_r_x, u4_sdo_y)
    sb.wire(u4_r_x, u4_csb_y, u4_r_x, round(u4_csb_y - 5.08, 2))
    sb.junction(u4_r_x, u4_csb_y)
    sb.place_power(conns[("U4", "2")], u4_r_x, round(u4_csb_y - 5.08, 2))
    # Tie GND (1) + GND (7) together to GND
    u4_g1_y = round(u4_y + 2.54, 2)
    u4_g7_y = round(u4_y + 7.62, 2)
    sb.wire(u4_rpx, u4_g1_y, u4_r_x, u4_g1_y)
    sb.wire(u4_rpx, u4_g7_y, u4_r_x, u4_g7_y)
    sb.wire(u4_r_x, u4_g1_y, u4_r_x, round(u4_g7_y + 5.08, 2))
    sb.junction(u4_r_x, u4_g7_y)
    sb.place_power("GND", u4_r_x, round(u4_g7_y + 5.08, 2))

    cb_x, cb_y = 370.84, 121.92
    sb.place_component("C_BMP280", "DC:C_V", cb_x, cb_y, ref_xy=(cb_x + 2.54, cb_y - 1.27), val_xy=(cb_x + 2.54, cb_y + 1.27), ref_justify="left", val_justify="left")
    sb.wire(cb_x, round(cb_y - 3.81, 2), cb_x, round(cb_y - 7.62, 2))
    sb.place_power(conns[("C_BMP280", "1")], cb_x, round(cb_y - 7.62, 2))
    sb.wire(cb_x, round(cb_y + 3.81, 2), cb_x, round(cb_y + 7.62, 2))
    sb.place_power(conns[("C_BMP280", "2")], cb_x, round(cb_y + 7.62, 2))

    sb.text("Thermal island (Y=38.5..50 mm) separated by 2.0 mm U-slot.\nAHT20=0x38, BMP280=0x77 (CSB=3V3 I2C, SDO=3V3 addr 0x77).", 287.02, 144.78, size=1.15, color=(70, 80, 95, 1))

    # =========================================================================
    # SECTION 5: BACK-SIDE RADAR INTERFACE (Mid-Right)
    # =========================================================================
    sb.frame(281.94, 162.56, 403.86, 236.22, "5. BACK-SIDE RADAR — HLK-LD2410C (1x5P 2.54mm)")

    j2_x, j2_y = 345.44, 198.12
    sb.place_component("J2", "DC:LD2410C_HDR", j2_x, j2_y, ref_xy=(j2_x - 7.62, j2_y - 14.5), val_xy=(j2_x - 7.62, j2_y + 15.24), ref_justify="left", val_justify="left")
    j2_lpx = round(j2_x - 7.62 - 3.81, 2)
    for num, _, _, py in j2_left:
        if num == "5V":
            p_y = round(j2_y - py, 2)  # 208.28
            sb.wire(j2_lpx, p_y, round(j2_lpx - 7.62, 2), p_y)
            sb.wire(round(j2_lpx - 7.62, 2), p_y, round(j2_lpx - 7.62, 2), round(p_y + 7.62, 2))
            sb.wire(round(j2_lpx - 7.62, 2), round(p_y + 7.62, 2), round(j2_lpx - 15.24, 2), round(p_y + 7.62, 2))
            sb.place_power(conns[("J2", "5V")], round(j2_lpx - 15.24, 2), round(p_y + 7.62, 2))
        elif num == "GND":
            p_y = round(j2_y - py, 2)  # 203.20
            sb.wire(j2_lpx, p_y, round(j2_lpx - 25.4, 2), p_y)
            sb.wire(round(j2_lpx - 25.4, 2), p_y, round(j2_lpx - 25.4, 2), round(p_y + 5.08, 2))
            sb.place_power("GND", round(j2_lpx - 25.4, 2), round(p_y + 5.08, 2))
        else:
            sb.connect_pin("J2", num, j2_lpx, round(j2_y - py, 2), "left", stub=15.24)

    if "C_RADAR" in cmap:
        cr_x, cr_y = 294.64, 218.44
        sb.place_component("C_RADAR", "DC:C_V", cr_x, cr_y, ref_xy=(cr_x + 2.54, cr_y - 1.27), val_xy=(cr_x + 2.54, cr_y + 1.27), ref_justify="left", val_justify="left")
        sb.wire(cr_x, round(cr_y - 3.81, 2), cr_x, round(cr_y - 7.62, 2))
        sb.place_power(conns[("C_RADAR", "1")], cr_x, round(cr_y - 7.62, 2))
        sb.wire(cr_x, round(cr_y + 3.81, 2), cr_x, round(cr_y + 7.62, 2))
        sb.place_power(conns[("C_RADAR", "2")], cr_x, round(cr_y + 7.62, 2))

    sb.text("Back-side 1x5P header (back view:\nTX/RX/OUT/GND/5V left-to-right,\nHLK-LD2410C antenna faces outward).\nUART crossed: TX->UART_RX, RX->UART_TX.\n5V_VBUS + local 10uF C_RADAR.", 358.14, 190.5, size=1.1, color=(70, 80, 95, 1))

    # =========================================================================
    # SECTION 6: MECHANICAL MOUNTING HOLES (Bottom-Center, clear of title block)
    # =========================================================================
    sb.frame(157.48, 226.06, 274.32, 274.32, "6. MECHANICAL — 4x M2 NPTH MOUNTING HOLES")
    hole_refs = [c["ref"] for c in components(spec) if c.get("exclude_bom")]
    for idx, href in enumerate(hole_refs):
        hx = round(175.26 + idx * 25.4, 2)
        hy = 251.46
        sb.place_component(href, "DC:MH", hx, hy, ref_xy=(hx, hy - 3.3), val_xy=(hx, hy + 4.3), in_bom=False)
        sb.no_connect(hx, round(hy + 2.54, 2))

    # Assemble root schematic node
    root = SNode([
        "kicad_sch",
        SNode(["version", KICAD_SCH_VERSION]),
        SNode(["generator", q("eeschema")]),
        SNode(["generator_version", q("8.0")]),
        SNode(["uuid", ROOT_UUID]),
        SNode(["paper", q("A3")]),
        SNode([
            "title_block",
            SNode(["title", q(spec["project"]["title"])]),
            SNode(["date", q("2026-12-06")]),
            SNode(["rev", q(spec["project"]["revision"])]),
            SNode(["company", q(spec["project"]["company"])]),
            SNode(["comment", 1, q("Generated from spec/hardware.yaml (Hardware-as-Code SSOT)")]),
            SNode(["comment", 2, q("28 x 50 mm 2-layer PCB · ESP32-C3-MINI-1 + AHT20 + BMP280 + HLK-LD2410C")]),
        ]),
        lib_symbols,
        *sb.split_wires_at_junctions(),
        SNode(["sheet_instances", SNode(["path", q("/"), SNode(["page", q("1")])])]),
    ])

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(sexpr(root) + "\n", encoding="utf-8")
    return out_path


def run_erc_and_export(cli: Path, sch_path: Path = SCH) -> None:
    """Run strict KiCad ERC and export SVG, PDF, and PNG schematic previews."""
    erc_json = run_kicad_cli(
        cli, "sch", "erc", "--severity-all", "--format", "json",
        "--output", str(ERC_JSON), "--exit-code-violations", str(sch_path),
    )
    run_kicad_cli(
        cli, "sch", "erc", "--severity-all",
        "--output", str(ERC_RPT), str(sch_path),
    )
    report = json.loads(ERC_JSON.read_text(encoding="utf-8"))
    violations = [v for sheet in report.get("sheets", []) for v in sheet.get("violations", [])]
    if erc_json.returncode != 0 or violations:
        summary = "\n".join(f"  - {v.get('type')}: {v.get('description')}" for v in violations[:20])
        raise RuntimeError(f"KiCad ERC failed ({len(violations)} findings):\n{summary}")

    # Export SVG & PDF
    svg_dir = BUILD / "_sch_svg"
    if svg_dir.exists():
        shutil.rmtree(svg_dir)
    svg_dir.mkdir(parents=True)
    r_svg = run_kicad_cli(cli, "sch", "export", "svg", "--output", str(svg_dir), str(sch_path))
    if r_svg.returncode != 0:
        raise RuntimeError(f"schematic SVG export failed:\n{r_svg.stdout}\n{r_svg.stderr}")
    svgs = sorted(svg_dir.glob("*.svg"))
    if not svgs:
        raise RuntimeError("schematic SVG export produced no files")
    shutil.copy2(svgs[0], SCH_SVG)
    shutil.rmtree(svg_dir)

    r_pdf = run_kicad_cli(cli, "sch", "export", "pdf", "--output", str(SCH_PDF), str(sch_path))
    if r_pdf.returncode != 0:
        raise RuntimeError(f"schematic PDF export failed:\n{r_pdf.stdout}\n{r_pdf.stderr}")

    if shutil.which("rsvg-convert"):
        rr = subprocess.run(
            ["rsvg-convert", "-w", "2200", "-b", "white", str(SCH_SVG), "-o", str(SCH_PNG)],
            capture_output=True, text=True,
        )
        if rr.returncode != 0:
            raise RuntimeError(f"rsvg-convert failed for schematic:\n{rr.stderr}")
        print(f"generated {SCH_PNG.relative_to(ROOT)}")

    print(f"generated {SCH_SVG.relative_to(ROOT)}")
    print(f"generated {SCH_PDF.relative_to(ROOT)}")
    print(f"ERC clean: 0 violations ({ERC_RPT.relative_to(ROOT)})")


def main() -> None:
    spec = load_spec()
    KICAD_BUILD.mkdir(parents=True, exist_ok=True)
    path = build_schematic(spec)
    print(f"generated {path.relative_to(ROOT)}")
    cli = find_kicad_cli()
    if cli:
        run_erc_and_export(cli, path)
    else:
        print("KiCad CLI unavailable; skipped local ERC and schematic export.")


if __name__ == "__main__":
    main()
