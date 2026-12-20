"""The map of studies on the home page: one dot per study, one bubble per task, links between studies on related topics.

Called by tools/build_page.py with the studies of the page, so studies added by the finder or the intake appear by themselves.
After the example of research-map by Yiqing Xu (MIT license, github.com/xuyiqing/research-map): links come from shared words in titles
and abstracts (TF-IDF, each study with its three closest). This version is written for about 1,500 studies in 18 tasks: a dot
sits next to the studies it is linked to, and toward the tasks it shares most with.

    source/map/words.json     words that stand for each study's abstract (made by `build_map.py words ABSTRACTS.json`; no abstract text)
    source/map/places.json    where each bubble starts, as a share of width and height, set by hand from a search that put tasks with many
                              links between them side by side; sizes follow the number of studies and bubbles make room for each other
"""
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
SRC = HERE / "source/map"
TOPK, FLOOR = 3, 0.10
STOP = set("""a about above across after again against all also although among an and any are as at be because been before being below
between both but by can could did do does doing down due during each either even every few first for from further given had has have having
he her here his how however i if in indeed into is it its itself less least like made many may me might more most much must my no nor not
now of off often on once one only or other others our out over own per rather same second several she should since so some still such than
that the their them then there therefore these they this those three through throughout thus to together too toward towards two under until
up upon us use used using via was we well were what when where whereas whether which while who whom whose why will with within without would
yet you your paper papers study studies finding findings result results approach new propose proposed article provide provided based
research evidence present presented show showed shown suggest suggests suggesting data dataset datasets participant participants subject
subjects method methods aim aimed investigate investigated examined examine effect effects significant significantly compared increase
increased decrease decreased high higher low lower human humans healthy adult adults motor movement movements task tasks performance
control different difference differences experiment experiments condition conditions analysis associated found here high large small
background objective conclusion conclusions introduction abstract purpose including important understanding role potential""".split())
TOKEN = re.compile(r"[^\W\d_](?:[^\W\d_]|-)+")

# task, color. Related tasks share a hue; the name under each bubble tells them apart.
COLORS = {
    "reaching": "#0f5c7a", "tracking": "#2e84a6", "robot-assisted training": "#5c9db8",
    "walking": "#4d7c2f", "running": "#7ba03f", "balance and posture": "#2f6d4f", "infant movements": "#a3a634",
    "speech": "#c0492b", "eye movements": "#5b4a9c",
    "grasping and lifting": "#b07a12", "finger movements": "#cf9a2c", "hand gestures and grasps": "#93650f",
    "handwriting and drawing": "#b5894a", "typing": "#1f9a94",
    "finger tapping and timing": "#23807b", "sequence learning": "#166a70",
    "sports and games": "#b01f5c", "other": "#6d7278",
}
# width, height, grid, rim of a bubble, size of the names
SIZES = {"wide": (1240, 730, 14.2, 12, 15), "tall": (400, 800, 9.3, 8, 12.5)}
NAMES = {  # name under the bubble, in the lines it is drawn in; the short one is for phones
    "reaching": ("Reaching",), "tracking": ("Tracking",), "robot-assisted training": ("Robot-assisted|training",),
    "walking": ("Walking",), "running": ("Running",), "balance and posture": ("Balance and posture", "Balance"),
    "infant movements": ("Infant movements", "Infants"), "speech": ("Speech",), "eye movements": ("Eye movements",),
    "grasping and lifting": ("Grasping and lifting", "Grasping"), "finger movements": ("Finger movements",),
    "hand gestures and grasps": ("Hand gestures|and grasps", "Hand|gestures"), "handwriting and drawing": ("Handwriting|and drawing", "Handwriting"),
    "typing": ("Typing",), "finger tapping and timing": ("Finger tapping|and timing", "Finger|tapping"),
    "sequence learning": ("Sequence learning", "Sequences"), "sports and games": ("Sports and games", "Sports"), "other": ("Other tasks",),
}


