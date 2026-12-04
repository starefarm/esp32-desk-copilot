"""Single-source-of-truth loading, validation, geometry, and KiCad s-expr helpers."""
from __future__ import annotations

import csv
import json
import math
import re
import shutil
import subprocess
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
SPEC_PATH = ROOT / "spec" / "hardware.yaml"
SCHEMA_PATH = ROOT / "spec" / "hardware.schema.json"
BUILD = ROOT / "build"
KICAD_BUILD = BUILD / "kicad"
PROJECT_NAME = "esp32_desk_copilot"
KICAD_STEM = KICAD_BUILD / PROJECT_NAME
ZIP_PATH = BUILD / f"{PROJECT_NAME}_kicad.zip"
PREVIEW_TOP = BUILD / "preview_top.png"
PREVIEW_BOTTOM = BUILD / "preview_bottom.png"
PREVIEW_3D = BUILD / "preview_3d.png"
PIN_HEADER = ROOT / "firmware" / "generated" / "pins_config.h"
ESPHOME_YAML = ROOT / "firmware" / "esphome" / "desk_copilot.yaml"

KICAD_SCH_VERSION = "20231120"
KICAD_PCB_VERSION = "20240108"
KICAD_PROJECT_VERSION = "20231120"


def load_spec(path: Path = SPEC_PATH) -> dict[str, Any]:
    """Load YAML and fail loudly on JSON-schema errors."""
    path = Path(path)
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a mapping at its root")
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(data), key=lambda e: list(e.path))
    if errors:
        lines = []
        for err in errors:
            where = "/".join(map(str, err.path)) or "<root>"
            lines.append(f"{where}: {err.message}")
        raise ValueError(f"hardware schema validation failed:\n" + "\n".join(lines))
    return data


def project(spec: dict[str, Any]) -> dict[str, Any]:
    return spec["project"]


def components(spec: dict[str, Any], *, include_holes: bool = True) -> list[dict[str, Any]]:
    rows = spec["components"]
    if include_holes:
        return rows
    return [c for c in rows if not c.get("exclude_bom")]


def component_by_ref(spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["ref"]: c for c in components(spec)}


def net_names(spec: dict[str, Any]) -> list[str]:
    return [n["name"] for n in spec["electrical"]["nets"]]


def connection_map(spec: dict[str, Any]) -> dict[tuple[str, str], str]:
    return {(c["component"], str(c["pin"])): c["net"] for c in spec["electrical"]["connections"]}


def kicad_pad_number(pad: dict[str, Any]) -> str:
    """Return the pad number emitted to KiCad PCB/schematic (supports multi-pad thermal/shield pins)."""
    return str(pad["kicad_pad_number"]) if "kicad_pad_number" in pad else str(pad["number"])


def kicad_connection_map(spec: dict[str, Any]) -> dict[tuple[str, str], str]:
    """Map (ref, kicad_pad_number) -> net, collapsing multi-pad thermal/shield pins onto one schematic pin."""
    conns = connection_map(spec)
    out: dict[tuple[str, str], str] = {}
    for comp in components(spec):
        ref = comp["ref"]
        for pad in comp["pads"]:
            net = conns.get((ref, str(pad["number"])))
            knum = kicad_pad_number(pad)
            if net is None or knum == "":
                continue
            prev = out.get((ref, knum))
            if prev is not None and prev != net:
                raise ValueError(f"{ref} KiCad pad {knum!r} maps to conflicting nets {prev} vs {net}")
            out[(ref, knum)] = net
    return out


def pin_connections(spec: dict[str, Any]) -> list[dict[str, str]]:
    return [
        {"component": c["component"], "pin": str(c["pin"]), "net": c["net"]}
        for c in spec["electrical"]["connections"]
    ]


