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
    assert by_comment["ESP32-C3-MINI-1-N4"]["LCSC Part #"].startswith("C")
    assert by_comment["AP2112K-3.3"]["LCSC Part #"] == "C51118"
    assert by_comment["BMP280"]["LCSC Part #"] == "C83291"
    # Identical 0603 resistors should be grouped onto one JLCPCB BOM line.
    assert "R_CC1" in by_comment["5.1k"]["Designator"] and "R_CC2" in by_comment["5.1k"]["Designator"]

    with res["cpl"].open(encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"]
        cpl_rows = {r["Designator"]: r for r in reader}
    assert cpl_rows["D1"]["Rotation"] == "180.0"
    assert cpl_rows["U1"]["Layer"] == "Top"
    assert cpl_rows["U1"]["Mid X"].endswith("mm")
    assert "J2" not in cpl_rows


def test_unknown_profile_fails_loudly(exporter, tmp_path):
    with pytest.raises(FileNotFoundError):
        exporter.export_profile("nonexistent_fab", out_dir=tmp_path / "bad")