def name_of(task, shape):
    n = NAMES.get(task) or (task[:1].upper() + task[1:],)
    return n[-1] if shape == "tall" else n[0]


def tokens(text):
    out = []
    for w in TOKEN.findall(text.lower()):
        if w.endswith("s") and not w.endswith("ss") and len(w) > 4:
            w = w[:-1]
        if w not in STOP and len(w) > 2:
            out.append(w)
    return out


def tfidf(docs):
    """Sparse rows of weights of length one: words and two word phrases used by at least two studies."""
    bags = [Counter(w + [a + " " + b for a, b in zip(w, w[1:])]) for w in docs]
    df = Counter(t for c in bags for t in c)
    n = len(docs)
    idf = {t: math.log((1 + n) / (1 + k)) + 1 for t, k in df.items() if 2 <= k <= n * .3}
    rows = []
    for c in bags:
        v = {t: (1 + math.log(k)) * idf[t] for t, k in c.items() if t in idf}
        z = math.sqrt(sum(x * x for x in v.values())) or 1.
        rows.append({t: x / z for t, x in v.items()})
    return rows


def similarity(rows):
    ix = {}
    for i, v in enumerate(rows):
        for t, x in v.items():
            ix.setdefault(t, []).append((i, x))
    S = np.zeros((len(rows), len(rows)), np.float32)
    for p in ix.values():
        i = np.array([q[0] for q in p])
        x = np.array([q[1] for q in p], np.float32)
        S[np.ix_(i, i)] += x[:, None] * x[None, :]
    np.fill_diagonal(S, 0)
    return S


def title_of(s):
    return " ".join(p["title"] for p in s["papers"])


def texts(studies):
    words = json.loads((SRC / "words.json").read_text(encoding="utf-8")) if (SRC / "words.json").exists() else {}
    ab = {k.lower(): v["text"] for k, v in json.loads((HERE / "source/abstracts.json").read_text(encoding="utf-8")).items()}
    out = []
    for s in studies:
        t = tokens(title_of(s))
        w = words[s["id"]].split("|") if s["id"] in words else tokens(" ".join(ab.get((p.get("doi") or "").lower(), "") for p in s["papers"]))
        tag = [g["v"] for g in s.get("tags", []) if g["f"] != "task" and g["v"] != "no perturbation"]
        out.append(t + t + w + tag)
    return out


def task_of(s):
    return next((g["v"] for g in s.get("tags", []) if g["f"] == "task"), "other")


def links(S):
    L = {}
    for i in range(len(S)):
        for j in np.argsort(-S[i], kind="stable")[:TOPK]:
            if S[i, j] >= FLOOR:
                L[tuple(sorted((i, int(j))))] = float(S[i, j])
    return L


def lattice(n, g):
    """The n points of a triangular grid closest to its center (a gap in the middle of three points), and the radius they need."""
    m = int(math.sqrt(n)) + 4
    q = np.array([(a + (b % 2) / 2, b * math.sqrt(3) / 2) for b in range(-m, m + 1) for a in range(-m, m + 1)]) * g
    q = q - np.array([g * .5, g * math.sqrt(3) / 6])
    d = np.hypot(*q.T)
    k = np.lexsort((np.arctan2(q[:, 1], q[:, 0]), np.round(d, 6)))[:n]
    q = q[k] - q[k].mean(0)
    return q, float(np.hypot(*q.T).max())