def validate_structure(spec: dict[str, Any]) -> None:
    """Cross-reference checks not expressible in JSON Schema."""
    cmap = component_by_ref(spec)
    nets = set(net_names(spec))
    seen_refs: set[str] = set()
    errors: list[str] = []
    for c in components(spec):
        ref = c["ref"]
        if ref in seen_refs:
            errors.append(f"duplicate component ref {ref}")
        seen_refs.add(ref)
        pins = [str(p["number"]) for p in c["pads"]]
        if len(pins) != len(set(pins)):
            errors.append(f"{ref}: duplicate pad number")
        for p in c["pads"]:
            for key in ("x_mm", "y_mm"):
                if abs(float(p[key])) > max(c["width_mm"], c["height_mm"]) + 2:
                    errors.append(f"{ref}.{p['number']}: {key} is implausibly far outside footprint")
    for conn in spec["electrical"]["connections"]:
        if conn["component"] not in cmap:
            errors.append(f"connection references unknown component {conn['component']}")
        if conn["net"] not in nets:
            errors.append(f"connection references undeclared net {conn['net']}")
        if conn["component"] in cmap:
            pins = {str(p["number"]) for p in cmap[conn["component"]]["pads"]}
            if str(conn["pin"]) not in pins:
                errors.append(f"{conn['component']}: connection references unknown pin {conn['pin']}")
    if errors:
        raise ValueError("hardware structural validation failed:\n" + "\n".join(errors))
    # A pad can only have one legal net.
    dup: dict[tuple[str, str], set[str]] = defaultdict(set)
    for conn in spec["electrical"]["connections"]:
        dup[(conn["component"], str(conn["pin"]))].add(conn["net"])
    multiple = {k: v for k, v in dup.items() if len(v) > 1}
    if multiple:
        raise ValueError(f"pads assigned to multiple nets: {multiple}")
    for c in components(spec, include_holes=False):
        for p in c["pads"]:
            if p.get("plated", False) and (c["ref"], str(p["number"])) not in dup:
                # Through-hole pads may intentionally have no electrical net only for mounting.
                if not c["ref"].startswith("H"):
                    errors.append(f"{c['ref']}.{p['number']}: plated pad has no net")
    if errors:
        raise ValueError("hardware electrical structure validation failed:\n" + "\n".join(errors))


def bom_rows(spec: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for c in components(spec, include_holes=False):
        if c.get("exclude_bom"):
            continue
        rows.append({
            "Ref": c["ref"],
            "Qty": "1",
            "Value": c["value"],
            "Footprint": c["footprint"],
            "Side": c["side"],
            "Notes": c.get("bom_note", ""),
        })
    return rows


def write_bom(spec: dict[str, Any], path: Path = BUILD / "BOM.csv") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=spec["bom"]["columns"])
        writer.writeheader()
        for row in bom_rows(spec):
            writer.writerow({k: row.get(k, "") for k in writer.fieldnames})
    return path


# ---------------------------------------------------------------------------
# geometry helpers


def rotated_point(x: float, y: float, angle_deg: float) -> tuple[float, float]:
    """Rotate local KiCad coordinates counter-clockwise."""
    if not angle_deg:
        return x, y
    a = math.radians(angle_deg)
    return x * math.cos(a) + y * math.sin(a), -x * math.sin(a) + y * math.cos(a)


def pad_center(comp: dict[str, Any], pad: dict[str, Any]) -> tuple[float, float]:
    dx, dy = rotated_point(float(pad["x_mm"]), float(pad["y_mm"]), float(comp.get("rotation_deg", 0)))
    return float(comp["x_mm"]) + dx, float(comp["y_mm"]) + dy


def component_bbox(comp: dict[str, Any], margin: float | None = None) -> dict[str, float]:
    m = float(comp.get("courtyard_mm", 0.0) if margin is None else margin)
    w, h = float(comp["width_mm"]) + 2 * m, float(comp["height_mm"]) + 2 * m
    cx, cy = float(comp["x_mm"]), float(comp["y_mm"])
    rot = abs(float(comp.get("rotation_deg", 0))) % 180
    if rot == 90:
        w, h = h, w
    return {"x1": cx - w / 2, "y1": cy - h / 2, "x2": cx + w / 2, "y2": cy + h / 2}


def rects_overlap(a: dict[str, float], b: dict[str, float], gap: float = 0.0) -> bool:
    return not (
        a["x2"] + gap <= b["x1"]
        or b["x2"] + gap <= a["x1"]
        or a["y2"] + gap <= b["y1"]
        or b["y2"] + gap <= a["y1"]
    )


def point_in_rect(x: float, y: float, r: dict[str, float]) -> bool:
    return r["x1"] <= x <= r["x2"] and r["y1"] <= y <= r["y2"]


