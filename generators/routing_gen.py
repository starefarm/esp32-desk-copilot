#!/usr/bin/env python3
"""Reproducible Specctra DSN -> FreeRouting -> SES -> SSOT round-trip router.

Workflow:
1. Emits a KiCad-8 unrouted board (preserving intentional GND thermal/stitching
   vias from spec/hardware.yaml so the autorouter respects ground tie-downs).
2. Exports a Specctra DSN via KiCad's pcbnew Python API.
3. Runs freerouting-cli to route all nets.
4. Imports the SES result into a staged copy, extracts routed segments and vias,
   and writes them back into spec/hardware.yaml:electrical.routing (keeping the
   SSOT authoritative and avoiding KiCad 10 file-format leakage).
5. Rebuilds the official KiCad-8 board via generators/kicad_gen.py and verifies
   strict KiCad DRC (0 violations, 0 unconnected items).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "generators") not in sys.path:
    sys.path.insert(0, str(ROOT / "generators"))

from common import SPEC_PATH, child, children, find_kicad_cli, parse_sexpr  # noqa: E402

PCB = ROOT / "build" / "kicad" / "esp32_desk_copilot.kicad_pcb"
WORK = ROOT / "build" / "routing"
DEFAULT_MAC_KICAD_PYTHON = Path(
    "/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/3.9/bin/python3"
)


def kicad_python() -> Path | None:
    """Locate a Python interpreter that can `import pcbnew` (macOS or Linux)."""
    candidates: list[Path] = []
    for key in ("KICAD8_PYTHON", "KICAD_PYTHON"):
        if os.environ.get(key):
            candidates.append(Path(os.environ[key]))
    candidates.append(DEFAULT_MAC_KICAD_PYTHON)
    for exe in ("python3",):
        found = shutil.which(exe)
        if found:
            candidates.append(Path(found))
    seen: set[Path] = set()
    for candidate in candidates:
        if candidate in seen or not candidate.is_file():
            continue
        seen.add(candidate)
        r = subprocess.run(
            [str(candidate), "-c", "import pcbnew"],
            text=True,
            capture_output=True,
        )
        if r.returncode == 0:
            return candidate
    return None


def find_freerouting() -> Path | None:
    env = os.environ.get("FREEROUTING_CLI")
    candidates = [
        Path(env) if env else None,
        Path(shutil.which("freerouting-cli") or ""),
        Path("/tmp/copilot-fr/freerouting-cli"),
    ]
    for c in candidates:
        if c and str(c) and c.is_file():
            return c
    return None


def run(cmd: list[str], *, cwd: Path = ROOT, env: dict[str, str] | None = None) -> None:
    print("+", " ".join(cmd))
    subprocess.run(cmd, cwd=cwd, env=env, check=True)


def extract_routing_from_pcb(pcb_path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract deterministic rounded segments & vias from a routed KiCad PCB."""
    root = parse_sexpr(pcb_path.read_text(encoding="utf-8"))
    net_by_id: dict[int, str] = {}
    for n in children(root, "net"):
        if len(n) >= 3 and str(n[1]).isdigit():
            net_by_id[int(n[1])] = str(n[2])

    def _net_name(node) -> str:
        n = child(node, "net")
        if not n or len(n) < 2:
            return ""
        tok = str(n[1])
        return net_by_id.get(int(tok), tok) if tok.isdigit() else tok

    segments: list[dict[str, Any]] = []
    seen_segs: set[tuple] = set()
    for seg in children(root, "segment"):
        s = child(seg, "start")
        e = child(seg, "end")
        w = child(seg, "width")
        lay = child(seg, "layer")
        net = _net_name(seg)
        if not (s and e and w and lay and net):
            continue
        x1, y1 = round(float(s[1]), 4), round(float(s[2]), 4)
        x2, y2 = round(float(e[1]), 4), round(float(e[2]), 4)
        if x1 == x2 and y1 == y2:
            continue
        width = round(float(w[1]), 2)
        layer = str(lay[1])
        key = (net, layer, width, x1, y1, x2, y2)
        if key in seen_segs:
            continue
        seen_segs.add(key)
        segments.append({
            "net": net,
            "layer": layer,
            "width": width,
            "x1": x1,
            "y1": y1,
            "x2": x2,
            "y2": y2,
        })

    vias: list[dict[str, Any]] = []
    seen_vias: set[tuple] = set()
    for via in children(root, "via"):
        at = child(via, "at")
        sz = child(via, "size")
        dr = child(via, "drill")
        net = _net_name(via)
        if not (at and sz and dr and net):
            continue
        x, y = round(float(at[1]), 4), round(float(at[2]), 4)
        size = round(float(sz[1]), 4)
        drill = round(float(dr[1]), 4)
        key = (net, x, y)
        if key in seen_vias:
            continue
        seen_vias.add(key)
        vias.append({
            "net": net,
            "x": x,
            "y": y,
            "size": size,
            "drill": drill,
        })
    return segments, vias