def place(R, names, B, start, W, H, fs, shape, pull=0.):
    """Bubble centers: bubbles and names kept apart, inside W x H, near where they start."""
    C = np.array([start[k] for k in names], float) * [W, H]
    T, n = C.copy(), len(R)
    own, off, rad = list(range(n)), [[0., 0.]] * n, list(R)      # one disc per bubble, and small discs along each line of its name
    top = np.zeros(n)
    half = np.array(R, float)
    for k, t in enumerate(names):
        ln = name_of(t, shape).split("|")
        for q, text in enumerate(reversed(ln)):
            w, y = .54 * fs * len(text), -(R[k] + 5 + fs * (.45 + 1.15 * q))
            m = max(1, int(round(w / fs)))
            for x in (np.arange(m) - (m - 1) / 2) * fs:
                own.append(k), off.append([x, y]), rad.append(fs * .62)
            half[k] = max(half[k], w / 2)
        top[k] = R[k] + 5 + fs * 1.15 * len(ln)
    own, off, rad = np.array(own), np.array(off), np.array(rad)
    base = rad[:, None] + rad[None] + np.where((np.arange(len(own)) < n)[:, None] & (np.arange(len(own)) < n)[None], .75 * fs, .3 * fs)
    same = own[:, None] == own[None]
    mass = R[own] / (R[own][:, None] + R[own][None])
    G = np.zeros((n, len(own)))
    G[own, np.arange(len(own))] = 1
    steps = 500
    for it in range(steps):
        a = 1 - it / steps
        C = C + (T - C) * .02 * a + a * pull * (B @ C - B.sum(1)[:, None] * C)
        for _ in range(3):
            P = C[own] + off
            v = P[:, None] - P[None]
            d = np.hypot(v[..., 0], v[..., 1]) + 1e-9
            need = np.where(same, 0, np.maximum(base - d, 0))
            C = C + np.clip(G @ ((v / d[..., None]) * (need * mass.T)[..., None]).sum(1) * .55, -20, 20)
            C[:, 0] = np.clip(C[:, 0], half + 3, W - half - 3)
            C[:, 1] = np.clip(C[:, 1], top + 2, H - R - 3)
    return C


def arrange(idx, P, S, pulls, rng, sweeps=25):
    """Which study takes which grid point: related studies side by side, and toward the other tasks a study is linked to."""
    n = len(idx)
    if n < 4:
        return np.arange(n)
    W = np.where(S >= FLOOR, S, 0) ** 1.5
    W = W / (W.max() + 1e-9)
    L = np.diag(W.sum(1) + 1e-3) - W
    _, V = np.linalg.eigh(L / np.sqrt(np.outer(np.diag(L), np.diag(L))))
    X = np.argsort(np.argsort(V[:, 1:3], axis=0), axis=0) / (n - 1) * 2 - 1
    at, free = np.empty(n, int), np.ones(n, bool)                 # grid point of each study, from the first two modes of its links
    Z = P / (np.abs(P).max() + 1e-9)
    for i in np.argsort(-np.hypot(*X.T), kind="stable"):
        d = ((Z - X[i]) ** 2).sum(1)
        d[~free] = np.inf
        at[i] = int(np.argmin(d))
        free[at[i]] = False
    g = np.abs(P).max() + 1e-9
    for _ in range(sweeps):                                        # swap two studies when that shortens their links
        for i in rng.permutation(n):
            Q = P[at]
            w = W[i].copy()
            t = (w[:, None] * Q).sum(0) + pulls[i] * g * .5
            z = w.sum() + np.hypot(*pulls[i]) * .5
            if z <= 0:
                continue
            for j in np.argsort(((Q - t / z) ** 2).sum(1))[:6]:
                if j == i:
                    continue
                a, b = Q[i], Q[j]
                f = lambda k, p, o: (W[k] * ((Q - p) ** 2).sum(1)).sum() - W[k, o] * ((Q[o] - p) ** 2).sum() - g * pulls[k] @ p
                if f(i, b, j) + f(j, a, i) < f(i, a, j) + f(j, b, i) - 1e-9:
                    at[i], at[j] = at[j], at[i]
                    break
    return at


def shown(tasks, bands, least=20):
    """The lines between circles: every pair of tasks with at least `least` linked pairs of studies, and for a task without one,
    the task it shares the most links with, so that no circle stands alone. Never to "other", which is not one task."""
    ok = [b for b in bands if "other" not in (tasks[b[0]]["v"], tasks[b[1]]["v"])]
    out = [b for b in ok if b[2] >= least]
    for i in range(len(tasks)):
        if not any(i in b[:2] for b in out):
            q = max((b for b in ok if i in b[:2]), key=lambda b: b[2], default=None)
            if q is not None:
                out.append(q)
    return out


