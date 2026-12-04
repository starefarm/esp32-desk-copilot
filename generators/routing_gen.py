#!/usr/bin/env python3
"""Route the SSOT PCB through KiCad's Specctra interface and verify DRC.

KiCad's Python API (pcbnew) ships with KiCad and is the authoritative bridge
for DSN export / SES import. This wrapper is intentionally optional in local
`make build` and mandatory in the CI hardware job, where the image contains
the same KiCad CLI/Python toolchain.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / "build" / "kicad" / "esp32_desk_copilot.kicad_pcb"
WORK = ROOT / "build" / "routing"
KICAD_PYTHON = Path("/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/3.9/bin/python3")


def kicad_python() -> Path | None:
    env = os.environ.get("KICAD_PYTHON")
    for candidate in (Path(env) if env else None, KICAD_PYTHON):
        if candidate and candidate.is_file():
            return candidate
    return None


def run(cmd: list[str], *, cwd: Path = ROOT) -> None:
    print("+", " ".join(cmd))
    subprocess.run(cmd, cwd=cwd, check=True)


def main() -> None:
    kpy = kicad_python()
    if kpy is None:
        print("KICAD_PYTHON is not available; install KiCad to run routing.", file=sys.stderr)
        return
    WORK.mkdir(parents=True, exist_ok=True)
    dsn = WORK / "esp32_desk_copilot.dsn"
    ses = WORK / "esp32_desk_copilot.ses"
    for p in (dsn, ses):
        p.unlink(missing_ok=True)
    run([str(kpy), "-c", f"import pcbnew; b=pcbnew.LoadBoard({str(PCB)!r}); pcbnew.ExportSpecctraDSN(b,{str(dsn)!r})"])
    freerouting = os.environ.get("FREEROUTING_CLI")
    if not freerouting:
        freerouting = shutil.which("freerouting-cli")
    if not Path(freerouting).is_file():
        raise RuntimeError("freerouting-cli is required for reproducible routing; set FREEROUTING_CLI")
    run([freerouting, "-de", str(dsn), "-do", str(ses), "-mp", "20", "-mt", "4"])
    # Import into a temporary copy and only promote after verification.
    staged = WORK / "esp32_desk_copilot_routed.kicad_pcb"
    shutil.copy2(PCB, staged)
    run([str(kpy), "-c", f"import pcbnew; b=pcbnew.LoadBoard({str(staged)!r}); pcbnew.ImportSpecctraSES(b,{str(ses)!r}); pcbnew.SaveBoard({str(staged)!r}, b)"])
    cli = os.environ.get("KICAD_CLI", "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli")
    drc_json = WORK / "drc.json"
    run([cli, "pcb", "drc", "--format", "json", "--severity-all", "--refill-zones", "--save-board", "--output", str(drc_json), str(staged)])
    report = json.loads(drc_json.read_text())
    violations = len(report.get("violations", []))
    unconnected = len(report.get("unconnected_items", []))
    print(f"routing result: violations={violations} unconnected={unconnected}")
    if violations or unconnected:
        raise RuntimeError("routing result is not clean; inspect build/routing/drc.json")
    # Promote only a verified, fully-routed board.
    shutil.copy2(staged, PCB)
    print(f"promoted routed board: {PCB.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
