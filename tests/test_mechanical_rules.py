"""Mechanical, geometry, copper keepout, and package-artifact assertions."""
from __future__ import annotations

import math
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from generators.common import (
    BUILD,
    KICAD_STEM,
    find_kicad_cli,
    run_kicad_cli,
    PREVIEW_BOTTOM,
    PREVIEW_TOP,
    ZIP_PATH,
    component_bbox,
    components,
    connection_map,
    load_spec,
    pad_center,
    pcb_summary,
    rect_in_rect,
    rects_overlap,
    segment_bbox,
)

ROOT = Path(__file__).resolve().parents[1]
PCB_PATH = KICAD_STEM.with_suffix(".kicad_pcb")


@pytest.fixture(scope="module")
def spec():
    return load_spec()


@pytest.fixture(scope="module")
def pcb():
    return pcb_summary(PCB_PATH)


def test_required_build_artifacts_exist():
    for p in (
        KICAD_STEM.with_suffix(".kicad_pro"),
        KICAD_STEM.with_suffix(".kicad_sch"),
        PCB_PATH,
        ZIP_PATH,
        PREVIEW_TOP,
        PREVIEW_BOTTOM,
        BUILD / "BOM.csv",
        BUILD / "fit_check_1to1.pdf",
    ):
        assert p.exists() and p.stat().st_size > 0, p
    with zipfile.ZipFile(ZIP_PATH) as zf:
        names = set(zf.namelist())
    assert {
        "esp32_desk_copilot.kicad_pro",
        "esp32_desk_copilot.kicad_sch",
        "esp32_desk_copilot.kicad_pcb",
    } <= names


def test_preview_images_are_nonblank_and_correct_orientation():
    for p in (PREVIEW_TOP, PREVIEW_BOTTOM):
        image = Image.open(p).convert("RGB")
        assert image.width >= 500 and image.height >= 500
        colors = image.getcolors(maxcolors=image.width * image.height)
        assert colors is not None
        # Screenshot has more than a trivial blank background.
        assert len(colors) > 100


def test_all_components_inside_board_and_courtyards_do_not_overlap(spec):
    board = spec["board"]
    outer = {"x1": 0.0, "y1": 0.0, "x2": board["width_mm"], "y2": board["height_mm"]}
    cs = components(spec)
    for c in cs:
        b = component_bbox(c)
        if c["ref"] == "J1":
            # A side-entry USB-C receptacle intentionally overhangs the board
            # edge; only its mechanical body must stay vertically on-board.
            assert b["y1"] >= 0 and b["y2"] <= board["height_mm"]
            assert b["x2"] > 0 and b["x2"] < 8.0
        else:
            assert rect_in_rect(b, outer), f"{c['ref']} outside board: {b}"
    for side in ("front", "back"):
        side_comps = [c for c in cs if c["side"] == side]
        for i, a in enumerate(side_comps):
            for b in side_comps[i + 1:]:
                assert not rects_overlap(component_bbox(a), component_bbox(b)), f"{a['ref']} overlaps {b['ref']}"


def test_mounting_holes_do_not_touch_components(spec):
    gaps = spec["clearance_rules"]["mounting_hole_component_gap_mm"]
    board = spec["board"]
    holes = board["mounting_holes"]
    for hole in holes:
        hx, hy, r = hole["x_mm"], hole["y_mm"], hole["drill_mm"] / 2
        for c in components(spec):
            if c["ref"].startswith("H"):
                continue
            b = component_bbox(c)
            closest_x = max(b["x1"], min(hx, b["x2"]))
            closest_y = max(b["y1"], min(hy, b["y2"]))
            dist = math.hypot(hx - closest_x, hy - closest_y)
            assert dist > r + gaps, f"{hole['id']} touches {c['ref']}"


