#!/usr/bin/env python3
"""A print of the map for a small frame (8 x 10 in, the opening of an 11 x 14 in frame with a mat): one dot per study, one line per
citation between two studies of the collection. source/map/cites.json holds the citations ([citing, cited], from the open reference
lists of OpenAlex, December 2026).

    python3 tools/build_page.py && python3 tools/build_citation_poster.py OUT.html      then print OUT.html to PDF (8 x 10 in)"""
import json
import re
import sys
from html import escape as esc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_map as M

HERE = Path(__file__).resolve().parent.parent
_argv, sys.argv = sys.argv, [sys.argv[0], "/dev/null"]
from build_poster import dark, img                                              # the same colors and logos as the large poster
sys.argv = _argv
D = json.loads(re.search(r'id="catalog-data"[^>]*>(.*?)</script>', (HERE / "dist/artifact.html").read_text(encoding="utf-8"), re.S).group(1))
ST = D["studies"]
W, H, SIDE, TOP, FOOT = 2400, 3000, 150, 400, 330                                # 300 units an inch; the mat covers about 75 on each side
m, _ = M.layout(ST, "tall", size=(W - 2 * SIDE, H - TOP - FOOT, 34.5, 26, 47))
at = {s["id"]: i for i, s in enumerate(ST)}
E = [(at[a], at[b]) for a, b in json.loads((HERE / "source/map/cites.json").read_text()) if a in at and b in at]
got, any_ = [0] * len(ST), [0] * len(ST)
for a, b in E:
    got[b] += 1
    any_[a] += 1
    any_[b] += 1
T, XY, K = m["tasks"], m["xy"], m["task"]
col = [dark(t["color"]) for t in T]
o = [f'<g transform="translate({SIDE} {TOP})">']
o += [f'<circle cx="{t["x"]}" cy="{t["y"]}" r="{t["r"]}" fill="{t["color"]}" fill-opacity=".09"/>' for t in T]
o.append('<g fill="none" stroke-linecap="round">')
for a, b in sorted(E, key=lambda e: K[e[0]] == K[e[1]]):
    (x1, y1), (x2, y2) = XY[a], XY[b]
    k = .16
    o.append(f'<path d="M{x1} {y1}Q{(x1 + x2) / 2 - (y2 - y1) * k:.1f} {(y1 + y2) / 2 + (x2 - x1) * k:.1f} {x2} {y2}" stroke="{col[K[a]]}" stroke-width="{1.9 if K[a] == K[b] else 1.7}" stroke-opacity="{.36 if K[a] == K[b] else .3}"/>')
o.append("</g>")
for i in sorted(range(len(ST)), key=lambda i: got[i]):
    x, y = XY[i]
    o.append(f'<circle cx="{x}" cy="{y}" r="{min(17, 6.5 + 2.1 * got[i] ** .5):.1f}" fill="{col[K[i]]}" fill-opacity="{1 if any_[i] else .38}"/>')
for t in T:
    q = t["name"].split("|")
    for j, s in enumerate(q):
        o.append(f'<text x="{t["x"]}" y="{t["y"] - t["r"] - 14 - 47 * 1.08 * (len(q) - 1 - j):.1f}" text-anchor="middle" font-size="44" font-weight="700" fill="{dark(t["color"])}" stroke="#fff" stroke-width="9" paint-order="stroke" stroke-linejoin="round">{esc(s)}</text>')
o.append("</g>")
used = sum(1 for v in any_ if v)
head = (f'<text x="{W / 2}" y="222" text-anchor="middle" font-size="100" font-weight="800" letter-spacing="-2.4" fill="#202124">Open data for <tspan fill="#b8022b">motor control</tspan> and <tspan fill="#b8022b">motor learning</tspan></text>'
        f'<text x="{W / 2}" y="300" text-anchor="middle" font-size="46" fill="#4a4b4f">{len(ST):,} studies with public data. Each line is one study citing another.</text>')
foot = (img("openmotor_logo.png", SIDE, H - 226, 74, 400) + img("pil_logo.png", SIDE + 480, H - 240, 100, 500) + img("cmu_wordmark.png", SIDE + 790, H - 227, 74, 500)
        + f'<text x="{W - SIDE}" y="{H - 192}" text-anchor="end" font-size="38" font-weight="600" fill="#202124">physicalintelligencelab.github.io/openmotor</text>'
        + f'<text x="{W - SIDE}" y="{H - 146}" text-anchor="end" font-size="30" fill="#6f7074">{len(E):,} citations (OpenAlex, {sys.argv[2] if len(sys.argv) > 2 else "December 2026"}). Larger dots are cited more often.</text>')
Path(sys.argv[1]).write_text('<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Source+Sans+3:wght@400;600;700;800&display=block">'
                             '<style>@page{size:8in 10in;margin:0}html,body{margin:0;background:#fff}svg{display:block;width:8in;height:10in;font-family:"Source Sans 3",sans-serif}</style>'
                             f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}">' + head + "".join(o) + foot + "</svg>", encoding="utf-8")
C = [(t["x"], t["y"], t["r"]) for t in T]
print(len(ST), "dots,", len(E), "citations,", used, "studies in one; closest circles", round(min(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** .5 - a[2] - b[2] for i, a in enumerate(C) for b in C[:i]), 1), "top", [ST[i]["label"] for i in sorted(range(len(ST)), key=lambda i: -got[i])[:4]])
