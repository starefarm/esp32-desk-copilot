#!/usr/bin/env python3
"""Generate BOM.csv and a true-scale 1:1 mechanical fit-check PDF."""
from __future__ import annotations

import csv
import io
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from common import BUILD, ROOT, components, component_bbox, load_spec, validate_structure, write_bom

PDF_PATH = BUILD / "fit_check_1to1.pdf"
BOM_PNG = BUILD / "bom_table.png"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
    ]
    for p in candidates:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def pdf_text(c: canvas.Canvas, x: float, y: float, text: str, size: float = 7, bold: bool = False, align: str = "left") -> None:
    c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
    if align == "center":
        c.drawCentredString(x, y, text)
    elif align == "right":
        c.drawRightString(x, y, text)
    else:
        c.drawString(x, y, text)


def draw_board(c: canvas.Canvas, spec: dict, ox: float, oy: float) -> None:
    """Draw the board at exactly 1 mm = 1 pt / 2.834645669 (true 1:1)."""
    s = mm
    w, h = spec["board"]["width_mm"] * s, spec["board"]["height_mm"] * s
    r = spec["board"]["corner_radius_mm"] * s

    def X(v: float) -> float:
        return ox + v * s

    def Y(v: float) -> float:
        return oy + (spec["board"]["height_mm"] - v) * s

    # Board outline including the left-edge 2.0 mm thermal U-slot notch
    th = spec["keepouts"]["thermal"]
    slot = th["slot"]
    bw = spec["board"]["width_mm"]
    bh = spec["board"]["height_mm"]
    rc = spec["board"]["corner_radius_mm"]
    c.saveState()
    c.setLineWidth(1.0)
    p = c.beginPath()
    p.moveTo(X(rc), Y(0))
    p.lineTo(X(bw - rc), Y(0))
    p.arcTo(X(bw - 2 * rc), Y(0), X(bw), Y(2 * rc), startAng=90, extent=-90)
    p.lineTo(X(bw), Y(bh - rc))
    p.arcTo(X(bw - 2 * rc), Y(bh - 2 * rc), X(bw), Y(bh), startAng=0, extent=-90)
    p.lineTo(X(rc), Y(bh))
    p.arcTo(X(0), Y(bh - 2 * rc), X(2 * rc), Y(bh), startAng=270, extent=-90)
    p.lineTo(X(0), Y(slot["y2_mm"]))
    p.lineTo(X(slot["x2_mm"]), Y(slot["y2_mm"]))
    p.lineTo(X(slot["x2_mm"]), Y(slot["y1_mm"]))
    p.lineTo(X(0), Y(slot["y1_mm"]))
    p.lineTo(X(0), Y(rc))
    p.arcTo(X(0), Y(0), X(2 * rc), Y(2 * rc), startAng=180, extent=-90)
    c.drawPath(p, fill=0, stroke=1)
    c.restoreState()

    ant = spec["keepouts"]["antenna"]
    c.saveState()
    c.setFillColorRGB(0.96, 0.35, 0.35, alpha=0.18)
    c.setStrokeColorRGB(0.9, 0.2, 0.2)
    c.setDash(2, 2)
    c.rect(X(ant["x1_mm"]), Y(ant["y2_mm"]), (ant["x2_mm"] - ant["x1_mm"]) * s, (ant["y2_mm"] - ant["y1_mm"]) * s, fill=1, stroke=1)
    pdf_text(c, X(0.7), Y(5.1), "ANTENNA KEEP-OUT  Y=0..6 mm", 6.2, True)
    c.restoreState()

    c.saveState()
    c.setStrokeColorRGB(0, 0, 0)
    c.setDash(3, 2)
    c.rect(X(th["island"]["x1_mm"]), Y(th["island"]["y2_mm"]), (th["island"]["x2_mm"] - th["island"]["x1_mm"]) * s, (th["island"]["y2_mm"] - th["island"]["y1_mm"]) * s, fill=0, stroke=1)
    pdf_text(c, X(slot["x2_mm"] / 2.0), Y(slot["y2_mm"] - 0.55), "THERMAL SLOT 2.0 mm", 5.2, True, "center")
    c.restoreState()

    radar = spec["mechanical"]["radar"]["draft_envelope"]
    c.saveState()
    c.setStrokeColorRGB(0.7, 0.1, 0.7)
    c.setDash(3, 2)
    c.rect(X(radar["x1_mm"]), Y(radar["y2_mm"]),
           (radar["x2_mm"] - radar["x1_mm"]) * s,
           (radar["y2_mm"] - radar["y1_mm"]) * s, fill=0, stroke=1)
    pdf_text(c, X(radar["x1_mm"]) + 1.0, Y(radar["y2_mm"]) + 2.3,
             "BACK: HLK-LD2410C 16 x 22 mm", 5.5, True)
    c.restoreState()

    for comp in components(spec):
        b = component_bbox(comp)
        # Footprint envelope and courtyard
        c.saveState()
        c.setLineWidth(0.65)
        if comp.get("exclude_bom"):
            c.setStrokeColorRGB(0.15, 0.15, 0.15)
            c.circle(X(comp["x_mm"]), Y(comp["y_mm"]), comp["width_mm"] * s / 2, fill=0, stroke=1)
        else:
            c.setStrokeColorRGB(0.1, 0.35, 0.7)
            c.rect(X(b["x1"]), Y(b["y2"]), (b["x2"] - b["x1"]) * s, (b["y2"] - b["y1"]) * s, fill=0, stroke=1)
        comp_rot = abs(float(comp.get("rotation_deg", 0))) % 180
        for pad in comp["pads"]:
            from common import pad_center
            px, py = pad_center(comp, pad)
            pw, ph = float(pad["w_mm"]), float(pad["h_mm"])
            if comp_rot == 90:
                pw, ph = ph, pw
            c.setFillColorRGB(0.75, 0.75, 0.78)
            if pad.get("shape") == "circle":
                c.circle(X(px), Y(py), max(pw, ph) * s * 0.5, fill=1, stroke=0)
            else:
                c.rect(X(px - pw / 2), Y(py + ph / 2), pw * s, ph * s, fill=1, stroke=0)
        pdf_text(c, X(comp["x_mm"]), Y(comp["y_mm"]) + 2.0, comp["ref"], 5.6, True, "center")
        c.restoreState()


