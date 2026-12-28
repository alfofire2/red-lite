#!/usr/bin/env python3
"""Draws the logo: the R of Red Lite, whose bowl is the red dwarf. Two flat colors, no gradient.

docs/img/logo.svg          dark letter, for light backgrounds
docs/img/logo-on-dark.svg  light letter, for dark backgrounds
docs/img/icon.svg          on its own dark tile, for a browser tab of either theme

Usage: python3 scripts/dev/make_logo.py
"""
import math
from pathlib import Path

IMG = Path(__file__).resolve().parents[2] / "docs" / "img"
CX, CY, STAR, GAP = 141, 86, 62, 11      # the star, and the gap around it
RED, INK, PAPER, TILE = "#F2452D", "#14182A", "#E9EBF4", "#141A30"


def letter() -> str:
    """The stem and the leg, cut by a circle GAP wider than the star."""
    r = STAR + GAP
    y0 = CY - math.sqrt(r * r - (87 - CX) ** 2)             # where the cut meets the stem's right edge
    n = math.hypot(203 - 112, 216 - 110)
    ux, uy = (203 - 112) / n, (216 - 110) / n               # the leg's upper edge, (112,110)-(203,216)
    b = (112 - CX) * ux + (110 - CY) * uy
    t = -b + math.sqrt(b * b - (112 - CX) ** 2 - (110 - CY) ** 2 + r * r)      # where the cut meets that edge
    x1, y1 = 112 + t * ux, 110 + t * uy
    return f"M37 24H87V{y0:.2f}A{r} {r} 0 0 0 {x1:.2f} {y1:.2f}L203 216H131L87 165V216H37z"


def mark(ink: str) -> str:
    return f'<path fill="{ink}" d="{letter()}"/>\n  <circle cx="{CX}" cy="{CY}" r="{STAR}" fill="{RED}"/>'


def svg(body: str) -> str:
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 240" width="240" height="240" role="img"\n'
            f'     aria-label="Red Lite: the letter R, its bowl a red dwarf star">\n  {body}\n</svg>\n')


for name, body in (("logo", mark(INK)), ("logo-on-dark", mark(PAPER)),
                   ("icon", f'<rect width="240" height="240" rx="54" fill="{TILE}"/>\n  '
                            f'<g transform="translate(24 24) scale(.8)">{mark(PAPER)}</g>')):
    (IMG / f"{name}.svg").write_text(svg(body))
    print(IMG / f"{name}.svg")