def rect_in_rect(inner: dict[str, float], outer: dict[str, float]) -> bool:
    return inner["x1"] >= outer["x1"] and inner["x2"] <= outer["x2"] and inner["y1"] >= outer["y1"] and inner["y2"] <= outer["y2"]


def segment_bbox(x1: float, y1: float, x2: float, y2: float, width: float = 0) -> dict[str, float]:
    return {"x1": min(x1, x2) - width / 2, "y1": min(y1, y2) - width / 2, "x2": max(x1, x2) + width / 2, "y2": max(y1, y2) + width / 2}


# ---------------------------------------------------------------------------
# KiCad s-expression writer and parser

class SNode(list):
    """A KiCad s-expression list: first item is usually the atom/keyword."""


def atom(v: Any) -> str:
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return f"{v:.6f}".rstrip("0").rstrip(".")
    return str(v)


def sexpr(value: Any, indent: int = 0) -> str:
    pad = "\t" * indent
    if isinstance(value, SNode):
        if not value:
            return pad + "()"
        head = atom(value[0])
        # Keep compact scalar-only leaf nodes on one line, like KiCad.
        if all(not isinstance(x, (SNode, list)) for x in value[1:]):
            return pad + "(" + " ".join([head] + [atom(x) for x in value[1:]]) + ")"
        parts = [pad + "(" + head]
        for x in value[1:]:
            parts.append(sexpr(x, indent + 1))
        parts.append(pad + ")")
        return "\n".join(parts)
    if isinstance(value, (list, tuple)):
        return " ".join(atom(x) for x in value)
    return pad + atom(value)


def q(s: Any) -> str:
    """Quote a KiCad string atom."""
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def uid() -> str:
    return str(uuid.uuid4())


_TOKEN_RE = re.compile(r'\s*(?:(\()|(\))|("(?:\\.|[^"\\])*")|([^\s()]+))', re.S)


def parse_sexpr(text: str) -> SNode:
    stack: list[SNode] = []
    root: SNode | None = None
    pos = 0
    n = len(text)
    while pos < n:
        m = _TOKEN_RE.match(text, pos)
        if not m:
            if text[pos:].strip():
                raise ValueError(f"invalid s-expression near offset {pos}")
            break
        pos = m.end()
        lp, rp, quoted, bare = m.groups()
        if lp:
            node = SNode()
            if stack:
                stack[-1].append(node)
            else:
                root = node
            stack.append(node)
        elif rp:
            if not stack:
                raise ValueError("unbalanced ')' in s-expression")
            stack.pop()
        else:
            token = quoted if quoted is not None else bare
            if token is None:
                continue
            if quoted is not None:
                token = bytes(token[1:-1], "utf-8").decode("unicode_escape")
            if not stack:
                raise ValueError(f"atom outside list: {token}")
            stack[-1].append(token)
    if stack:
        raise ValueError(f"unclosed s-expression ({len(stack)} open)")
    if root is None:
        raise ValueError("empty s-expression")
    return root


def child(node: Sequence[Any], key: str) -> SNode | None:
    for item in node[1:]:
        if isinstance(item, SNode) and item and item[0] == key:
            return item
    return None


def children(node: Sequence[Any], key: str) -> list[SNode]:
    return [item for item in node[1:] if isinstance(item, SNode) and item and item[0] == key]


def walk(node: Any, key: str | None = None) -> Iterator[SNode]:
    if isinstance(node, SNode):
        if key is None or (node and node[0] == key):
            yield node
        for item in node[1:]:
            yield from walk(item, key)


def get_at(node: Sequence[Any]) -> tuple[float, float, float]:
    a = child(node, "at")
    if not a or len(a) < 3:
        return 0.0, 0.0, 0.0
    return float(a[1]), float(a[2]), float(a[3]) if len(a) > 3 else 0.0


def get_property(node: Sequence[Any], key: str) -> str | None:
    for p in children(node, "property"):
        if len(p) >= 3 and p[1] == key:
            return str(p[2])
    return None


def get_net(node: Sequence[Any]) -> str | None:
    """Read both KiCad net forms: ``(net 3 "GND")`` and ``(net "GND")``."""
    n = child(node, "net")
    if not n or len(n) < 2:
        return None
    if len(n) >= 3:
        return str(n[2])
    return str(n[1])


