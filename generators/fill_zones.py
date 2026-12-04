#!/usr/bin/env python3
"""Fill KiCad zone copper while keeping the board strictly KiCad 8 compatible.

Resolution order:
1. Native KiCad 8 pcbnew (used in the official kicad/kicad:8.0 CI container).
2. Docker fallback using kicad/kicad:8.0 when Docker is running.
3. Local KiCad 9/10 pcbnew fallback: runs ZONE_FILLER on a temporary copy and
   splices ONLY KiCad-8-compatible (filled_polygon ...) nodes back into the
   KiCad 8 (version 20240108) board file so both KiCad 8 and KiCad 10 can load
   the board with materialized GND copper pours.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / "build" / "kicad" / "esp32_desk_copilot.kicad_pcb"


def candidates() -> list[Path]:
    out: list[Path] = []
    for key in ("KICAD8_PYTHON", "KICAD_PYTHON"):
        if os.environ.get(key):
            out.append(Path(os.environ[key]))
    out += [
        Path("/Volumes/KiCad/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/3.9/bin/python3"),
        Path("/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/3.9/bin/python3"),
    ]
    p = shutil.which("python3")
    if p:
        out.append(Path(p))
    return out


def find_kicad_python(major: str | None = None) -> tuple[Path | None, str]:
    for py in candidates():
        if not py.is_file():
            continue
        r = subprocess.run(
            [str(py), "-c", "import pcbnew; print(pcbnew.GetBuildVersion())"],
            text=True, capture_output=True,
        )
        if r.returncode == 0:
            ver = r.stdout.strip()
            if major is None or ver.startswith(f"{major}."):
                return py, ver
    return None, ""


def reflow_with_python(py: Path) -> None:
    """Reflow the generated board in place with a KiCad 8 Python runtime."""
    code = (
        "import pcbnew;"
        f"b=pcbnew.LoadBoard({str(PCB)!r});"
        "f=pcbnew.ZONE_FILLER(b);"
        "f.Fill(b.Zones());"
        f"pcbnew.SaveBoard({str(PCB)!r},b);"
        "print('zones filled')"
    )
    subprocess.run([str(py), "-c", code], check=True)


def _format_filled_polygon(fp_node) -> str:
    """Emit a pure KiCad 8 (filled_polygon (layer ...) (pts ...)) block."""
    from common import SNode, child, children, q, sexpr

    layer = child(fp_node, "layer")
    pts = child(fp_node, "pts")
    if not layer or not pts:
        return ""
    out_pts = SNode(["pts"])
    for xy in children(pts, "xy"):
        if len(xy) >= 3:
            out_pts.append(SNode(["xy", float(xy[1]), float(xy[2])]))
    node = SNode(["filled_polygon", SNode(["layer", q(str(layer[1]))]), out_pts])
    return sexpr(node, indent=2)


def splice_fills_from_newer_kicad(py: Path) -> bool:
    """Fill zones via KiCad 9/10 in a temp copy and splice KiCad-8 filled_polygon blocks."""
    from common import child, children, parse_sexpr

    with tempfile.TemporaryDirectory(prefix="desk-copilot-zsplice-") as td:
        tmp_pcb = Path(td) / PCB.name
        tmp_pro = Path(td) / PCB.with_suffix(".kicad_pro").name
        shutil.copy2(PCB, tmp_pcb)
        pro = PCB.with_suffix(".kicad_pro")
        if pro.exists():
            shutil.copy2(pro, tmp_pro)
        code = (
            "import pcbnew;"
            f"b=pcbnew.LoadBoard({str(tmp_pcb)!r});"
            "f=pcbnew.ZONE_FILLER(b);"
            "f.Fill(b.Zones());"
            f"pcbnew.SaveBoard({str(tmp_pcb)!r},b);"
        )
        r = subprocess.run([str(py), "-c", code], text=True, capture_output=True)
        if r.returncode != 0:
            return False
        filled_root = parse_sexpr(tmp_pcb.read_text(encoding="utf-8"))
        # Map zone UUID -> list of formatted filled_polygon strings
        fills_by_uuid: dict[str, list[str]] = {}
        for z in children(filled_root, "zone"):
            u = child(z, "uuid")
            if not u or len(u) < 2:
                continue
            fps = []
            for fp in children(z, "filled_polygon"):
                txt = _format_filled_polygon(fp)
                if txt:
                    fps.append(txt)
            if fps:
                fills_by_uuid[str(u[1])] = fps

    if not fills_by_uuid:
        return False

    # Splice into the KiCad-8 text right before the closing ')' of each matching zone.
    original = PCB.read_text(encoding="utf-8")
    # Remove any previous filled_polygon blocks if re-run in place.
    lines = original.splitlines()
    cleaned: list[str] = []
    skip_depth = 0
    for line in lines:
        if skip_depth > 0:
            skip_depth += line.count("(") - line.count(")")
            continue
        if line.lstrip().startswith("(filled_polygon"):
            skip_depth = line.count("(") - line.count(")")
            continue
        cleaned.append(line)

    out_lines: list[str] = []
    in_zone = False
    zone_depth = 0
    current_uuid: str | None = None
    for line in cleaned:
        stripped = line.lstrip()
        if not in_zone and stripped.startswith("(zone"):
            in_zone = True
            zone_depth = line.count("(") - line.count(")")
            current_uuid = None
            out_lines.append(line)
            continue
        if in_zone:
            if stripped.startswith("(uuid "):
                tok = stripped.split(None, 1)[1].rstrip(")").strip().strip('"')
                if tok in fills_by_uuid:
                    current_uuid = tok
            next_depth = zone_depth + line.count("(") - line.count(")")
            if next_depth == 0:
                if current_uuid and current_uuid in fills_by_uuid:
                    for fp_txt in fills_by_uuid[current_uuid]:
                        out_lines.append(fp_txt)
                out_lines.append(line)
                in_zone = False
                zone_depth = 0
                current_uuid = None
                continue
            zone_depth = next_depth
        out_lines.append(line)

    PCB.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    return True


def container_fill() -> bool:
    """Fallback for Docker hosts without a local KiCad 8 Python install."""
    docker = shutil.which("docker")
    if not docker:
        return False
    image = "kicad/kicad:8.0"
    with tempfile.TemporaryDirectory(prefix="desk-copilot-zones-") as td:
        td_path = Path(td)
        board_dir = td_path / "build" / "kicad"
        board_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(PCB, board_dir / PCB.name)
        pro = PCB.with_suffix(".kicad_pro")
        if pro.exists():
            shutil.copy2(pro, board_dir / pro.name)
        code = (
            "import pcbnew;"
            f"p={'/work/build/kicad/' + PCB.name!r};"
            "b=pcbnew.LoadBoard(p);"
            "f=pcbnew.ZONE_FILLER(b);"
            "f.Fill(b.Zones());"
            "pcbnew.SaveBoard(p,b);"
            "print('zones filled')"
        )
        result = subprocess.run(
            [docker, "run", "--rm", "-v", f"{td_path}:/work", image,
             "python3", "-c", code],
            text=True, capture_output=True,
        )
        if result.returncode != 0:
            return False
        shutil.copy2(board_dir / PCB.name, PCB)
        return True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--require", action="store_true", help="fail if KiCad pcbnew is unavailable")
    args = ap.parse_args()
    py8, ver8 = find_kicad_python("8")
    if py8 is not None:
        reflow_with_python(py8)
        print(f"filled zones in {PCB.relative_to(ROOT)} with KiCad {ver8} ({py8})")
        return
    if container_fill():
        print(f"filled zones in {PCB.relative_to(ROOT)} with official KiCad 8 container")
        return
    py_any, ver_any = find_kicad_python(None)
    if py_any is not None and splice_fills_from_newer_kicad(py_any):
        print(f"filled zones in {PCB.relative_to(ROOT)} via KiCad {ver_any} polygon splice (KiCad 8 compatible)")
        return
    message = "KiCad Python/pcbnew and Docker fallback are unavailable; zone fill failed."
    if args.require:
        print(message, file=sys.stderr)
        raise SystemExit(2)
    text = PCB.read_text(encoding="utf-8", errors="ignore")
    zone_count = text.count("(zone")
    fill_count = text.count("(filled_polygon")
    if zone_count and fill_count:
        print(
            f"KiCad pcbnew unavailable; retaining {fill_count} existing filled polygons from the generated board.",
            file=sys.stderr,
        )
        return
    print(message, file=sys.stderr)
    raise SystemExit(2)


if __name__ == "__main__":
    main()
