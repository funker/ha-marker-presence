#!/usr/bin/env python3
"""Creates a printable PDF with one ArUco marker per A4 page.

Usage: python3 marker_sheet.py out.pdf "1=Restmüll" "2=Bio" "3=Wertstoff" "4=Papier"
Requires: pip install opencv-python-headless reportlab
"""
import sys

import cv2
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.pdfgen import canvas

DICT = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
SIZE = 15 * cm   # black square
QUIET = 2.5 * cm  # white border (one cell), must stay on the label


def main(out: str, entries: list[str]):
    width, height = A4
    c = canvas.Canvas(out, pagesize=A4)
    c.setTitle("Marker Presence – ArUco 4x4_50")
    cell = SIZE / 6
    for entry in entries:
        mid, _, name = entry.partition("=")
        mid = int(mid)
        bits = cv2.aruco.generateImageMarker(DICT, mid, 6)  # 6x6 incl. black border
        x0 = (width - SIZE) / 2
        y0 = height - 2.5 * cm - QUIET - SIZE
        c.setDash(4, 4)
        c.setLineWidth(0.5)
        c.setStrokeGray(0.6)
        c.rect(x0 - QUIET, y0 - QUIET, SIZE + 2 * QUIET, SIZE + 2 * QUIET)
        c.setDash()
        c.setFillGray(0)
        for r in range(6):
            for k in range(6):
                if bits[r, k] == 0:
                    c.rect(x0 + k * cell, y0 + (5 - r) * cell, cell + 0.3, cell + 0.3, stroke=0, fill=1)
        c.setFont("Helvetica-Bold", 28)
        c.drawCentredString(width / 2, y0 - QUIET - 1.6 * cm, f"{mid} · {name}")
        c.setFont("Helvetica", 11)
        c.setFillGray(0.3)
        lines = [
            f"Marker {mid} (ArUco DICT_4X4_50).",
            "Print at 100 % (no 'fit to page'). Black square = 15 cm.",
            "Cut along the dashed line, keep the white border.",
            "Protect with matte foil (glossy laminate reflects IR light at night).",
        ]
        for i, line in enumerate(lines):
            c.drawCentredString(width / 2, y0 - QUIET - 2.6 * cm - i * 0.55 * cm, line)
        c.showPage()
    c.save()


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2:])