def get_layers(node: Sequence[Any]) -> list[str]:
    layers = child(node, "layer")
    if layers and len(layers) > 1:
        return [str(x) for x in layers[1:]]
    layers = child(node, "layers")
    if layers:
        return [str(x) for x in layers[1:]]
    return []


def pcb_summary(path: Path) -> dict[str, Any]:
    """Parse generated PCB into stable, testable primitives."""
    root = parse_sexpr(Path(path).read_text(encoding="utf-8"))
    if root[0] != "kicad_pcb":
        raise ValueError(f"{path} is not a kicad_pcb file")
    nets: dict[int, str] = {}
    for n in children(root, "net"):
        if len(n) >= 3 and str(n[1]).isdigit():
            nets[int(n[1])] = str(n[2])
    footprints: list[dict[str, Any]] = []
    for fp in children(root, "footprint"):
        x, y, angle = get_at(fp)
        pads = []
        for pad in children(fp, "pad"):
            if len(pad) < 4:
                continue
            px, py, pangle = get_at(pad)
            dx, dy = rotated_point(px, py, angle)
            psize = child(pad, "size")
            pw = float(psize[1]) if psize and len(psize) > 2 else 0.0
            ph = float(psize[2]) if psize and len(psize) > 2 else 0.0
            if abs(pangle) % 180 == 90:
                pw, ph = ph, pw
            drill = child(pad, "drill")
            plated = str(pad[2]) != "np_thru_hole"
            if drill and len(drill) > 1 and str(drill[1]) == "no":
                plated = False
            pads.append({
                "number": str(pad[1]),
                "x": x + dx,
                "y": y + dy,
                "w": pw,
                "h": ph,
                "net": get_net(pad),
                "layers": get_layers(pad),
                "plated": plated,
                "hole": float(drill[1]) if drill and len(drill) > 1 and str(drill[1]) != "no" else None,
            })
        footprints.append({
            "ref": get_property(fp, "Reference"),
            "value": get_property(fp, "Value"),
            "footprint": str(fp[1]) if len(fp) > 1 else "",
            "x": x,
            "y": y,
            "angle": angle,
            "layer": str(child(fp, "layer")[1]) if child(fp, "layer") else "",
            "pads": pads,
        })
    tracks = []
    for seg in children(root, "segment"):
        start, end = child(seg, "start"), child(seg, "end")
        if start and end:
            tracks.append({"x1": float(start[1]), "y1": float(start[2]), "x2": float(end[1]), "y2": float(end[2]),
                           "width": float(child(seg, "width")[1]) if child(seg, "width") else 0.0,
                           "layer": get_layers(seg)[0] if get_layers(seg) else "", "net": get_net(seg)})
    vias = []
    for via in children(root, "via"):
        x, y, _ = get_at(via)
        vias.append({"x": x, "y": y, "size": float(child(via, "size")[1]), "drill": float(child(via, "drill")[1]), "net": get_net(via)})
    zones = []
    for zone in children(root, "zone"):
        poly = child(zone, "polygon")
        pts = child(poly, "pts") if poly else None
        coords = []
        if pts:
            for xy in children(pts, "xy"):
                coords.append((float(xy[1]), float(xy[2])))
        net_name = child(zone, "net_name")
        zone_net = str(net_name[1]) if net_name and len(net_name) > 1 else get_net(zone)
        zones.append({"net": zone_net, "layers": get_layers(zone), "points": coords, "keepout": child(zone, "keepout") is not None})
    graphics = []
    for key in ("gr_line", "gr_arc", "gr_rect", "gr_circle", "gr_poly"):
        for g in children(root, key):
            graphics.append({"kind": key, "layer": get_layers(g)[0] if get_layers(g) else "",
                             "node": g})
    return {"root": root, "nets": nets, "footprints": footprints, "segments": tracks, "vias": vias, "zones": zones, "graphics": graphics}


def find_kicad_cli() -> Path | None:
    env = __import__("os").environ.get("KICAD_CLI")
    if env:
        candidate = Path(env)
        return candidate if candidate.is_file() else None
    candidates = [
        Path("/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"),
        Path(shutil.which("kicad-cli") or ""),
    ]
    for p in candidates:
        if p and p.is_file():
            return p
    return None


def run_kicad_cli(cli: Path, *args: str, cwd: Path = ROOT, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(cli), *args], cwd=cwd, text=True, capture_output=True, timeout=timeout)


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