def main() -> None:
    spec = load_spec()
    validate_structure(spec)
    BUILD.mkdir(parents=True, exist_ok=True)
    bom_path = write_bom(spec)
    c = canvas.Canvas(str(PDF_PATH), pagesize=A4, pageCompression=1)
    page_w, page_h = A4
    margin = 13 * mm
    left = page_w * 0.12
    top = page_h - 20 * mm

    # Header
    pdf_text(c, margin, page_h - 16 * mm, "ESP32 Desk Copilot — Mechanical / Fit Check", 15, True)
    pdf_text(c, margin, page_h - 22 * mm, "TRUE SCALE 1:1 — print at 100%, do not use “fit to page”", 8.4, True)
    pdf_text(c, margin, page_h - 28 * mm, "Board: 28.0 × 50.0 mm · 2 layers · 1.6 mm · R2.5 · M2", 7.2)

    board_scale = mm
    board_w = spec["board"]["width_mm"] * board_scale
    board_h = spec["board"]["height_mm"] * board_scale
    ox = (page_w - board_w) / 2
    oy = page_h - 38 * mm - board_h
    c.setStrokeColorRGB(0.4, 0.4, 0.4)
    c.setLineWidth(0.4)
    c.rect(ox - 3 * mm, oy - 3 * mm, board_w + 6 * mm, board_h + 6 * mm, fill=0, stroke=1)
    draw_board(c, spec, ox, oy)
    pdf_text(c, ox - 3 * mm, oy - 7 * mm, "TOP VIEW / COMPONENT ENVELOPE", 7, True)

    # Print ruler: 30 mm, marked in 1 mm ticks and 5 mm major ticks.
    rx = margin
    ry = 26 * mm
    pdf_text(c, rx, ry + 8 * mm, "PRINT CALIBRATION RULER — exact 30 mm", 8, True)
    c.setLineWidth(0.6)
    c.line(rx, ry, rx + 30 * mm, ry)
    for i in range(31):
        length = 4.0 if i % 5 == 0 else (2.2 if i % 1 == 0 else 2.2)
        c.line(rx + i * mm, ry, rx + i * mm, ry + length)
    c.line(rx, ry + 4.2, rx + 5 * mm, ry + 4.2)
    c.line(rx + 5 * mm, ry + 4.2, rx + 5 * mm, ry)
    pdf_text(c, rx + 15 * mm, ry - 5 * mm, "30 mm", 9, True, "center")
    pdf_text(c, rx, ry - 13 * mm, "Print check: measure the line above. It must read 30 mm before trusting this sheet.", 7)
    pdf_text(c, rx, ry - 17 * mm, "If it is not exactly 30 mm, reprint at 100% / select actual size.", 7)

    # Board notes and BOM summary
    right_x = page_w * 0.63
    yy = page_h - 44 * mm
    pdf_text(c, right_x, yy, "ASSEMBLY NOTES", 9, True)
    yy -= 7 * mm
    notes = [
        "Front side: single-side SMT assembly.",
        "J2 is a 1×5 back-side 2.54 mm header.",
        "J2 pin order: TX / RX / OUT / GND / 5V.",
        "AHT20 U3 at 0x38; BMP280 U4 at 0x77.",
        "BMP280 CSB and SDO tied to 3V3.",
        "Bottom mounting holes H3/H4 are above",
        "the thermal slot, not over the island.",
        "Antenna keep-out Y=0..6 mm has no copper,",
        "tracks, vias, or back-side obstruction.",
    ]
    for note in notes:
        pdf_text(c, right_x, yy, "• " + note, 6.5)
        yy -= 4.2 * mm

    yy -= 3 * mm
    pdf_text(c, right_x, yy, f"BOM: {bom_path.relative_to(ROOT)}", 7, True)

    c.showPage()
    c.save()
    print(f"generated {bom_path.relative_to(ROOT)}")
    print(f"generated {PDF_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
