"""Tests for Phase 4 pluggable fabrication-profile extensions."""
from __future__ import annotations

import csv
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXPORTER_PATH = ROOT / "extensions" / "fab_profiles" / "exporter.py"


@pytest.fixture(scope="module")
def exporter():
    spec = importlib.util.spec_from_file_location("fab_profile_exporter", EXPORTER_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_generic_kicad_profile_exports_and_audits(exporter, tmp_path):
    res = exporter.export_profile("generic_kicad", out_dir=tmp_path / "generic")
    assert res["dfm_passed"] is True
    assert res["review_count"] == 0  # Rev B uses verified official footprints across all parts

    manifest = json.loads(res["manifest"].read_text(encoding="utf-8"))
    assert manifest["vendor"] == "vendor-neutral"
    assert manifest["dfm_passed"] is True
    assert manifest["order_ready"] is True

    bom_rows = list(csv.DictReader(res["bom"].open(encoding="utf-8")))
    refs = {r["Designator"] for r in bom_rows}
    assert {"U1", "J1", "U2", "U3", "U4", "J2", "D1"} <= refs
    assert not ({"H1", "H2", "H3", "H4"} & refs)

    cpl_rows = list(csv.DictReader(res["cpl"].open(encoding="utf-8")))
    cpl_refs = {r["Designator"] for r in cpl_rows}
    # DNP test points and hand-soldered J2 are excluded from SMT CPL.
    assert {"U1", "J1", "U2", "U3", "U4", "D1"} <= cpl_refs
    assert "J2" not in cpl_refs
    assert "TP_U0RX" not in cpl_refs


def test_jlcpcb_profile_exports_valid_jlcpcb_schema(exporter, tmp_path):
    res = exporter.export_profile("jlcpcb", out_dir=tmp_path / "jlcpcb")
    assert res["dfm_passed"] is True
    assert res["review_count"] == 0
    manifest = json.loads(res["manifest"].read_text(encoding="utf-8"))
    assert manifest["order_ready"] is True

    with res["bom"].open(encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == ["Comment", "Designator", "Footprint", "LCSC Part #"]
        rows = list(reader)
    by_comment = {r["Comment"]: r for r in rows}
    assert by_comment["ESP32-C3-MINI-1-N4"]["LCSC Part #"] == "C2838502"
    assert by_comment["16P USB Type-C side-entry (GCT USB4110)"]["LCSC Part #"] == "C5143397"
    assert by_comment["RST"]["LCSC Part #"] == "C231329"
    assert by_comment["BOOT"]["LCSC Part #"] == "C231329"
    assert by_comment["AP2112K-3.3"]["LCSC Part #"] == "C51118"
    assert by_comment["BMP280"]["LCSC Part #"] == "C83291"
    # Identical 0603 resistors and 0805 capacitors should be grouped onto one JLCPCB BOM line.
    assert "R_CC1" in by_comment["5.1k"]["Designator"] and "R_CC2" in by_comment["5.1k"]["Designator"]
    assert all(r in by_comment["10k"]["Designator"] for r in ("R_EN", "R_GPIO2", "R_GPIO8"))
    assert all(c in by_comment["10uF"]["Designator"] for c in ("C_3V3", "C_RADAR"))

    with res["cpl"].open(encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"]
        cpl_rows = {r["Designator"]: r for r in reader}
    assert cpl_rows["D1"]["Rotation"] == "180.0"
    assert cpl_rows["U1"]["Layer"] == "Top"
    assert cpl_rows["U1"]["Mid X"].endswith("mm")
    assert "J2" not in cpl_rows


def test_pcbway_and_oshpark_profiles_export_and_bundle_gerbers(exporter, tmp_path):
    for profile_name, expected_bom_cols, expected_layer in (
        ("pcbway", ["Item #", "Designator", "Qty", "MPN", "Footprint", "Value", "Assembly", "Notes"], "T"),
        ("oshpark", ["Qty", "Designator", "Value", "MPN", "Package", "Assembly", "Notes"], "top"),
    ):
        res = exporter.export_profile(profile_name, out_dir=tmp_path / profile_name)
        assert res["dfm_passed"] is True
        assert res["review_count"] == 0
        manifest = json.loads(res["manifest"].read_text(encoding="utf-8"))
        assert manifest["order_ready"] is True
        if (ROOT / "build" / "esp32-desk-copilot-gerbers.zip").is_file():
            assert res["gerbers"] is not None and res["gerbers"].is_file()
            assert manifest["outputs"]["gerbers"] == "esp32-desk-copilot-gerbers.zip"

        with res["bom"].open(encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            assert reader.fieldnames == expected_bom_cols
            rows = list(reader)
        # 10k resistors (R_EN, R_GPIO2, R_GPIO8) should be grouped with Qty == 3
        ten_k = [r for r in rows if r["Value"] == "10k"]
        assert len(ten_k) == 1 and int(ten_k[0]["Qty"]) == 3

        with res["cpl"].open(encoding="utf-8") as fh:
            cpl_rows = {r["Designator"]: r for r in csv.DictReader(fh)}
        assert "U1" in cpl_rows and "J2" not in cpl_rows
        side_col = "Layer" if "Layer" in cpl_rows["U1"] else "Side"
        assert cpl_rows["U1"][side_col] == expected_layer


def test_custom_schema_driven_profile_and_validation(exporter, tmp_path):
    import yaml

    custom_yaml = tmp_path / "my_custom_fab.yaml"
    custom_data = {
        "profile_name": "my_custom_fab",
        "display_name": "Custom Local SMT Line",
        "vendor": "LocalSMT",
        "dfm_limits": {
            "supported_layers": [2],
            "min_board_mm": [10.0, 10.0],
            "max_board_mm": [200.0, 200.0],
            "min_trace_width_mm": 0.15,
            "min_clearance_mm": 0.15,
            "min_via_drill_mm": 0.30,
            "min_via_diameter_mm": 0.60,
            "min_slot_width_mm": 1.0,
            "min_edge_clearance_mm": 0.25,
        },
        "bom_format": {
            "filename": "CUSTOM_BOM.csv",
            "columns": ["Line", "Refs", "Count", "PartValue", "Pkg"],
            "fields": ["item", "designator", "qty", "value", "official_footprint_short"],
            "group_by": ["value", "official_footprint_short"],
            "designator_separator": ";",
            "exclude_assembly": ["DNP"],
        },
        "cpl_format": {
            "filename": "CUSTOM_CPL.csv",
            "columns": ["RefDes", "SideName", "XPos", "YPos", "Angle"],
            "fields": ["designator", "layer", "x", "y", "rotation"],
            "side_names": {"front": "FRONT_SMT", "back": "BACK_SMT"},
            "invert_y": False,
            "unit_suffix": "mm",
        },
        "parts": {
            "TP_U0RX": {"assembly": "DNP"},
            "TP_U0TX": {"assembly": "DNP"},
            "J2": {"assembly": "THT_HAND"},
        },
    }
    custom_yaml.write_text(yaml.safe_dump(custom_data, sort_keys=False), encoding="utf-8")

    res = exporter.export_profile(str(custom_yaml), out_dir=tmp_path / "custom_out")
    assert res["dfm_passed"] is True
    with res["bom"].open(encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == ["Line", "Refs", "Count", "PartValue", "Pkg"]
        rows = list(reader)
    ten_k = next(r for r in rows if r["PartValue"] == "10k")
    assert ten_k["Count"] == "3"
    assert ";" in ten_k["Refs"]
    assert all("TP_U0RX" not in r["Refs"] for r in rows)

    with res["cpl"].open(encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == ["RefDes", "SideName", "XPos", "YPos", "Angle"]
        cpls = {r["RefDes"]: r for r in reader}
    assert cpls["U1"]["SideName"] == "FRONT_SMT"
    assert cpls["U1"]["XPos"].endswith("mm")
    assert "J2" not in cpls

    # Mismatched columns vs fields must fail loudly
    bad_yaml = tmp_path / "bad_fab.yaml"
    custom_data["bom_format"]["fields"] = ["item", "designator"]
    bad_yaml.write_text(yaml.safe_dump(custom_data, sort_keys=False), encoding="utf-8")
    with pytest.raises(ValueError, match="length mismatch"):
        exporter.export_profile(str(bad_yaml), out_dir=tmp_path / "bad_out")


def test_unknown_profile_fails_loudly(exporter, tmp_path):
    with pytest.raises(FileNotFoundError):
        exporter.export_profile("nonexistent_fab", out_dir=tmp_path / "bad")