def layout(studies, shape="wide", cache=None, size=None):
    """Positions for one size of map. Returns {tasks: [...], xy: [[x, y]...], links: [[i, j]...], bands: [[a, b, n]...]}."""
    W, H, g, pad, fs = size or SIZES[shape]
    if cache is None:
        S = similarity(tfidf(texts(studies)))
        cache = {"S": S, "L": links(S)}
    S, L = cache["S"], cache["L"]
    task = [task_of(s) for s in studies]
    names = sorted(set(task), key=lambda k: (-task.count(k), k))
    k_of = np.array([names.index(t) for t in task])
    B = np.zeros((len(names), len(names)))
    for (i, j) in L:
        if k_of[i] != k_of[j]:
            B[k_of[i], k_of[j]] += 1
            B[k_of[j], k_of[i]] += 1
    grid = [lattice(int((k_of == k).sum()), g) for k in range(len(names))]
    R = np.array([r + pad for _, r in grid])
    start = json.loads((SRC / "places.json").read_text()).get(shape, {}) if (SRC / "places.json").exists() else {}
    for k in names:
        start.setdefault(k, [.5, .5])
    C = place(R, names, B, start, W, H, fs, shape)
    key = "at"
    if key not in cache:
        cache[key] = {}
        rng = np.random.default_rng(7)
        for k in range(len(names)):
            ix = np.flatnonzero(k_of == k)
            pulls = np.zeros((len(ix), 2))
            for a, i in enumerate(ix):
                o = [j for j in (np.argsort(-S[i], kind="stable")[:TOPK]) if S[i, j] >= FLOOR and k_of[j] != k]
                for j in o:
                    v = C[k_of[j]] - C[k]
                    pulls[a] += v / (np.hypot(*v) + 1e-9) * S[i, j]
            cache[key][k] = arrange(ix, grid[k][0] / g, S[np.ix_(ix, ix)], pulls, rng)
    xy = np.zeros((len(studies), 2))
    for k in range(len(names)):
        ix = np.flatnonzero(k_of == k)
        xy[ix] = C[k] + grid[k][0][cache[key][k]]
    return {"W": W, "H": H, "tasks": [{"v": names[k], "name": name_of(names[k], shape), "color": COLORS.get(names[k], "#6d7278"), "n": int((k_of == k).sum()),
                                       "x": round(float(C[k, 0]), 1), "y": round(float(C[k, 1]), 1), "r": round(float(R[k]), 1)} for k in range(len(names))],
            "task": k_of.tolist(), "xy": np.round(xy, 1).tolist(), "links": [[i, j] for i, j in sorted(L)],
            "bands": [[a, b, int(B[a, b])] for a in range(len(names)) for b in range(a + 1, len(names)) if B[a, b] > 0]}, cache


def words(path):
    """Keep the 30 words of each abstract that weigh most. The abstracts themselves are not stored."""
    studies = json.loads(Path(sys.argv[3]).read_text())
    ab = json.loads(Path(path).read_text())
    docs = [tokens(title_of(s)) + tokens(" ".join(ab.get((p.get("doi") or "").lower(), "") for p in s["papers"])) for s in studies]
    out = {}
    for s, v, d in zip(studies, tfidf(docs), docs):
        top = {t for t, _ in sorted(v.items(), key=lambda q: (-q[1], q[0])) if " " not in t}
        w = sorted((t for t in top), key=lambda t: (-v[t], t))[:30]
        if len(d) > len(tokens(title_of(s))):
            out[s["id"]] = "|".join(w)
    SRC.mkdir(parents=True, exist_ok=True)
    (SRC / "words.json").write_text(json.dumps(out, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    print(len(out), "studies with words")


if __name__ == "__main__":
    if sys.argv[1] == "words":
        words(sys.argv[2])
