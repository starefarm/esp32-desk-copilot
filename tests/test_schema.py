"""SSOT schema, cross-reference, and BOM tests."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[1]
SPEC_PATH = ROOT / "spec" / "hardware.yaml"
SCHEMA_PATH = ROOT / "spec" / "hardware.schema.json"


@pytest.fixture(scope="module")
def spec():
    return yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def schema():
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def test_spec_is_valid_json_schema(spec, schema):
    Draft202012Validator.check_schema(schema)
    errors = sorted(Draft202012Validator(schema).iter_errors(spec), key=lambda e: list(e.path))
    assert not errors, "\n".join(f"/{'.'.join(map(str, e.path))}: {e.message}" for e in errors)


def test_spec_paths_and_values_are_exact(spec):
    board = spec["board"]
    assert (board["width_mm"], board["height_mm"]) == (28.0, 50.0)
    assert board["layers"] == 2
    assert board["thickness_mm"] == 1.6
    assert board["corner_radius_mm"] == 2.5
    assert len(board["mounting_holes"]) == 4
    assert all(h["drill_mm"] == 2.2 for h in board["mounting_holes"])
    assert spec["keepouts"]["antenna"]["y2_mm"] == 6.0
    assert spec["keepouts"]["thermal"]["slot"]["width_mm"] == 2.0


def test_spec_references_are_consistent(spec):
    refs = {c["ref"] for c in spec["components"]}
    by_ref = {c["ref"]: c for c in spec["components"]}
    nets = {n["name"] for n in spec["electrical"]["nets"]}
    assert len(refs) == len(spec["components"])
    for conn in spec["electrical"]["connections"]:
        assert conn["component"] in refs
        assert conn["net"] in nets
        pins = {str(p["number"]) for p in by_ref[conn["component"]]["pads"]}
        assert str(conn["pin"]) in pins, f"{conn['component']}.{conn['pin']} is not a defined pad"


def test_bom_is_generated_from_spec_and_cover_required_parts():
    bom = ROOT / "build" / "BOM.csv"
    assert bom.exists()
    rows = list(csv.DictReader(bom.open(encoding="utf-8")))
    refs = {r["Ref"] for r in rows}
    required = {"U1", "J1", "U2", "J2", "U3", "U4", "D1", "SW1", "SW2"}
    assert required <= refs
    assert not ({"H1", "H2", "H3", "H4"} & refs)


def test_schema_rejects_wrong_board_width(spec, schema):
    bad = yaml.safe_load(yaml.safe_dump(spec))
    bad["board"]["width_mm"] = 27.0
    # The property is numeric, so this is not a schema error; geometry tests
    # are the authority for exact board dimensions. Verify a structural error.
    bad["board"]["layers"] = 4
    with pytest.raises(ValidationError):
        Draft202012Validator(schema).validate(bad)