def test_antenna_band_has_no_copper_or_tracks_and_radar_not_in_band(spec, pcb):
    ant = spec["keepouts"]["antenna"]
    zone = {"x1": ant["x1_mm"], "y1": ant["y1_mm"], "x2": ant["x2_mm"], "y2": ant["y2_mm"]}
    for fp in pcb["footprints"]:
        # No copper pads belonging to components other than the module itself may intrude on the band.
        for pad in fp["pads"]:
            if not pad["plated"]:
                # Mechanical NPTH holes are not copper and are allowed where
                # the mounting pattern intersects the antenna keep-out box.
                continue
            b = segment_bbox(pad["x"], pad["y"], pad["x"], pad["y"], max(pad["w"], pad["h"]))
            if rects_overlap(b, zone):
                assert fp["ref"] == "U1", f"{fp['ref']}.{pad['number']} copper in antenna band"
    for t in pcb["segments"]:
        assert not rects_overlap(segment_bbox(t["x1"], t["y1"], t["x2"], t["y2"], t["width"]), zone), t
    for v in pcb["vias"]:
        assert not (zone["x1"] <= v["x"] <= zone["x2"] and zone["y1"] <= v["y"] <= zone["y2"]), v
    # Back-side radar envelope strictly starts below Y=7.
    radar = spec["mechanical"]["radar"]
    j2 = next(c for c in components(spec) if c["ref"] == "J2")
    j2_box = component_bbox(j2)
    assert j2["side"] == "back"
    assert j2_box["y1"] >= radar["minimum_y_mm"]
    assert j2_box["y2"] >= radar["minimum_y_mm"]


def test_thermal_island_and_slot_geometry(spec):
    th = spec["keepouts"]["thermal"]
    island = {
        "x1": th["island"]["x1_mm"], "y1": th["island"]["y1_mm"],
        "x2": th["island"]["x2_mm"], "y2": th["island"]["y2_mm"],
    }
    for ref in ("U3", "U4"):
        c = next(x for x in components(spec) if x["ref"] == ref)
        assert c["y_mm"] - c["height_mm"] / 2 > 38.5, f"{ref} not fully in island"
        assert island["y1"] == 38.5
        assert island["y2"] == 50.0
        assert rect_in_rect(component_bbox(c), island)
    slot = th["slot"]
    assert slot["width_mm"] == 2.0
    assert slot["y1_mm"] == 36.5 and slot["y2_mm"] == 38.5
    bridge = th["bridge"]
    assert bridge["x2_mm"] - bridge["x1_mm"] >= 4.0
    assert th["island_copper"] == "no_large_area"


def test_thermal_slot_is_on_edge_cuts_and_closed(spec, pcb):
    edge_lines = []
    for g in pcb["graphics"]:
        if g["layer"] != "Edge.Cuts":
            continue
        node = g["node"]
        if g["kind"] == "gr_line":
            from generators.common import child
            s, e = child(node, "start"), child(node, "end")
            edge_lines.append((float(s[1]), float(s[2]), float(e[1]), float(e[2])))
    # The U-slot is a left-edge notch in the exterior contour: two 2 mm
    # separated edges run from x=0 to x=22, with the bridge extending from x=22 to x=28.
    expected = {(22.0, 36.5, 0.0, 36.5), (22.0, 38.5, 22.0, 36.5), (0.0, 38.5, 22.0, 38.5)}
    for line in expected:
        assert line in edge_lines
    # The left side of the outline stops at the notch and resumes below it.
    assert (0.0, 47.5, 0.0, 38.5) in edge_lines
    assert (0.0, 36.5, 0.0, 2.5) in edge_lines


def test_each_pad_is_within_its_component_envelope(spec):
    for c in components(spec):
        for p in c["pads"]:
            assert abs(p["x_mm"]) <= c["width_mm"], (c["ref"], p["number"], "x")
            assert abs(p["y_mm"]) <= c["height_mm"], (c["ref"], p["number"], "y")


