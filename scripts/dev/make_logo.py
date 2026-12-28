#!/usr/bin/env python3
"""Draws docs/img/logo.svg: a red dwarf whose corona has one ray per Qwen3-Next layer.

48 rays clockwise from the top, layer 0 first. The 12 full-attention layers (3, 7, ..., 47) are long and red, the
36 Gated DeltaNet layers short and slate. The disc has limb darkening, as a real star does. One file for GitHub's
light and dark themes: every color reads on both backgrounds.

Also docs/img/icon.svg, for 32 pixels and below, where the short rays run together: the 12 long rays only, thicker.
"""
import math
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "docs" / "img" / "logo.svg"
C, R_STAR = 120.0, 50.0
rays = []
for layer in range(48):
    a = math.radians(layer * 7.5 - 90 + 3.75)
    attention = layer % 4 == 3
    r0, r1 = (62.0, 96.0) if attention else (66.0, 82.0)
    x0, y0 = C + r0 * math.cos(a), C + r0 * math.sin(a)
    x1, y1 = C + r1 * math.cos(a), C + r1 * math.sin(a)
    cls = "a" if attention else "d"
    rays.append(f'<line class="{cls}" x1="{x0:.2f}" y1="{y0:.2f}" x2="{x1:.2f}" y2="{y1:.2f}"/>')

svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 240" width="240" height="240" role="img"
     aria-label="Red Lite: a red dwarf star with 48 rays, one per layer of Qwen3-Next">
  <defs>
    <radialGradient id="limb" cx="0.46" cy="0.44" r="0.58">
      <stop offset="0" stop-color="#FFB070"/>
      <stop offset="0.55" stop-color="#F2542D"/>
      <stop offset="1" stop-color="#9E1F1A"/>
    </radialGradient>
  </defs>
  <style>
    line {{ stroke-linecap: round; }}
    .d {{ stroke: #8C88A3; stroke-width: 3.2; }}
    .a {{ stroke: #F2542D; stroke-width: 4.4; }}
  </style>
  {chr(10).join("  " + r for r in rays).strip()}
  <circle cx="{C}" cy="{C}" r="{R_STAR}" fill="url(#limb)"/>
</svg>
'''
OUT.write_text(svg)

long_rays = []
for k in range(12):
    a = math.radians(k * 30 - 90)
    long_rays.append(f'<line x1="{C + 84 * math.cos(a):.1f}" y1="{C + 84 * math.sin(a):.1f}" '
                     f'x2="{C + 112 * math.cos(a):.1f}" y2="{C + 112 * math.sin(a):.1f}"/>')
defs = svg[svg.index("  <defs>"):svg.index("</defs>") + len("</defs>")]
ICON = OUT.with_name("icon.svg")
ICON.write_text(f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 240" width="240" height="240" role="img"
     aria-label="Red Lite">
{defs}
  <g stroke="#F2542D" stroke-width="14" stroke-linecap="round">
    {(chr(10) + "    ").join(long_rays)}
  </g>
  <circle cx="{C}" cy="{C}" r="62" fill="url(#limb)"/>
</svg>
''')
print(OUT, ICON)
