"""Graphical schematic, KiCad ERC, netlist zero-drift, and fabrication export tests."""
from __future__ import annotations

import csv
import json
import shutil
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from generators.common import (
    BUILD,
    KICAD_STEM,
    PREVIEW_3D,
    child,
    children,
    components,
    find_kicad_cli,
    get_property,
    kicad_connection_map,
    load_spec,
    parse_sexpr,
    pcb_summary,
    run_kicad_cli,
)

SCH_PATH = KICAD_STEM.with_suffix(".kicad_sch")
PRO_PATH = KICAD_STEM.with_suffix(".kicad_pro")
PCB_PATH = KICAD_STEM.with_suffix(".kicad_pcb")


@pytest.fixture(scope="module")
def spec():
    return load_spec()


def test_schematic_has_embedded_symbols_and_all_ssot_components(spec):
    assert SCH_PATH.exists() and SCH_PATH.stat().st_size > 10_000
    root = parse_sexpr(SCH_PATH.read_text(encoding="utf-8"))
    assert root[0] == "kicad_sch"

    lib = child(root, "lib_symbols")
    assert lib is not None and len(children(lib, "symbol")) >= 15

    sch_comps: dict[str, tuple[str, str]] = {}
    for sym in children(root, "symbol"):
        ref = get_property(sym, "Reference") or ""
        if ref.startswith("#"):
            continue
        val = get_property(sym, "Value") or ""
        fp = get_property(sym, "Footprint") or ""
        sch_comps[ref] = (val, fp)

    expected = {c["ref"]: (c["value"], c["footprint"]) for c in components(spec)}
    assert sch_comps == expected, f"Schematic component mismatch: {set(sch_comps.items()) ^ set(expected.items())}"
    assert len(children(root, "wire")) >= 80
    assert len(children(root, "no_connect")) >= 8


def test_kicad_erc_is_strictly_clean(tmp_path):
    cli = find_kicad_cli()
    if cli is None:
        pytest.skip("kicad-cli not installed")
    sch_copy = tmp_path / SCH_PATH.name
    pro_copy = tmp_path / PRO_PATH.name
    shutil.copy2(SCH_PATH, sch_copy)
    shutil.copy2(PRO_PATH, pro_copy)
    erc_json = tmp_path / "erc.json"
    result = run_kicad_cli(
        cli, "sch", "erc", "--severity-all", "--format", "json",
        "--output", str(erc_json), "--exit-code-violations", str(sch_copy),
    )
    assert result.returncode == 0, f"KiCad ERC failed:\n{result.stdout}\n{result.stderr}"
    report = json.loads(erc_json.read_text(encoding="utf-8"))
    violations = [v for sheet in report.get("sheets", []) for v in sheet.get("violations", [])]
    assert violations == [], f"Unexpected ERC findings: {violations}"


def test_schematic_netlist_matches_ssot_and_pcb_zero_drift(spec, tmp_path):
    cli = find_kicad_cli()
    if cli is None:
        pytest.skip("kicad-cli not installed")
    sch_copy = tmp_path / SCH_PATH.name
    pro_copy = tmp_path / PRO_PATH.name
    shutil.copy2(SCH_PATH, sch_copy)
    shutil.copy2(PRO_PATH, pro_copy)
    net_path = tmp_path / "esp32_desk_copilot.net"
    result = run_kicad_cli(cli, "sch", "export", "netlist", "--output", str(net_path), str(sch_copy))
    assert result.returncode == 0, result.stdout + result.stderr

    root = parse_sexpr(net_path.read_text(encoding="utf-8"))
    nets_node = child(root, "nets")
    assert nets_node is not None

    sch_conns: dict[tuple[str, str], str] = {}
    sch_unconnected: set[tuple[str, str]] = set()
    for net in children(nets_node, "net"):
        net_name = str(child(net, "name")[1]).lstrip("/")
        for nd in children(net, "node"):
            ref = str(child(nd, "ref")[1])
            pin = str(child(nd, "pin")[1])
            if ref.startswith("#"):
                continue
            if net_name.startswith("unconnected-"):
                sch_unconnected.add((ref, pin))
            else:
                sch_conns[(ref, pin)] = net_name

    # 1. Schematic <-> SSOT exact match on all active nets (collapsing multi-pad thermal/shield pins)
    kconns = kicad_connection_map(spec)
    ssot_active = {k: v for k, v in kconns.items() if not v.startswith("NC_")}
    ssot_nc = {k for k, v in kconns.items() if v.startswith("NC_")}
    assert sch_conns == ssot_active, (
        f"Schematic vs SSOT netlist drift: {set(sch_conns.items()) ^ set(ssot_active.items())}"
    )
    assert ssot_nc <= sch_unconnected, f"SSOT NC pins must be unconnected in schematic: {ssot_nc - sch_unconnected}"

    # 2. Schematic <-> PCB exact match on all active nets
    pcb = pcb_summary(PCB_PATH)
    pcb_active: dict[tuple[str, str], str] = {}
    for fp in pcb["footprints"]:
        ref = fp["ref"]
        for pad in fp["pads"]:
            net_name = pad["net"]
            if net_name and not net_name.startswith("NC_"):
                pcb_active[(ref, str(pad["number"]))] = net_name
    assert sch_conns == pcb_active, (
        f"Schematic vs PCB netlist drift: {set(sch_conns.items()) ^ set(pcb_active.items())}"
    )


def test_schematic_and_fabrication_exports_exist():
    cli = find_kicad_cli()
    if cli is None:
        pytest.skip("kicad-cli not installed")
    for p in (BUILD / "schematic.svg", BUILD / "schematic.pdf", BUILD / "schematic.png", PREVIEW_3D):
        assert p.exists() and p.stat().st_size > 10_000, p
    for img_path in (BUILD / "schematic.png", PREVIEW_3D):
        im = Image.open(img_path).convert("RGB")
        assert im.width >= 800 and im.height >= 600

    gerber_zip = BUILD / "esp32-desk-copilot-gerbers.zip"
    assert gerber_zip.exists() and gerber_zip.stat().st_size > 5_000
    with zipfile.ZipFile(gerber_zip) as zf:
        names = set(zf.namelist())
    assert any(n.endswith(".gtl") or "F_Cu" in n for n in names)
    assert any(n.endswith(".gbl") or "B_Cu" in n for n in names)
    assert any(n.endswith(".gtp") or "F_Paste" in n for n in names)
    assert any(n.endswith(".drl") for n in names)

    cpl = BUILD / "CPL.csv"
    assert cpl.exists() and cpl.stat().st_size > 100
    rows = list(csv.DictReader(cpl.open(encoding="utf-8")))
    refs = {r.get("Ref") or r.get("Designator") for r in rows}
    assert {"U1", "J1", "U2", "U3", "U4", "D1", "SW1", "SW2"} <= refs