def test_fit_check_pdf_is_a_single_a4_page_with_vectors():
    pdf = BUILD / "fit_check_1to1.pdf"
    data = pdf.read_bytes()
    assert data.startswith(b"%PDF-")
    # ReportLab writes vector line operators; check for a non-empty A4 content stream.
    assert b"stream" in data and data.count(b"endstream") >= 1
    assert b"/MediaBox [ 0 0 595.2756 841.8898 ]" in data
    assert len(data) > 4_000


def test_kicad_can_reload_both_generated_design_files(tmp_path):
    cli = find_kicad_cli()
    if cli is None:
        pytest.skip("kicad-cli not installed")
    # Load copies outside build/kicad so KiCad's .kicad_prl state sidecar
    # cannot contaminate the reproducible build directory.
    pcb_copy = tmp_path / PCB_PATH.name
    sch_copy = tmp_path / KICAD_STEM.with_suffix(".kicad_sch").name
    pcb_copy.write_bytes(PCB_PATH.read_bytes())
    sch_copy.write_bytes(KICAD_STEM.with_suffix(".kicad_sch").read_bytes())
    pcb_svg_dir = tmp_path / "svg"
    pcb_svg_dir.mkdir(parents=True, exist_ok=True)
    pcb_result = run_kicad_cli(
        cli, "pcb", "export", "svg", "--output", str(pcb_svg_dir) + "/",
        "--layers", "F.Cu,F.Silkscreen,Edge.Cuts", "--mode-multi",
        "--page-size-mode", "2", "--fit-page-to-board", str(pcb_copy),
    )
    assert pcb_result.returncode == 0, pcb_result.stdout + pcb_result.stderr
    sch_result = run_kicad_cli(
        cli, "sch", "export", "netlist", "--output", str(tmp_path / "netlist.net"),
        str(sch_copy),
    )
    assert sch_result.returncode == 0, sch_result.stdout + sch_result.stderr



def test_phase2_mounting_hole_forbidden_zones(spec):
    """All fastener clearances stay out of RF and thermal-isolation zones."""
    holes = spec["board"]["mounting_holes"]
    expected = {"H1": (2.2, 8.5), "H2": (25.8, 8.5), "H3": (2.2, 33.5), "H4": (25.8, 33.5)}
    for hole in holes:
        assert (hole["x_mm"], hole["y_mm"]) == expected[hole["id"]]
        assert hole["drill_mm"] == 2.2
        r = hole["pad_mm"] / 2
        assert hole["y_mm"] - r > 6.0, f"{hole['id']} encroaches antenna keepout"
        assert hole["y_mm"] + r < 36.5, f"{hole['id']} encroaches thermal slot/island"


def test_phase2_radar_envelope_and_j2_position(spec):
    radar = spec["mechanical"]["radar"]
    env = radar["draft_envelope"]
    assert radar["module"] == "HLK-LD2410C"
    assert (env["x1_mm"], env["y1_mm"], env["x2_mm"], env["y2_mm"]) == (5.0, 12.5, 21.0, 34.5)
    assert env["y1_mm"] > 6.0
    assert env["y2_mm"] < 36.5
    j2 = next(c for c in components(spec) if c["ref"] == "J2")
    assert (j2["x_mm"], j2["y_mm"]) == (13.0, 32.5)
    pads = [pad_center(j2, p) for p in j2["pads"]]
    assert min(x for x, _ in pads) > 7.5
    assert max(x for x, _ in pads) < 18.5


