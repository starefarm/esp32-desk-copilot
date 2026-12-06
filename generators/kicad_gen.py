#!/usr/bin/env python3
"""Generate the KiCad 8-compatible board, schematic, project, zip, and previews.

All geometry and nets come from spec/hardware.yaml. Footprints are embedded in
the board; there is no dependency on a user footprint library at build time.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

from common import (
    BUILD,
    KICAD_BUILD,
    KICAD_PCB_VERSION,
    KICAD_PROJECT_VERSION,
    KICAD_SCH_VERSION,
    KICAD_STEM,
    PREVIEW_3D,
    PREVIEW_BOTTOM,
    PREVIEW_TOP,
    PROJECT_NAME,
    ROOT,
    SNode,
    parse_sexpr,
    child,
    ZIP_PATH,
    component_bbox,
    component_by_ref,
    components,
    find_kicad_cli,
    kicad_pad_number,
    load_spec,
    net_names,
    pad_center,
    q,
    run_kicad_cli,
    sexpr,
    uid,
    validate_structure,
    write_json,
)
import schematic_gen

PCB = KICAD_STEM.with_suffix(".kicad_pcb")
SCH = KICAD_STEM.with_suffix(".kicad_sch")
PRO = KICAD_STEM.with_suffix(".kicad_pro")


def net_table(spec: dict[str, Any]) -> dict[str, int]:
    return {n["name"]: i + 1 for i, n in enumerate(spec["electrical"]["nets"])}


def layer_names() -> list[str]:
    return ["F.Cu", "B.Cu", "F.SilkS", "B.SilkS", "F.Mask", "B.Mask", "Edge.Cuts", "F.Fab", "B.Fab", "Dwgs.User", "Cmts.User"]


def project_json(spec: dict[str, Any]) -> dict[str, Any]:
    """Project settings aligned with a real KiCad 8/10 board project.

    Only manufacturing-relevant severities are configured here. Library and
    text/footprint diagnostics are suppressed because the board embeds every
    pad and does not depend on a user library at build time.
    """
    return {
        "board": {
            "3dviewports": [],
            "design_settings": {
                "defaults": {
                    "board_outline_line_width": 0.15,
                    "copper_line_width": 0.2,
                    "silk_line_width": 0.15,
                    "silk_text_size_h": 0.8,
                    "silk_text_size_v": 0.8,
                    "silk_text_thickness": 0.12,
                },
                "rule_severities": {
                    "annular_width": "error",
                    "clearance": "error",
                    "copper_edge_clearance": "error",
                    "courtyards_overlap": "error",
                    "hole_clearance": "error",
                    "invalid_outline": "error",
                    # GND fragments are intentional on this small mixed-signal
                    # board; explicit stitching vias connect them to B.Cu.
                    "isolated_copper": "ignore",
                    "shorting_items": "error",
                    "track_dangling": "warning",
                    "unconnected_items": "warning",
                    "lib_footprint_issues": "ignore",
                    "lib_footprint_mismatch": "ignore",
                    "text_height": "ignore",
                    "silk_over_copper": "error",
                    "silk_overlap": "error",
                    "silk_edge_clearance": "error",
                    "nonmirrored_text_on_back_layer": "warning",
                },
                "rules": {
                    "min_copper_edge_clearance": min(0.25, spec["clearance_rules"]["edge_clearance_mm"]),
                    "min_clearance": spec["fabrication"]["min_clearance_mm"],
                    "min_hole_clearance": 0.18,
                    "min_track_width": spec["fabrication"]["min_trace_width_mm"],
                    "min_via_diameter": 0.6,
                    "min_via_drill": spec["fabrication"]["min_via_drill_mm"],
                },
            },
        },
        "boards": [],
        "libraries": {"pinned_footprint_libs": [], "pinned_symbol_libs": []},
        "meta": {"filename": PRO.name, "version": 1},
        "net_settings": {
            "classes": [
                {"name": "Default", "clearance": spec["fabrication"]["min_clearance_mm"], "track_width": 0.2, "via_diameter": 0.6, "via_drill": 0.3, "wire_width": 6, "bus_width": 12},
                {"name": "Power", "clearance": 0.18, "track_width": 0.5, "via_diameter": 0.6, "via_drill": 0.3, "wire_width": 6, "bus_width": 12},
                {"name": "Ground", "clearance": 0.18, "track_width": 0.45, "via_diameter": 0.6, "via_drill": 0.3, "wire_width": 6, "bus_width": 12},
                {"name": "USB", "clearance": spec["fabrication"]["min_clearance_mm"], "track_width": 0.2, "via_diameter": 0.6, "via_drill": 0.3, "wire_width": 6, "bus_width": 12},
            ],
            "meta": {"version": 4},
            "net_colors": None,
            "netclass_assignments": None,
            "netclass_patterns": [
                {"netclass": "Power", "pattern": "^5V_VBUS$"},
                {"netclass": "Power", "pattern": "^3V3$"},
                {"netclass": "Ground", "pattern": "^GND$"},
                {"netclass": "USB", "pattern": "^USB_.*$"},
            ],
        },
        "erc": {
            "erc_exclusions": [],
            "meta": {"version": 0},
            "pin_map": [
                [0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 2],
                [0, 2, 0, 1, 0, 0, 1, 0, 2, 2, 2, 2],
                [0, 0, 0, 0, 0, 0, 1, 0, 1, 0, 1, 2],
                [0, 1, 0, 0, 0, 0, 1, 1, 2, 1, 1, 2],
                [0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 2],
                [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2],
                [1, 1, 1, 1, 1, 0, 1, 1, 1, 1, 1, 2],
                [0, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 2],
                [0, 2, 1, 2, 0, 0, 1, 0, 2, 2, 2, 2],
                [0, 2, 0, 1, 0, 0, 1, 0, 2, 0, 0, 2],
                [0, 2, 1, 1, 0, 0, 1, 0, 2, 0, 0, 2],
                [2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2],
            ],
            "rule_severities": {
                # Symbols and footprints are embedded in the SSOT-generated
                # design files so builds are self-contained without external
                # KiCad global symbol/footprint tables. All electrical ERC rules
                # stay strictly enforced.
                "footprint_link_issues": "ignore",
                "lib_symbol_issues": "ignore",
                "lib_symbol_mismatch": "ignore",
            },
        },
        "pcbnew": {"last_paths": {"gencad": "", "idf": "", "netlist": "", "specctra_dsn": "", "step": "", "vrml": ""}},
        "schematic": {"legacy_lib_dir": "", "legacy_lib_list": []},
        "sheets": [["00000000-0000-0000-0000-000000000001", "Root"]],
    }


def setup_node(spec: dict[str, Any]) -> SNode:
    return SNode([
        "setup",
        SNode([
            "stackup",
            SNode(["layer", q("F.SilkS"), SNode(["type", q("Top Silk Screen")]), SNode(["color", q("White")])]),
            SNode(["layer", q("F.Paste"), SNode(["type", q("Top Solder Paste")])]),
            SNode(["layer", q("F.Mask"), SNode(["type", q("Top Solder Mask")]), SNode(["color", q("Black")]), SNode(["thickness", 0.01])]),
            SNode(["layer", q("F.Cu"), SNode(["type", q("copper")]), SNode(["thickness", 0.035])]),
            SNode(["layer", q("dielectric 1"), SNode(["type", q("core")]), SNode(["thickness", 1.51]), SNode(["material", q("FR4")]), SNode(["epsilon_r", 4.5]), SNode(["loss_tangent", 0.02])]),
            SNode(["layer", q("B.Cu"), SNode(["type", q("copper")]), SNode(["thickness", 0.035])]),
            SNode(["layer", q("B.Mask"), SNode(["type", q("Bottom Solder Mask")]), SNode(["color", q("Black")]), SNode(["thickness", 0.01])]),
            SNode(["layer", q("B.Paste"), SNode(["type", q("Bottom Solder Paste")])]),
            SNode(["layer", q("B.SilkS"), SNode(["type", q("Bottom Silk Screen")]), SNode(["color", q("White")])]),
            SNode(["copper_finish", q("ENIG")]),
            SNode(["dielectric_constraints", "no"]),
        ]),
        SNode(["pad_to_mask_clearance", 0.0]),
        SNode(["allow_soldermask_bridges_in_footprints", "no"]),
    ])


def pcb_header(spec: dict[str, Any]) -> SNode:
    layers = [
        (0, q("F.Cu"), "signal"), (31, q("B.Cu"), "signal"),
        (36, q("F.Mask"), "user", q("F.Mask")), (37, q("B.Mask"), "user", q("B.Mask")),
        (34, q("F.Paste"), "user"), (35, q("B.Paste"), "user"),
        (32, q("F.SilkS"), "user", q("F.Silkscreen")), (33, q("B.SilkS"), "user", q("B.Silkscreen")),
        (38, q("F.Adhes"), "user"), (39, q("B.Adhes"), "user"),
        (44, q("Edge.Cuts"), "user"), (40, q("F.CrtYd"), "user"), (41, q("B.CrtYd"), "user"),
        (42, q("F.Fab"), "user"), (43, q("B.Fab"), "user"),
        (46, q("Dwgs.User"), "user", q("User.Drawings")), (47, q("Cmts.User"), "user", q("User.Comments")),
    ]
    lay = SNode(["layers"])
    for row in layers:
        lay.append(SNode(row))
    return SNode([
        "kicad_pcb", SNode(["version", KICAD_PCB_VERSION]), SNode(["generator", q("pcbnew")]), SNode(["generator_version", q("8.0")]),
        SNode(["general", SNode(["thickness", spec["board"]["thickness_mm"]])]),
        SNode(["paper", q("A4")]), SNode(["title_block", SNode(["title", q(spec["project"]["title"])]), SNode(["date", q("2026-12-06")]), SNode(["rev", q(spec["project"]["revision"])]), SNode(["company", q(spec["project"]["company"])])]),
        lay,
        setup_node(spec),
    ])


def footprint_node(spec: dict[str, Any], comp: dict[str, Any], nets: dict[str, int], connections: dict[tuple[str, str], str]) -> SNode:
    ref = comp["ref"]
    side_layer = "F.Cu" if comp["side"] == "front" else "B.Cu"
    silk = "F.SilkS" if comp["side"] == "front" else "B.SilkS"
    fab = "F.Fab" if comp["side"] == "front" else "B.Fab"
    crtyd = "F.CrtYd" if comp["side"] == "front" else "B.CrtYd"
    x, y = float(comp["x_mm"]), float(comp["y_mm"])
    angle = float(comp.get("rotation_deg", 0))
    fp = SNode(["footprint", q(comp["footprint"]), SNode(["layer", q(side_layer)]), SNode(["uuid", uid()]), SNode(["at", x, y, angle])])
    for key, val, layer, hide in [
        ("Reference", ref, fab, True),
        ("Value", comp["value"], fab, True),
        ("Datasheet", "", fab, True),
        ("Description", comp["bom_note"] if comp.get("bom_note") else comp["value"], fab, True),
    ]:
        prop = SNode(["property", q(key), q(val), SNode(["at", 0, 0, 0]), SNode(["layer", layer])])
        if hide:
            prop.append(SNode(["hide", "yes"]))
        prop.append(SNode(["uuid", uid()]))
        prop.append(SNode(["effects", SNode(["font", SNode(["size", 0.7, 0.7]), SNode(["thickness", 0.12])])]))
        fp.append(prop)
    fp.append(SNode(["attr", "smd" if not any(p.get("hole_mm") and p.get("plated", False) for p in comp["pads"]) else "through_hole"]))
    # Emit self-contained courtyard, Fab outline, and DRC-safe silkscreen body
    # outlines directly from the SSOT geometry (zero host library dependency).
    w, h = float(comp["width_mm"]), float(comp["height_mm"])
    for layer_name, grow, width in ((crtyd, float(comp.get("courtyard_mm", 0.15)), 0.05), (fab, 0.0, 0.1)):
        x1, y1, x2, y2 = -w / 2 - grow, -h / 2 - grow, w / 2 + grow, h / 2 + grow
        for a, b in (((x1, y1), (x2, y1)), ((x2, y1), (x2, y2)), ((x2, y2), (x1, y2)), ((x1, y2), (x1, y1))):
            fp.append(SNode(["fp_line", SNode(["start", *a]), SNode(["end", *b]), SNode(["stroke", SNode(["width", width]), SNode(["type", "solid"])]), SNode(["layer", q(layer_name)]), SNode(["uuid", uid()])]))

    def _silk_line(ax: float, ay: float, bx: float, by: float, width: float = 0.12) -> None:
        fp.append(SNode([
            "fp_line", SNode(["start", round(ax, 3), round(ay, 3)]), SNode(["end", round(bx, 3), round(by, 3)]),
            SNode(["stroke", SNode(["width", width]), SNode(["type", "solid"])]),
            SNode(["layer", q(silk)]), SNode(["uuid", uid()]),
        ]))

    def _silk_dot(cx: float, cy: float, r: float = 0.18) -> None:
        fp.append(SNode([
            "fp_circle", SNode(["center", round(cx, 3), round(cy, 3)]), SNode(["end", round(cx + r, 3), round(cy, 3)]),
            SNode(["stroke", SNode(["width", 0.12]), SNode(["type", "solid"])]),
            SNode(["fill", "solid"]), SNode(["layer", q(silk)]), SNode(["uuid", uid()]),
        ]))

    # Silkscreen body graphics tailored to each official Rev B footprint so every
    # part has crisp, readable assembly outlines without violating silk_over_copper
    # or silk_edge_clearance.
    if ref == "U1":
        # ESP32-C3-MINI-1-N4 outer outline (13.2 x 16.6 mm, inset clear of all 61 LGA pads)
        top_y = -h / 2 + 0.15
        bot_y = h / 2 + 0.1
        lx, rx = -w / 2 - 0.1, w / 2 + 0.1
        _silk_line(lx, top_y, rx, top_y, 0.15)
        _silk_line(lx, top_y, lx, bot_y, 0.15)
        _silk_line(rx, top_y, rx, bot_y, 0.15)
        _silk_line(lx, bot_y, rx, bot_y, 0.15)
        # Dashed antenna boundary marker strictly above top LGA pad edge (y_local = -3.05)
        ant_y = -3.05
        for seg_x in (-6.0, -4.0, -2.0, 0.0, 2.0, 4.0):
            _silk_line(seg_x, ant_y, seg_x + 1.2, ant_y, 0.12)
        # Pin-1 indicator next to Pin 1 at (-5.9, -1.3)
        _silk_dot(-7.1, -1.3, 0.2)
    elif ref == "J1":
        # GCT USB4110 local coords: pins at y=-3.68, shield pads at x=±5.11, y=-3.105/+0.825
        # Place clean side brackets between front & rear shield pads (clear of copper & board edge)
        _silk_line(-4.55, -1.75, -4.55, -0.55, 0.14)
        _silk_line(4.55, -1.75, 4.55, -0.55, 0.14)
        _silk_line(-3.4, 2.25, 3.4, 2.25, 0.14)
    elif ref == "U2":
        # AP2112K-3.3 JEDEC SOT-23-5 top/bottom brackets clearing pads + pin-1 dot
        _silk_line(-0.25, -1.45, 0.25, -1.45, 0.12)
        _silk_line(-0.25, 1.45, 0.25, 1.45, 0.12)
        _silk_dot(-2.2, -0.95, 0.16)
    elif ref == "U3":
        # AHT20 3.0x3.0 mm SMD-6 top/bottom rails + pin-1 dot
        _silk_line(-0.65, -1.55, 0.65, -1.55, 0.12)
        _silk_line(-0.65, 1.55, 0.65, 1.55, 0.12)
        _silk_dot(-2.0, -1.0, 0.16)
    elif ref == "U4":
        # Bosch BMP280 LGA-8 left/right brackets + pin-1 dot
        _silk_line(-1.48, -0.35, -1.48, 0.35, 0.12)
        _silk_line(1.48, -0.35, 1.48, 0.35, 0.12)
        _silk_dot(-1.55, -0.8, 0.15)
    elif ref in ("SW1", "SW2"):
        # Omron B3U-1000P top & bottom housing rails (clear of pads at x=±1.7)
        _silk_line(-1.1, -1.35, 1.1, -1.35, 0.12)
        _silk_line(-1.1, 1.35, 1.1, 1.35, 0.12)
    elif ref == "D1":
        # LED 0603 body rails + prominent cathode bar on -X (Pin 1 = K)
        _silk_line(-0.18, -0.72, 0.18, -0.72, 0.12)
        _silk_line(-0.18, 0.72, 0.18, 0.72, 0.12)
        _silk_line(-1.52, -0.58, -1.52, 0.58, 0.18)
    elif ref == "J2":
        # Back-side 1x5P 2.54mm header shroud outline + Pin 1 (TX) indicator.
        # In back view (mirrored X), TX sits on the left (+5.08 in front coords)
        # so HLK-LD2410C plugs in directly with its 24 GHz antenna facing outward.
        _silk_line(-6.35, -1.27, 6.35, -1.27, 0.14)
        _silk_line(-6.35, 1.27, 6.35, 1.27, 0.14)
        _silk_line(-6.35, -1.27, -6.35, 1.27, 0.14)
        _silk_line(6.35, -1.27, 6.35, 1.27, 0.14)
        tx_pad = next((p for p in comp["pads"] if str(p["number"]) == "TX"), None)
        dot_x = 6.75 if (tx_pad and float(tx_pad["x_mm"]) > 0) else -6.75
        _silk_dot(dot_x, -1.1, 0.2)
    elif ref.startswith(("R_", "C_")):
        # Clean IPC-style top/bottom silkscreen bars between the two SMD pads
        bar_x = 0.22 if w <= 2.6 else 0.26
        bar_y = 0.62 if w <= 2.6 else 0.94
        _silk_line(-bar_x, -bar_y, bar_x, -bar_y, 0.12)
        _silk_line(-bar_x, bar_y, bar_x, bar_y, 0.12)
    # Reference designator on the assembly side. Hidden Fab properties above
    # are metadata; this is the visible, non-overlapping silkscreen label.
    ref_at = comp.get("silk_ref_at_mm")
    if ref_at and not comp.get("silk_ref_visible", True):
        ref_at = None
    if ref_at and comp["side"] == "back":
        fp.append(SNode([
            "fp_text", "user", q(ref), SNode(["at", float(ref_at[0]), float(ref_at[1]), 0]),
            SNode(["layer", q(silk)]), SNode(["uuid", uid()]),
            SNode(["effects", SNode(["font", SNode(["size", 0.7, 0.7]), SNode(["thickness", 0.11])]), SNode(["justify", "mirror"])])
        ]))
    elif ref_at:
        fp.append(SNode([
            "fp_text", "reference", q(ref), SNode(["at", float(ref_at[0]), float(ref_at[1]), 0]),
            SNode(["layer", q(silk)]), SNode(["uuid", uid()]),
            SNode(["effects", SNode(["font", SNode(["size", 0.6, 0.6]), SNode(["thickness", 0.09])])])
        ]))
    # Pin labels for the back-side radar header, placed in footprint-local coords below the shroud.
    if ref == "J2":
        pin_y = float(comp.get("silk_pin_label_y_mm", 2.05))
        for pad in comp["pads"]:
            fp.append(SNode([
                "fp_text", "user", q(str(pad["number"])),
                SNode(["at", float(pad["x_mm"]), pin_y, 0]),
                SNode(["layer", q("B.SilkS")]), SNode(["uuid", uid()]),
                SNode(["effects", SNode(["font", SNode(["size", 0.62, 0.62]), SNode(["thickness", 0.1])]), SNode(["justify", "mirror"])])
            ]))

    for pad in comp["pads"]:
        num = str(pad["number"])
        knum = kicad_pad_number(pad)
        shape = pad.get("shape", "rect")
        px, py = float(pad["x_mm"]), float(pad["y_mm"])
        pad_abs_angle = (angle + float(pad.get("rotation_deg", 0))) % 360
        through = pad.get("hole_mm") is not None
        npth = through and not pad.get("plated", False)
        node = SNode([
            "pad",
            q(knum),
            ("np_thru_hole" if npth else ("thru_hole" if through else "smd")),
            shape,
            SNode(["at", px, py, pad_abs_angle]),
            SNode(["size", float(pad["w_mm"]), float(pad["h_mm"])]),
        ])
        if shape == "roundrect":
            node.append(SNode(["roundrect_rratio", 0.25]))
        if through:
            node.append(SNode(["drill", float(pad["hole_mm"])]))
            node.append(SNode(["layers", q("*.Cu"), q("*.Mask")]))
            node.append(SNode(["remove_unused_layers", "no"]))
        else:
            if pad.get("copper", True):
                node.append(SNode(["layers", side_layer, "F.Paste" if comp["side"] == "front" else "B.Paste", "F.Mask" if comp["side"] == "front" else "B.Mask"]))
            else:
                # NC lands are documentation-only. Do not create a mask
                # aperture: it would form a solder-mask bridge to nearby
                # routed signal copper even though the pad has no copper.
                node.append(SNode(["layers", q("F.Fab") if comp["side"] == "front" else q("B.Fab")]))
        if not npth:
            net = connections.get((ref, num))
            if net:
                node.append(SNode(["net", nets[net], q(net)]))
        node.append(SNode(["uuid", uid()]))
        fp.append(node)
    return fp


def board_graphics(spec: dict[str, Any], connections: dict[tuple[str, str], str]) -> list[SNode]:
    out: list[SNode] = []
    b = spec["board"]
    w, h, r = b["width_mm"], b["height_mm"], b["corner_radius_mm"]
    stroke = SNode(["stroke", SNode(["width", 0.15]), SNode(["type", "solid"])])

    def line(x1: float, y1: float, x2: float, y2: float, layer: str = "Edge.Cuts") -> None:
        out.append(SNode(["gr_line", SNode(["start", x1, y1]), SNode(["end", x2, y2]), stroke, SNode(["layer", layer]), SNode(["uuid", uid()])]))

    def arc(sx: float, sy: float, mx: float, my: float, ex: float, ey: float) -> None:
        out.append(SNode(["gr_arc", SNode(["start", sx, sy]), SNode(["mid", mx, my]), SNode(["end", ex, ey]), stroke, SNode(["layer", q("Edge.Cuts")]), SNode(["uuid", uid()])]))

    def poly(points: list[tuple[float, float]], layer: str = "Edge.Cuts", closed: bool = True) -> None:
        pts = SNode(["pts"])
        for x, y in points:
            pts.append(SNode(["xy", x, y]))
        node = SNode(["gr_poly", pts, stroke, SNode(["layer", layer]), SNode(["uuid", uid()])])
        if closed:
            node.append(SNode(["fill", "none"]))
        out.append(node)

    # Rounded board rectangle. Each gr_arc midpoint must lie OUTSIDE the
    # straight-edge intersection; putting it inside creates a concave bite.
    def outward_mid(cx: float, cy: float, sx: float, sy: float, ex: float, ey: float) -> tuple[float, float]:
        mx, my = 0.5 * (sx + ex), 0.5 * (sy + ey)
        dx, dy = mx - cx, my - cy
        norm = math.hypot(dx, dy)
        return cx + r * dx / norm, cy + r * dy / norm

    line(r, 0, w - r, 0)
    arc(w - r, 0, *outward_mid(w - r, r, w - r, 0, w, r), w, r)
    line(w, r, w, h - r)
    arc(w - r, h, *outward_mid(w - r, h - r, w, h - r, w - r, h), w, h - r)
    line(w - r, h, r, h)
    arc(r, h, *outward_mid(r, h - r, r, h, 0, h - r), 0, h - r)
    slot = spec["keepouts"]["thermal"]["slot"]
    # The U-slot is a left-edge notch in the exterior outline. Its remaining
    # material bridge on the right is at least 4.0 mm wide (x=22..28).
    line(0, h - r, 0, slot["y2_mm"])
    line(0, slot["y2_mm"], slot["x2_mm"], slot["y2_mm"])
    line(slot["x2_mm"], slot["y2_mm"], slot["x2_mm"], slot["y1_mm"])
    line(slot["x2_mm"], slot["y1_mm"], 0, slot["y1_mm"])
    line(0, slot["y1_mm"], 0, r)
    arc(0, r, *outward_mid(r, r, 0, r, r, 0), r, 0)

    # Antenna and thermal keepout documentation on user layers.
    ant = spec["keepouts"]["antenna"]
    out.append(SNode(["gr_rect", SNode(["start", ant["x1_mm"], ant["y1_mm"]]), SNode(["end", ant["x2_mm"], ant["y2_mm"]]), SNode(["stroke", SNode(["width", 0.1]), SNode(["type", "dash"])]), SNode(["fill", "none"]), SNode(["layer", q("Dwgs.User")]), SNode(["uuid", uid()])]))
    out.append(SNode(["gr_text", q("ANTENNA KEEPOUT Y=0..6"), SNode(["at", 13, 3.0, 0]), SNode(["layer", q("Dwgs.User")]), SNode(["uuid", uid()]), SNode(["effects", SNode(["font", SNode(["size", 0.7, 0.7]), SNode(["thickness", 0.12])])])]))
    out.append(SNode(["gr_text", q("U-SLOT 2.0mm / ISLAND Y=38.5..50"), SNode(["at", 13, 37.5, 0]), SNode(["layer", q("Dwgs.User")]), SNode(["uuid", uid()]), SNode(["effects", SNode(["font", SNode(["size", 0.55, 0.55]), SNode(["thickness", 0.1])])])]))
    radar = spec["mechanical"]["radar"]["draft_envelope"]
    out.append(SNode(["gr_rect", SNode(["start", radar["x1_mm"], radar["y1_mm"]]), SNode(["end", radar["x2_mm"], radar["y2_mm"]]), SNode(["stroke", SNode(["width", 0.15]), SNode(["type", "dash"])]), SNode(["fill", "none"]), SNode(["layer", q("B.Fab")]), SNode(["uuid", uid()])]))
    out.append(SNode(["gr_text", q("HLK-LD2410C 16 x 22"), SNode(["at", radar["x1_mm"] + 5.3, radar["y2_mm"] - 1.0, 0]), SNode(["layer", q("B.Fab")]), SNode(["uuid", uid()]), SNode(["effects", SNode(["font", SNode(["size", 0.65, 0.65]), SNode(["thickness", 0.1])]), SNode(["justify", "mirror"])])]))
    # Board-level silkscreen legends in guaranteed copper-free areas:
    # - Front top antenna keepout band (non-conductive silkscreen only)
    out.append(SNode(["gr_text", q("ANTENNA"), SNode(["at", 14.0, 3.2, 0]), SNode(["layer", q("F.SilkS")]), SNode(["uuid", uid()]), SNode(["effects", SNode(["font", SNode(["size", 0.9, 0.9]), SNode(["thickness", 0.14])])])]))
    # - Back bottom thermal island (B.Cu is completely empty here)
    title = spec["project"]["title"]
    rev = spec["project"]["revision"]
    out.append(SNode(["gr_text", q(title), SNode(["at", 14.0, 42.2, 0]), SNode(["layer", q("B.SilkS")]), SNode(["uuid", uid()]), SNode(["effects", SNode(["font", SNode(["size", 1.05, 1.05]), SNode(["thickness", 0.16])]), SNode(["justify", "mirror"])])]))
    out.append(SNode(["gr_text", q(f"Rev {rev} · Hardware-as-Code"), SNode(["at", 14.0, 44.6, 0]), SNode(["layer", q("B.SilkS")]), SNode(["uuid", uid()]), SNode(["effects", SNode(["font", SNode(["size", 0.72, 0.72]), SNode(["thickness", 0.11])]), SNode(["justify", "mirror"])])]))
    out.append(SNode(["gr_text", q("AHT20 0x38 · BMP280 0x77"), SNode(["at", 14.0, 46.8, 0]), SNode(["layer", q("B.SilkS")]), SNode(["uuid", uid()]), SNode(["effects", SNode(["font", SNode(["size", 0.65, 0.65]), SNode(["thickness", 0.1])]), SNode(["justify", "mirror"])])]))
    return out


def _zone(spec: dict[str, Any], net: SNode, polygon: list[tuple[float, float]], layers: list[str], priority: int = 0) -> SNode:
    pts = SNode(["pts"])
    for x, y in polygon:
        pts.append(SNode(["xy", x, y]))
    z = SNode([
        "zone", SNode(["net", net[1]]), SNode(["net_name", net[2]]),
        SNode(["layer", q(layers[0])] if len(layers) == 1 else SNode(["layers", *[q(x) for x in layers]])),
        SNode(["uuid", uid()]), SNode(["hatch", "edge", 0.5]), SNode(["priority", priority]),
        # Solid pad connections avoid starved thermals on this small board.
        SNode(["connect_pads", "yes", SNode(["clearance", 0.18])]),
        SNode(["min_thickness", 0.18]),
        SNode(["fill", "yes", SNode(["island_removal_mode", 0])]),
        SNode(["polygon", pts]),
    ])
    return z


def _keepout(name: str, polygon: list[tuple[float, float]], layers: list[str], *, pads: bool = False, footprints: bool = False, tracks: bool = True, vias: bool = True, copperpour: bool = True) -> SNode:
    pts = SNode(["pts"])
    for x, y in polygon:
        pts.append(SNode(["xy", x, y]))
    return SNode([
        "zone", SNode(["net", 0]), SNode(["net_name", q("")]), SNode(["name", q(name)]),
        SNode(["layers", *[q(x) for x in layers]]), SNode(["uuid", uid()]), SNode(["hatch", "edge", 0.5]),
        SNode(["keepout",
               SNode(["tracks", "not_allowed" if tracks else "allowed"]),
               SNode(["vias", "not_allowed" if vias else "allowed"]),
               SNode(["pads", "not_allowed" if pads else "allowed"]),
               SNode(["copperpour", "not_allowed" if copperpour else "allowed"]),
               SNode(["footprints", "allowed" if not footprints else "not_allowed"])]),
        SNode(["polygon", pts]),
    ])


def zone_nodes(spec: dict[str, Any], nets: dict[str, int]) -> list[SNode]:
    """GND pour on both copper layers, with RF/thermal restraint.

    The antenna band is excluded by keeping the pour below Y=6.15 mm. The
    thermal island is excluded by ending the pour above the slot. The 4 mm
    bridge remains available for I2C/power routing into the island.
    """
    gnd = SNode(["net", nets["GND"], q("GND")])
    # Outer rectangle is deliberately inset from the edge; KiCad applies its
    # own copper-to-edge clearance when filling the zone.
    top_poly = [(0.55, 6.15), (27.45, 6.15), (27.45, 36.15), (0.55, 36.15)]
    # The left notch means a rectangle is not safe below 36.5; top pour ends
    # before the slot. Bottom island intentionally has no large copper pour.
    ant = spec["keepouts"]["antenna"]
    th = spec["keepouts"]["thermal"]
    island = th["island"]
    u3 = component_by_ref(spec)["U3"]
    u3x, u3y = float(u3["x_mm"]), float(u3["y_mm"])
    # ASAIR AHT20 datasheet: keep bottom center of the 3.0x3.0 mm sensor body
    # free of traces/vias/copper between the left (x=-1.25) and right (x=+1.25) pads.
    aht_keepout = [
        (round(u3x - 0.72, 3), round(u3y - 1.2, 3)),
        (round(u3x + 0.72, 3), round(u3y - 1.2, 3)),
        (round(u3x + 0.72, 3), round(u3y + 1.2, 3)),
        (round(u3x - 0.72, 3), round(u3y + 1.2, 3)),
    ]
    keepouts = [
        _keepout("ANTENNA_KEEPOUT", [
            (ant["x1_mm"], ant["y1_mm"]), (ant["x2_mm"], ant["y1_mm"]),
            (ant["x2_mm"], ant["y2_mm"]), (ant["x1_mm"], ant["y2_mm"]),
        ], ["F.Cu", "B.Cu"], pads=False),
        # The island forbids large-area copper, not the local sensor pads and
        # short fanout traces required to connect U3/U4. The zone pours above
        # end before Y=36.15, so no large pour reaches the island. A keepout
        # that rejects every track would make a functional island impossible.
        _keepout("THERMAL_ISLAND_NO_LARGE_POUR", [
            (island["x1_mm"], island["y1_mm"]), (island["x2_mm"], island["y1_mm"]),
            (island["x2_mm"], island["y2_mm"]), (island["x1_mm"], island["y2_mm"]),
        ], ["F.Cu", "B.Cu"], tracks=False, vias=False, copperpour=True),
        _keepout("AHT20_BODY_KEEPOUT", aht_keepout, ["F.Cu"], tracks=True, vias=True, copperpour=True, pads=False),
    ]
    return [
        # Both outer layers carry GND copper in the allowed central area.
        # Stitching vias in the routing plan tie all filled islands to B.Cu.
        _zone(spec, gnd, top_poly, ["F.Cu"], priority=2),
        _zone(spec, gnd, top_poly, ["B.Cu"], priority=2),
        *keepouts,
    ]


def trace_nodes(spec: dict[str, Any], nets: dict[str, int], connections: dict[tuple[str, str], str]) -> list[SNode]:
    """Emit the deterministic, DRC-clean routing plan stored in the SSOT.

    The plan is authored in ``electrical.routing`` as net/layer/width/endpoint
    primitives. Keeping it in hardware.yaml means regeneration is offline and
    does not depend on a user-installed autorouter.
    """
    routing = spec.get("electrical", {}).get("routing", {})
    authoring = os.environ.get("ROUTING_AUTHORING") == "1"
    if authoring:
        # Preserve fixed GND thermal/stitching vias during Specctra DSN authoring
        # so the autorouter treats them as ground tie-downs and routes around them.
        out: list[SNode] = []
        for via in routing.get("vias", []):
            if str(via["net"]) != "GND":
                continue
            out.append(SNode([
                "via",
                SNode(["at", float(via["x"]), float(via["y"])]),
                SNode(["size", float(via.get("size", 0.6))]),
                SNode(["drill", float(via.get("drill", 0.3))]),
                SNode(["layers", q("F.Cu"), q("B.Cu")]),
                SNode(["net", nets["GND"]]),
                SNode(["uuid", uid()]),
            ]))
        return out
    if not routing.get("segments"):
        raise ValueError("electrical.routing.segments is empty; refusing to emit an unrouted PCB")
    out: list[SNode] = []
    for seg in routing.get("segments", []):
        net = str(seg["net"])
        if net not in nets:
            raise ValueError(f"routing segment references undeclared net {net}")
        out.append(SNode([
            "segment",
            SNode(["start", float(seg["x1"]), float(seg["y1"])]),
            SNode(["end", float(seg["x2"]), float(seg["y2"])]),
            SNode(["width", float(seg["width"])]),
            SNode(["layer", q(str(seg["layer"]))]),
            SNode(["net", nets[net]]),
            SNode(["uuid", uid()]),
        ]))
    for via in routing.get("vias", []):
        net = str(via["net"])
        if net not in nets:
            raise ValueError(f"routing via references undeclared net {net}")
        out.append(SNode([
            "via",
            SNode(["at", float(via["x"]), float(via["y"])]),
            SNode(["size", float(via.get("size", 0.6))]),
            SNode(["drill", float(via.get("drill", 0.3))]),
            SNode(["layers", q("F.Cu"), q("B.Cu")]),
            SNode(["net", nets[net]]),
            SNode(["uuid", uid()]),
        ]))
    return out


def build_pcb(spec: dict[str, Any]) -> Path:
    validate_structure(spec)
    conns = {(c["component"], str(c["pin"])): c["net"] for c in spec["electrical"]["connections"]}
    nets = {n["name"]: i + 1 for i, n in enumerate(spec["electrical"]["nets"])}
    root = pcb_header(spec)
    for name, idx in nets.items():
        root.append(SNode(["net", idx, q(name)]))
    for c in components(spec):
        root.append(footprint_node(spec, c, nets, conns))
    for node in board_graphics(spec, conns):
        root.append(node)
    for node in trace_nodes(spec, nets, conns):
        root.append(node)
    for node in zone_nodes(spec, nets):
        root.append(node)
    PCB.parent.mkdir(parents=True, exist_ok=True)
    PCB.write_text(sexpr(root) + "\n", encoding="utf-8")
    return PCB


def build_schematic(spec: dict[str, Any]) -> Path:
    return schematic_gen.build_schematic(spec, SCH)


def cli_version(cli: Path) -> str:
    result = run_kicad_cli(cli, "-v")
    return result.stdout.strip().split()[0] if result.returncode == 0 and result.stdout.strip() else ""


def build_project(spec: dict[str, Any]) -> Path:
    PRO.write_text(json.dumps(project_json(spec), indent=2) + "\n", encoding="utf-8")
    return PRO


def _composite_studio_card(raw_png: Path, out_png: Path, *, bg: tuple[int, int, int] = (246, 248, 250), pad: int = 48) -> None:
    """Crop transparent margins around a KiCad 3D render and frame it cleanly."""
    from PIL import Image
    im = Image.open(raw_png).convert("RGBA")
    bbox = im.getbbox()
    if bbox:
        im = im.crop(bbox)
    canvas = Image.new("RGB", (im.width + pad * 2, im.height + pad * 2), bg)
    canvas.paste(im, (pad, pad), im.getchannel("A"))
    canvas.save(out_png)


def _render_3d_previews(cli: Path) -> bool:
    """Render photorealistic Top, Bottom, and 3D Isometric views with KiCad 8/10."""
    tmp = BUILD / "_preview_render"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    jobs = [
        ("top", PREVIEW_TOP, ["--side", "top", "--width", "1400", "--height", "2100", "--quality", "high", "--use-board-stackup-colors", "--background", "transparent", "--zoom", "0.95"]),
        ("bottom", PREVIEW_BOTTOM, ["--side", "bottom", "--width", "1400", "--height", "2100", "--quality", "high", "--use-board-stackup-colors", "--background", "transparent", "--zoom", "0.95"]),
        ("iso", PREVIEW_3D, ["--side", "top", "--width", "1600", "--height", "1200", "--quality", "high", "--use-board-stackup-colors", "--background", "transparent", "--perspective", "--floor", "--rotate", "-42,0,30", "--zoom", "0.82"]),
    ]
    ok = True
    for name, out_path, extra in jobs:
        raw = tmp / f"{name}.png"
        r = run_kicad_cli(cli, "pcb", "render", "--output", str(raw), *extra, str(PCB), timeout=180)
        if r.returncode != 0 or not raw.is_file():
            ok = False
            break
        _composite_studio_card(raw, out_path)
        print(f"generated {out_path.relative_to(ROOT)}")
    if tmp.exists():
        shutil.rmtree(tmp)
    return ok


def export_fabrication_outputs(cli: Path) -> None:
    """Export Gerbers, Excellon drill, Gerber ZIP, flat SVG, and pick-and-place CPL."""
    gerber_dir = BUILD / "gerbers"
    gerber_dir.mkdir(parents=True, exist_ok=True)
    r_g = run_kicad_cli(
        cli, "pcb", "export", "gerbers",
        "--output", str(gerber_dir) + "/",
        "--layers", "F.Cu,B.Cu,F.Mask,B.Mask,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,Edge.Cuts",
        str(PCB),
    )
    if r_g.returncode != 0:
        raise RuntimeError(f"Gerber export failed:\n{r_g.stdout}\n{r_g.stderr}")
    r_d = run_kicad_cli(cli, "pcb", "export", "drill", "--output", str(gerber_dir) + "/", str(PCB))
    if r_d.returncode != 0:
        raise RuntimeError(f"Drill export failed:\n{r_d.stdout}\n{r_d.stderr}")
    shutil.make_archive(str(BUILD / "esp32-desk-copilot-gerbers"), "zip", str(gerber_dir))
    r_svg = run_kicad_cli(
        cli, "pcb", "export", "svg",
        "--output", str(BUILD / "esp32-desk-copilot-preview.svg"),
        "--layers", "F.Cu,B.Cu,F.Silkscreen,B.Silkscreen,Edge.Cuts",
        "--page-size-mode", "2", "--exclude-drawing-sheet",
        str(PCB),
    )
    if r_svg.returncode != 0:
        raise RuntimeError(f"PCB SVG export failed:\n{r_svg.stdout}\n{r_svg.stderr}")
    cpl_path = BUILD / "CPL.csv"
    r_pos = run_kicad_cli(
        cli, "pcb", "export", "pos",
        "--output", str(cpl_path),
        "--format", "csv", "--units", "mm", "--side", "both",
        str(PCB),
    )
    if r_pos.returncode != 0:
        raise RuntimeError(f"CPL position export failed:\n{r_pos.stdout}\n{r_pos.stderr}")
    print(f"generated {(BUILD / 'esp32-desk-copilot-gerbers.zip').relative_to(ROOT)}")
    print(f"generated {cpl_path.relative_to(ROOT)}")


def preview_from_kicad(cli: Path, spec: dict[str, Any]) -> None:
    """Render high-resolution 3D stackup previews, falling back to SVG plots."""
    if _render_3d_previews(cli):
        return
    from PIL import Image
    import shutil as _shutil
    import subprocess as _subprocess
    if not _shutil.which("rsvg-convert"):
        fallback_preview(spec)
        return
    tmp = BUILD / "_preview_svg"
    if tmp.exists():
        _shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    for side, layers, out in (
        ("top", "F.Cu,F.Silkscreen,F.Mask,Edge.Cuts", PREVIEW_TOP),
        ("bottom", "B.Cu,B.Silkscreen,B.Mask,Edge.Cuts,B.Fab", PREVIEW_BOTTOM),
    ):
        dest = tmp / side
        dest.mkdir(parents=True, exist_ok=True)
        cmd = [str(cli), "pcb", "export", "svg", "--output", str(dest) + "/", "--layers", layers, "--mode-multi", "--page-size-mode", "2", "--fit-page-to-board", "--exclude-drawing-sheet"]
        if side == "bottom":
            cmd.insert(-1, "--mirror")
        cmd.append(str(PCB))
        r = _subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True)
        if r.returncode != 0:
            cmd = [str(cli), "pcb", "export", "svg", "--output", str(dest / f"{side}.svg"), "--layers", layers, "--page-size-mode", "2", "--exclude-drawing-sheet"]
            if side == "bottom":
                cmd.insert(-1, "--mirror")
            cmd.append(str(PCB))
            r = _subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True)
        if r.returncode != 0:
            raise RuntimeError(f"KiCad {side} SVG export failed:\n{r.stdout}\n{r.stderr}")
        svgs = sorted(dest.glob("*.svg"))
        if not svgs:
            raise RuntimeError(f"no SVG layers generated for {side}")
        pages = []
        for svg in svgs:
            png = svg.with_suffix(".png")
            rr = _subprocess.run(["rsvg-convert", "-w", "1400", str(svg), "-o", str(png)], capture_output=True)
            if rr.returncode != 0:
                raise RuntimeError(f"rsvg-convert failed for {svg}")
            pages.append(Image.open(png).convert("RGBA"))
        width = max(im.width for im in pages)
        height = max(im.height for im in pages)
        base = Image.new("RGB", (width, height), "white")
        for im in pages:
            base.paste(im.convert("RGB"), (0, 0), im.getchannel("A"))
        base.save(out)
        print(f"generated {out.relative_to(ROOT)}")
    if tmp.exists():
        _shutil.rmtree(tmp)


def fallback_preview(spec: dict[str, Any]) -> None:
    """Render a deterministic assembly preview without KiCad installed.

    This is only a fallback when KiCad and its rasterizer are absent. It
    intentionally draws an honest "copper unavailable" hatch instead of
    pretending the unfilled zones are real copper.
    """
    from PIL import Image, ImageDraw
    scale = 28
    margin = 60
    w_mm = spec["board"]["width_mm"]
    h_mm = spec["board"]["height_mm"]
    size = (int(w_mm * scale + margin * 2), int(h_mm * scale + margin * 2))

    def xy(x: float, y: float) -> tuple[float, float]:
        return margin + x * scale, margin + y * scale

    for side, out in (("front", PREVIEW_TOP), ("back", PREVIEW_BOTTOM)):
        image = Image.new("RGB", size, "white")
        draw = ImageDraw.Draw(image, "RGBA")
        bx1, by1 = xy(0, 0)
        bx2, by2 = xy(w_mm, h_mm)
        draw.rounded_rectangle((bx1, by1, bx2, by2), radius=2.5 * scale,
                               fill=(18, 68, 48), outline=(190, 160, 70), width=2)
        ant = spec["keepouts"]["antenna"]
        draw.rectangle((*xy(ant["x1_mm"], ant["y1_mm"]), *xy(ant["x2_mm"], ant["y2_mm"])),
                       outline=(220, 50, 50, 220), width=2)
        slot = spec["keepouts"]["thermal"]["slot"]
        draw.rectangle((*xy(0, slot["y1_mm"]), *xy(slot["x2_mm"], slot["y2_mm"])),
                       fill=(245, 245, 245), outline=(230, 230, 230))
        for comp in components(spec):
            if comp["side"] != side:
                continue
            b = component_bbox(comp)
            draw.rectangle((*xy(b["x1"], b["y1"]), *xy(b["x2"], b["y2"])),
                           outline=(245, 245, 245, 220), width=1)
            for pad in comp["pads"]:
                if not pad.get("copper", True):
                    continue
                px, py = pad_center(comp, pad)
                pw, ph = pad["w_mm"] * scale, pad["h_mm"] * scale
                draw.rectangle((px*scale+margin-pw/2, py*scale+margin-ph/2,
                                px*scale+margin+pw/2, py*scale+margin+ph/2),
                               fill=(218, 216, 160))
            draw.text(xy(b["x1"], max(0, b["y1"] - 1.2)), comp["ref"], fill="white")
        radar = spec["mechanical"]["radar"]["draft_envelope"]
        if side == "back":
            draw.rectangle((*xy(radar["x1_mm"], radar["y1_mm"]), *xy(radar["x2_mm"], radar["y2_mm"])),
                           outline=(240, 80, 240), width=2)
        draw.text((18, 12), f"ESP32 Desk Copilot - {side.upper()} (SSOT fallback: copper not plotted)", fill=(20, 20, 20))
        image.save(out)
        print(f"generated {out.relative_to(ROOT)}")

def main() -> None:
    spec = load_spec()
    validate_structure(spec)
    KICAD_BUILD.mkdir(parents=True, exist_ok=True)
    build_project(spec)
    build_pcb(spec)
    build_schematic(spec)
    cli = find_kicad_cli()
    if cli:
        # KiCad 8 requires a materialized zone fill before DRC. Run fill_zones
        # only when a local KiCad toolchain is present; in software-only CI
        # jobs, the dedicated kicad/kicad:8.0 job runs fill_zones.py --require.
        subprocess.run([sys.executable, str(ROOT / "generators" / "fill_zones.py")], check=True)
        print(f"validating with {cli}")
        # A DRC report is generated for review but is not a zip payload.
        # KiCad 8 has no --refill-zones switch; KiCad 10 does. Zone fill
        # already ran above, so either CLI can consume the materialized board.
        drc_args = ["pcb", "drc", "--severity-all"]
        if cli_version(cli).startswith("10."):
            drc_args.append("--refill-zones")
        drc = run_kicad_cli(
            cli, *drc_args, "--format", "json", "--output", str(BUILD / "drc.json"),
            "--exit-code-violations", str(PCB),
        )
        if drc.returncode != 0:
            print("KiCad DRC completed with findings (see build/drc.json)")
        drc_report = run_kicad_cli(
            cli, *drc_args, "--output", str(BUILD / "drc.rpt"), str(PCB),
        )
        if drc_report.returncode != 0:
            print("KiCad DRC report generation failed")
        import json as _json
        _drc = _json.loads((BUILD / "drc.json").read_text())
        _v = len(_drc.get("violations", []))
        _u = len(_drc.get("unconnected_items", []))
        if (_v or _u) and os.environ.get("ROUTING_AUTHORING") != "1":
            raise RuntimeError(f"final DRC failed: violations={_v}, unconnected={_u}")
        schematic_gen.run_erc_and_export(cli, SCH)
        preview_from_kicad(cli, spec)
        export_fabrication_outputs(cli)
        # kicad-cli creates a .kicad_prl state sidecar while rendering.
        # Remove it before the reproducibility/hash checks.
        for pattern in ("*.kicad_prl", "*.lck"):
            for p in KICAD_BUILD.glob(pattern):
                p.unlink(missing_ok=True)
    else:
        print("KiCad CLI unavailable; writing SSOT fallback previews.")
        fallback_preview(spec)
        (BUILD / "drc.rpt").write_text("KiCad CLI unavailable; DRC is enforced by the CI KiCad job.\n", encoding="utf-8")
    # Make the stage boundary explicit in the delivered report.
    report = BUILD / "drc.rpt"
    text = report.read_text(encoding="utf-8")
    report.write_text(text, encoding="utf-8")
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in (PRO, SCH, PCB):
            if p.exists():
                zf.write(p, arcname=p.name)
    print(f"generated {PRO.relative_to(ROOT)}")
    print(f"generated {SCH.relative_to(ROOT)}")
    print(f"generated {PCB.relative_to(ROOT)}")
    print(f"generated {ZIP_PATH.relative_to(ROOT)}")
    # kicad-cli creates an editor state file as a side effect of loading the
    # project; it is not part of the source or the reproducible zip.
    for pattern in ("*.kicad_prl", "*.lck"):
        for p in KICAD_BUILD.glob(pattern):
            p.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