def write_routing_to_ssot(segments: list[dict[str, Any]], vias: list[dict[str, Any]]) -> None:
    """Update spec/hardware.yaml:electrical.routing deterministically."""
    data = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))
    data["electrical"]["routing"] = {
        "segments": segments,
        "vias": vias,
    }
    SPEC_PATH.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    print(f"updated {SPEC_PATH.relative_to(ROOT)}: {len(segments)} segments, {len(vias)} vias")


def main() -> None:
    ap = argparse.ArgumentParser(description="Auto-route PCB via FreeRouting and write routing back to SSOT.")
    ap.add_argument("--passes", type=int, default=30, help="FreeRouting max optimization passes (-mp)")
    ap.add_argument("--threads", type=int, default=4, help="FreeRouting worker threads (-mt)")
    ap.add_argument("--no-write-ssot", action="store_true", help="Do not update spec/hardware.yaml")
    args = ap.parse_args()

    kpy = kicad_python()
    if kpy is None:
        raise RuntimeError("KiCad Python (pcbnew) is unavailable; install KiCad or set KICAD_PYTHON.")
    freerouting = find_freerouting()
    if freerouting is None:
        raise RuntimeError("freerouting-cli is required for routing; install it or set FREEROUTING_CLI.")
    cli = find_kicad_cli()
    if cli is None:
        raise RuntimeError("kicad-cli is required to verify routed DRC; install KiCad or set KICAD_CLI.")

    WORK.mkdir(parents=True, exist_ok=True)
    dsn = WORK / "esp32_desk_copilot.dsn"
    ses = WORK / "esp32_desk_copilot.ses"
    staged = WORK / "esp32_desk_copilot_routed.kicad_pcb"
    staged_pro = WORK / "esp32_desk_copilot_routed.kicad_pro"
    drc_json = WORK / "drc.json"
    for p in (dsn, ses, staged, staged_pro, drc_json):
        p.unlink(missing_ok=True)

    # 1. Emit unrouted KiCad-8 board (preserving fixed GND stitching vias from SSOT)
    env = dict(os.environ)
    env["ROUTING_AUTHORING"] = "1"
    run(
        [
            sys.executable,
            "-c",
            "import sys; sys.path.insert(0, 'generators'); "
            "import kicad_gen; s = kicad_gen.load_spec(); "
            "kicad_gen.KICAD_BUILD.mkdir(parents=True, exist_ok=True); "
            "kicad_gen.build_project(s); kicad_gen.build_pcb(s)",
        ],
        env=env,
    )

    # 2. Export Specctra DSN
    run([
        str(kpy),
        "-c",
        f"import pcbnew; b=pcbnew.LoadBoard({str(PCB)!r}); pcbnew.ExportSpecctraDSN(b,{str(dsn)!r})",
    ])

    # 3. Run FreeRouting
    run([str(freerouting), "-de", str(dsn), "-do", str(ses), "-mp", str(args.passes), "-mt", str(args.threads)])

    # 4. Import SES into a temporary staged copy (never overwrite KiCad-8 build PCB with KiCad-10 format)
    shutil.copy2(PCB, staged)
    pro = PCB.with_suffix(".kicad_pro")
    if pro.exists():
        shutil.copy2(pro, staged_pro)
    run([
        str(kpy),
        "-c",
        f"import pcbnew; b=pcbnew.LoadBoard({str(staged)!r}); "
        f"pcbnew.ImportSpecctraSES(b,{str(ses)!r}); pcbnew.SaveBoard({str(staged)!r}, b)",
    ])

    # 5. Extract routed primitives
    segments, vias = extract_routing_from_pcb(staged)
    if not segments:
        raise RuntimeError("FreeRouting produced 0 copper segments; inspect build/routing/")

    if not args.no_write_ssot:
        write_routing_to_ssot(segments, vias)

    # 6. Rebuild KiCad-8 board + zone fill + strict DRC check (kicad_gen.py enforces 0 violations)
    run([sys.executable, str(ROOT / "generators" / "kicad_gen.py")])
    drc_src = ROOT / "build" / "drc.json"
    shutil.copy2(drc_src, drc_json)
    report = json.loads(drc_json.read_text(encoding="utf-8"))
    violations = len(report.get("violations", []))
    unconnected = len(report.get("unconnected_items", []))
    print(f"routing result: segments={len(segments)} vias={len(vias)} violations={violations} unconnected={unconnected}")
    if violations or unconnected:
        raise RuntimeError(f"routing result is not clean ({violations} violations, {unconnected} unconnected); inspect {drc_json}")


if __name__ == "__main__":
    main()
