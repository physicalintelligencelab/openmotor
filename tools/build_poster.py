"""A wall poster of the map of studies, 36 x 24 inches: every dot carries the first author and year of its study.

    python3 -I tools/build_page.py && python3 tools/build_poster.py OUT.html      then print OUT.html to PDF at 36 x 24 in
"""
import base64
import html
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "tools"))
import build_map as M  # noqa: E402

D = json.loads(re.search(r'id="catalog-data"[^>]*>(.*?)</script>', (HERE / "dist/artifact.html").read_text(encoding="utf-8"), re.S).group(1))
ST = D["studies"]
W, H, TOP, FOOT, SIDE = 3600, 2400, 350, 232, 70
m, _ = M.layout(ST, "wide", size=(W - 2 * SIDE, H - TOP - FOOT, 42.5, 33, 43))
esc = html.escape


def dark(c, f=.9):
    v = [int(c[i:i + 2], 16) for i in (1, 3, 5)]
    y = .3 * v[0] + .59 * v[1] + .11 * v[2]
    f = f if y < 125 else f * 125 / y                                 # names in white stay readable on the light colors
    return "#%02x%02x%02x" % tuple(int(q * f) for q in v)


def img(name, x, y, h, w, anchor="xMinYMid"):
    b = base64.b64encode((HERE / "source/figures" / name).read_bytes()).decode()
    return f'<image x="{x}" y="{y}" width="{w}" height="{h}" preserveAspectRatio="{anchor} meet" href="data:image/png;base64,{b}"/>'


o = [f'<g transform="translate({SIDE} {TOP})">']
T = m["tasks"]
for a, b, n in m["bands"]:
    A, B = T[a], T[b]
    if n < 20 or "other" in (A["v"], B["v"]):
        continue
    dx, dy = B["x"] - A["x"], B["y"] - A["y"]
    d = (dx * dx + dy * dy) ** .5
    u, v, g = dx / d, dy / d, d - A["r"] - B["r"]
    if g < 14:
        continue
    x1, y1, x2, y2, k = A["x"] + u * A["r"], A["y"] + v * A["r"], B["x"] - u * B["r"], B["y"] - v * B["r"], min(75, g * .1)
    o.append(f'<path d="M{x1:.1f} {y1:.1f}Q{(x1 + x2) / 2 - v * k:.1f} {(y1 + y2) / 2 + u * k:.1f} {x2:.1f} {y2:.1f}" fill="none" stroke="#d3d8db" stroke-width="{max(3.5, n * .3):.1f}" stroke-linecap="round"/>')
for t in T:
    c = dark(t["color"], 1)
    o.append(f'<circle cx="{t["x"]}" cy="{t["y"]}" r="{t["r"]}" fill="#fff"/><circle cx="{t["x"]}" cy="{t["y"]}" r="{t["r"]}" fill="{c}" fill-opacity=".13"/>')
for t in T:
    ln = t["name"].split("|")
    for q, s in enumerate(ln):
        o.append(f'<text x="{t["x"]}" y="{t["y"] - t["r"] - 16 - 49 * (len(ln) - 1 - q):.1f}" text-anchor="middle" font-size="43" font-weight="700" fill="{dark(t["color"], 1)}">{esc(s)}</text>')
for s, (x, y), k in zip(ST, m["xy"], m["task"]):
    who = re.split(r" et al\.| & | \d{4}", s["label"])[0]
    if re.search(r"[(\uff08]", s["label"]):                               # a dataset name or a note in the label: take the first author's surname
        who = re.sub(r"\s*\uff08.*?\uff09|\s+[A-Z]{1,3}$", "", re.sub(r"\s+[A-Z]{1,3}$", "", s["papers"][0]["authors"].split(",")[0]))
    fs = min(9.4, 35 / sum(.29 if q in "ijltfrI-' " else .8 if q in "mwMW" else .6 if q.isupper() else .5 for q in who))
    o.append(f'<circle cx="{x}" cy="{y}" r="19.4" fill="{dark(T[k]["color"])}"/><text x="{x}" y="{y + .5:.1f}" text-anchor="middle" font-size="{fs:.2f}" font-weight="600" fill="#fff">{esc(who)}</text><text x="{x}" y="{y + 9:.1f}" text-anchor="middle" font-size="7.6" fill="#fff" fill-opacity=".86">{s["year"]}</text>')
o.append("</g>")
TOT = D["meta"]["total"]
num = lambda k: f'{TOT[k]:,}'
try:
    import segno
    q = segno.make("https://physicalintelligencelab.github.io/openmotor/", error="m")
    n = len(q.matrix)
    z = 128 / n
    qr = "".join(f'<rect x="{W - SIDE - 128 + i * z:.2f}" y="{H - 168 + j * z:.2f}" width="{z + .05:.2f}" height="{z + .05:.2f}"/>' for j, r in enumerate(q.matrix) for i, v in enumerate(r) if v)
except ImportError:
    qr = ""
head = (f'<text x="{SIDE}" y="178" font-size="132" font-weight="800" letter-spacing="-3.5" fill="#202124">Open data for <tspan fill="#b8022b">motor control</tspan> and <tspan fill="#b8022b">motor learning</tspan></text>'
        f'<text x="{SIDE + 4}" y="262" font-size="50" fill="#4a4b4f">{len(ST):,} studies with public data, {num("people")} participants, {len(T)} tasks. Each dot is one study, with its first author and year.</text>')
foot = (f'<line x1="{SIDE}" x2="{W - SIDE}" y1="{H - 196}" y2="{H - 196}" stroke="#d4d4d8" stroke-width="2"/>' + img("openmotor_logo.png", SIDE, H - 148, 82, 430)
        + img("pil_logo.png", SIDE + 520, H - 160, 106, 560) + img("cmu_wordmark.png", SIDE + 860, H - 146, 78, 620)
        + f'<text x="{W - SIDE - 160}" y="{H - 118}" text-anchor="end" font-size="36" font-weight="600" fill="#202124">physicalintelligencelab.github.io/openmotor</text>'
        + f'<text x="{W - SIDE - 160}" y="{H - 74}" text-anchor="end" font-size="27" fill="#6f7074">Studies sit next to the ones they share the most words with. {sys.argv[2] if len(sys.argv) > 2 else ""}. Map after research-map by Yiqing Xu.</text>' + qr)
Path(sys.argv[1]).write_text('<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Source+Sans+3:wght@400;600;700;800&display=block">'
                             '<style>@page{size:36in 24in;margin:0}html,body{margin:0;background:#fff}svg{display:block;width:36in;height:24in;font-family:"Source Sans 3",sans-serif}</style>'
                             f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}">' + head + "".join(o) + foot + "</svg>", encoding="utf-8")
C = [(t["x"], t["y"], t["r"]) for t in T]
print(len(ST), "dots; closest bubbles", round(min(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** .5 - a[2] - b[2] for i, a in enumerate(C) for b in C[:i]), 1))