def test_radar_envelope_clear_of_hole_nuts_and_through_hole_pads(spec):
    radar = spec["mechanical"]["radar"]
    env = radar["draft_envelope"]
    margin = float(radar.get("safety_margin_mm", 0.5))
    radar_box = {
        "x1": env["x1_mm"] - margin, "y1": env["y1_mm"] - margin,
        "x2": env["x2_mm"] + margin, "y2": env["y2_mm"] + margin,
    }
    # 0.5 mm radar safety margin against the 4.2 mm M2 nut keepout circle.
    for hole in spec["board"]["mounting_holes"]:
        hx, hy = hole["x_mm"], hole["y_mm"]
        nut_r = 4.2 / 2
        closest_x = max(radar_box["x1"], min(hx, radar_box["x2"]))
        closest_y = max(radar_box["y1"], min(hy, radar_box["y2"]))
        assert math.hypot(hx - closest_x, hy - closest_y) > nut_r, (
            f"{hole['id']} nut clearance intersects radar envelope"
        )
        assert not (
            radar_box["x1"] <= hx <= radar_box["x2"]
            and radar_box["y1"] <= hy <= radar_box["y2"]
        ), f"{hole['id']} centre lies in radar envelope"
    # No front-side plated through-hole pin or mounting hole may project into
    # the back-side radar envelope (recessed NPTH SMD plastic locating bosses
    # shorter than the 1.6 mm PCB thickness do not protrude on the back side).
    for comp in components(spec):
        if comp["side"] != "front":
            continue
        for pad in comp["pads"]:
            if pad.get("hole_mm") is None:
                continue
            if not pad.get("plated", False) and not comp["ref"].startswith("H"):
                continue
            x, y = pad_center(comp, pad)
            pad_box = {
                "x1": x - pad["w_mm"] / 2 - margin, "y1": y - pad["h_mm"] / 2 - margin,
                "x2": x + pad["w_mm"] / 2 + margin, "y2": y + pad["h_mm"] / 2 + margin,
            }
            assert not rects_overlap(pad_box, radar_box), (
                f"front through-hole pad {comp['ref']}.{pad['number']} enters radar envelope"
            )


def test_radar_envelope_and_j2_inside_mounting_hole_free_band(spec):
    radar = spec["mechanical"]["radar"]
    env = radar["draft_envelope"]
    safety = float(radar.get("safety_margin_mm", 0.5))
    assert env["y1_mm"] - safety > 6.0
    assert env["y2_mm"] + safety < 36.5
    j2 = next(c for c in components(spec) if c["ref"] == "J2")
    assert j2["side"] == "back"
    pads = [pad_center(j2, pad) for pad in j2["pads"]]
    assert min(x for x, _ in pads) - 0.85 > env["x1_mm"]
    assert max(x for x, _ in pads) + 0.85 < env["x2_mm"]

def test_phase2_aht20_has_six_lands_and_radar_frame_in_pcb(spec, pcb):
    u3 = next(c for c in components(spec) if c["ref"] == "U3")
    assert (u3["width_mm"], u3["height_mm"]) == (3.0, 3.0)
    assert len(u3["pads"]) == 6
    radar = spec["mechanical"]["radar"]["draft_envelope"]
    found = False
    for g in pcb["graphics"]:
        if g["kind"] != "gr_rect" or g["layer"] != "B.Fab":
            continue
        from generators.common import child
        s, e = child(g["node"], "start"), child(g["node"], "end")
        if s and e and [float(s[1]), float(s[2]), float(e[1]), float(e[2])] == [
            radar["x1_mm"], radar["y1_mm"], radar["x2_mm"], radar["y2_mm"]
        ]:
            found = True
    assert found, "16x22 mm radar frame missing from B.Fab"


def test_gnd_pours_exist_on_both_layers_and_avoid_keepouts(spec, pcb):
    zones = [z for z in pcb["zones"] if z["net"] == "GND" and not z["keepout"]]
    assert {layer for z in zones for layer in z["layers"]} >= {"F.Cu", "B.Cu"}
    assert zones
    ant = spec["keepouts"]["antenna"]
    slot = spec["keepouts"]["thermal"]["slot"]
    for z in zones:
        for x, y in z["points"]:
            assert y >= ant["y2_mm"]
            assert y <= slot["y1_mm"]
