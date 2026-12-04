#!/usr/bin/env python3
"""Pluggable fabrication-profile exporter & DFM/footprint auditor (Phase 4 extension).

Keeps the core SSOT (spec/hardware.yaml) 100% vendor-neutral while allowing
users to generate fab-house-specific BOM, CPL, and pre-order DFM + footprint
audits for JLCPCB/LCSC, OSH Park, PCBWay, or any custom YAML profile.

Usage:
  python extensions/fab_profiles/exporter.py --profile generic_kicad
  python extensions/fab_profiles/exporter.py --profile jlcpcb
  python extensions/fab_profiles/exporter.py --profile /path/to/custom.yaml --out build/fab/custom
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "generators") not in sys.path:
    sys.path.insert(0, str(ROOT / "generators"))

from common import BUILD, components, load_spec, validate_structure  # noqa: E402

PROFILES_DIR = Path(__file__).resolve().parent / "profiles"


def resolve_profile_path(profile_arg: str) -> Path:
    candidate = Path(profile_arg)
    if candidate.is_file():
        return candidate
    named = PROFILES_DIR / f"{profile_arg}.yaml"
    if named.is_file():
        return named
    available = sorted(p.stem for p in PROFILES_DIR.glob("*.yaml"))
    raise FileNotFoundError(
        f"Fabrication profile {profile_arg!r} not found. Available built-in profiles: {available}"
    )


def load_profile(profile_arg: str) -> dict[str, Any]:
    path = resolve_profile_path(profile_arg)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "profile_name" not in data or "dfm_limits" not in data:
        raise ValueError(f"Invalid fabrication profile format: {path}")
    return data


def run_dfm_audit(spec: dict[str, Any], profile: dict[str, Any]) -> list[dict[str, Any]]:
    """Audit SSOT board geometry & routing parameters against fab-house DFM limits."""
    lim = profile["dfm_limits"]
    board = spec["board"]
    fab = spec["fabrication"]
    routing = spec.get("electrical", {}).get("routing", {})
    segments = routing.get("segments", [])
    vias = routing.get("vias", [])

    min_seg_w = min((float(s["width"]) for s in segments), default=float(fab["min_trace_width_mm"]))
    min_via_d = min((float(v["drill"]) for v in vias), default=float(fab["min_via_drill_mm"]))
    min_via_s = min((float(v["size"]) for v in vias), default=0.6)
    slot_w = float(spec["keepouts"]["thermal"]["slot"]["width_mm"])
    edge_clr = float(spec["clearance_rules"]["edge_clearance_mm"])

    checks = [
        {
            "rule": "layer_count",
            "actual": board["layers"],
            "limit": lim["supported_layers"],
            "pass": board["layers"] in lim["supported_layers"],
        },
        {
            "rule": "board_dimensions_mm",
            "actual": [board["width_mm"], board["height_mm"]],
            "limit": {"min": lim["min_board_mm"], "max": lim["max_board_mm"]},
            "pass": (
                lim["min_board_mm"][0] <= board["width_mm"] <= lim["max_board_mm"][0]
                and lim["min_board_mm"][1] <= board["height_mm"] <= lim["max_board_mm"][1]
            ),
        },
        {
            "rule": "min_trace_width_mm",
            "actual": round(min_seg_w, 3),
            "limit": f">= {lim['min_trace_width_mm']}",
            "pass": min_seg_w >= float(lim["min_trace_width_mm"]),
        },
        {
            "rule": "min_clearance_mm",
            "actual": float(fab["min_clearance_mm"]),
            "limit": f">= {lim['min_clearance_mm']}",
            "pass": float(fab["min_clearance_mm"]) >= float(lim["min_clearance_mm"]),
        },
        {
            "rule": "min_via_drill_mm",
            "actual": round(min_via_d, 3),
            "limit": f">= {lim['min_via_drill_mm']}",
            "pass": min_via_d >= float(lim["min_via_drill_mm"]),
        },
        {
            "rule": "min_via_diameter_mm",
            "actual": round(min_via_s, 3),
            "limit": f">= {lim['min_via_diameter_mm']}",
            "pass": min_via_s >= float(lim["min_via_diameter_mm"]),
        },
        {
            "rule": "thermal_slot_width_mm",
            "actual": slot_w,
            "limit": f">= {lim['min_slot_width_mm']}",
            "pass": slot_w >= float(lim["min_slot_width_mm"]),
        },
        {
            "rule": "copper_edge_clearance_mm",
            "actual": edge_clr,
            "limit": f">= {lim['min_edge_clearance_mm']}",
            "pass": edge_clr >= float(lim["min_edge_clearance_mm"]),
        },
    ]
    return checks


def run_footprint_audit(spec: dict[str, Any], profile: dict[str, Any]) -> list[dict[str, Any]]:
    """Compare SSOT component pad counts & footprints against target official supplier specs."""
    part_map = profile.get("parts", {})
    rows: list[dict[str, Any]] = []
    for comp in components(spec, include_holes=False):
        ref = comp["ref"]
        pinfo = part_map.get(ref, {})
        actual_pads = len(comp["pads"])
        expected_pads = pinfo.get("expected_pad_count")
        official_fp = pinfo.get("official_footprint", comp["footprint"])
        fp_matches = comp["footprint"] == official_fp
        pad_matches = expected_pads is None or actual_pads == expected_pads
        has_warning_note = bool(pinfo.get("notes")) and (not fp_matches or not pad_matches or ref in ("U2", "U3", "U4"))
        status = "PASS" if (fp_matches and pad_matches and not has_warning_note) else "REVIEW_REQUIRED"
        rows.append({
            "ref": ref,
            "value": comp["value"],
            "ssot_footprint": comp["footprint"],
            "official_footprint": official_fp,
            "ssot_pad_count": actual_pads,
            "expected_pad_count": expected_pads,
            "assembly": pinfo.get("assembly", "SMT"),
            "status": status,
            "notes": pinfo.get("notes", ""),
        })
    return rows


def export_bom(spec: dict[str, Any], profile: dict[str, Any], out_dir: Path) -> Path:
    fmt = profile["bom_format"]
    out_path = out_dir / fmt["filename"]
    part_map = profile.get("parts", {})
    bom_comps = [c for c in components(spec, include_holes=False)]

    if profile["profile_name"] == "jlcpcb":
        # Group SMT-assembled parts by (Comment, Footprint, LCSC Part #) per JLCPCB standard.
        grouped: dict[tuple[str, str, str], list[str]] = defaultdict(list)
        for c in bom_comps:
            ref = c["ref"]
            pinfo = part_map.get(ref, {})
            if pinfo.get("assembly") in ("DNP", "THT_HAND"):
                continue
            comment = c["value"]
            fp_short = pinfo.get("official_footprint", c["footprint"]).split(":")[-1]
            lcsc = pinfo.get("lcsc", "")
            grouped[(comment, fp_short, lcsc)].append(ref)
        with out_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(fmt["columns"])
            for (comment, fp_short, lcsc), refs in grouped.items():
                writer.writerow([comment, ",".join(refs), fp_short, lcsc])
    else:
        with out_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(fmt["columns"])
            for c in bom_comps:
                ref = c["ref"]
                pinfo = part_map.get(ref, {})
                writer.writerow([
                    ref,
                    1,
                    c["value"],
                    pinfo.get("mpn", c["value"]),
                    c["footprint"],
                    pinfo.get("official_footprint", c["footprint"]),
                    c["side"],
                    pinfo.get("assembly", "SMT"),
                    pinfo.get("notes", c.get("bom_note", "")),
                ])
    return out_path


def export_cpl(spec: dict[str, Any], profile: dict[str, Any], out_dir: Path) -> Path:
    fmt = profile["cpl_format"]
    out_path = out_dir / fmt["filename"]
    part_map = profile.get("parts", {})
    side_names = fmt.get("side_names", {"front": "top", "back": "bottom"})
    invert_y = bool(fmt.get("invert_y", False))
    suffix = fmt.get("unit_suffix", "")

    with out_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(fmt["columns"])
        for c in components(spec, include_holes=False):
            ref = c["ref"]
            pinfo = part_map.get(ref, {})
            if pinfo.get("assembly") in ("DNP", "THT_HAND"):
                continue
            x = float(c["x_mm"])
            y = -float(c["y_mm"]) if invert_y else float(c["y_mm"])
            rot = (float(c.get("rotation_deg", 0)) + float(pinfo.get("rotation_offset_deg", 0))) % 360
            layer = side_names[c["side"]]
            if profile["profile_name"] == "jlcpcb":
                writer.writerow([ref, f"{x:.3f}{suffix}", f"{y:.3f}{suffix}", layer, f"{rot:.1f}"])
            else:
                fp_short = pinfo.get("official_footprint", c["footprint"]).split(":")[-1]
                writer.writerow([ref, c["value"], fp_short, f"{x:.3f}", f"{y:.3f}", f"{rot:.1f}", layer])
    return out_path


def write_audit_report(
    spec: dict[str, Any],
    profile: dict[str, Any],
    dfm_checks: list[dict[str, Any]],
    fp_audit: list[dict[str, Any]],
    bom_path: Path,
    cpl_path: Path,
    out_dir: Path,
) -> tuple[Path, Path]:
    dfm_ok = all(c["pass"] for c in dfm_checks)
    review_items = [r for r in fp_audit if r["status"] != "PASS"]
    order_ready = dfm_ok and not review_items

    manifest = {
        "project": spec["project"]["name"],
        "revision": spec["project"]["revision"],
        "profile": profile["profile_name"],
        "vendor": profile["vendor"],
        "dfm_passed": dfm_ok,
        "footprint_review_count": len(review_items),
        "order_ready": order_ready,
        "outputs": {
            "bom": bom_path.name,
            "cpl": cpl_path.name,
        },
        "dfm_checks": dfm_checks,
        "footprint_audit": fp_audit,
    }
    manifest_path = out_dir / "fab_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    lines = [
        f"# Fabrication Audit — {profile['display_name']}",
        "",
        f"- Project: `{spec['project']['name']}` Rev `{spec['project']['revision']}`",
        f"- DFM Capability Checks: **{'PASS' if dfm_ok else 'FAIL'}** ({sum(c['pass'] for c in dfm_checks)}/{len(dfm_checks)})",
        f"- Footprint Precision Status: **{len(review_items)} parts require official footprint verification before ordering**",
        f"- Order Ready Gate: **{'YES' if order_ready else 'NO (replace prototype footprints first)'}**",
        "",
        "## 1. DFM Capability Checks",
        "",
        "| Rule | Actual | Fab Limit | Result |",
        "|---|---|---|---|",
    ]
    for c in dfm_checks:
        lines.append(f"| `{c['rule']}` | `{c['actual']}` | `{c['limit']}` | {'PASS' if c['pass'] else 'FAIL'} |")

    lines += [
        "",
        "## 2. Footprint Precision Audit",
        "",
        "| Ref | Value | SSOT Pads | Official Pads | Official Footprint | Status | Action / Notes |",
        "|---|---|---:|---:|---|---|---|",
    ]
    for r in fp_audit:
        lines.append(
            f"| {r['ref']} | {r['value']} | {r['ssot_pad_count']} | {r['expected_pad_count']} | "
            f"`{r['official_footprint']}` | **{r['status']}** | {r['notes'] or '-'} |"
        )

    lines += [
        "",
        "## 3. Exported Files",
        "",
        f"- BOM: `{bom_path.name}`",
        f"- CPL: `{cpl_path.name}`",
        f"- Manifest: `{manifest_path.name}`",
        "",
    ]
    report_path = out_dir / "DFM_AUDIT.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path, manifest_path


def export_profile(profile_arg: str, out_dir: Path | None = None) -> dict[str, Any]:
    spec = load_spec()
    validate_structure(spec)
    profile = load_profile(profile_arg)
    target_dir = out_dir or (BUILD / "fab" / profile["profile_name"])
    target_dir.mkdir(parents=True, exist_ok=True)

    dfm_checks = run_dfm_audit(spec, profile)
    fp_audit = run_footprint_audit(spec, profile)
    bom_path = export_bom(spec, profile, target_dir)
    cpl_path = export_cpl(spec, profile, target_dir)
    report_path, manifest_path = write_audit_report(spec, profile, dfm_checks, fp_audit, bom_path, cpl_path, target_dir)
    return {
        "profile": profile["profile_name"],
        "out_dir": target_dir,
        "bom": bom_path,
        "cpl": cpl_path,
        "report": report_path,
        "manifest": manifest_path,
        "dfm_passed": all(c["pass"] for c in dfm_checks),
        "review_count": sum(1 for r in fp_audit if r["status"] != "PASS"),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Export vendor-specific fabrication packs from the vendor-neutral SSOT.")
    ap.add_argument("--profile", default="generic_kicad", help="Built-in profile name (generic_kicad, jlcpcb) or YAML path")
    ap.add_argument("--out", type=Path, default=None, help="Output directory (defaults to build/fab/<profile>)")
    args = ap.parse_args()
    res = export_profile(args.profile, args.out)
    print(f"profile      : {res['profile']}")
    print(f"dfm_passed   : {res['dfm_passed']}")
    print(f"fp_reviews   : {res['review_count']} part(s) flagged for official footprint verification")
    print(f"bom          : {res['bom']}")
    print(f"cpl          : {res['cpl']}")
    print(f"audit_report : {res['report']}")


if __name__ == "__main__":
    main()
