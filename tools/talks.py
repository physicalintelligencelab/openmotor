"""Talks tab: keep source/talks.json.

  python3 -I tools/talks.py add new.json [more.json ...]   check candidate talks and add the ones that pass
  python3 -I tools/talks.py check                           check every listed talk again and report the ones that fail

A candidate is {url, speaker, affiliation, title, series, topics, intro}. A YouTube talk passes when the video is public and
playable and at least 5 minutes long; its year (upload date), length and thumbnail come from YouTube. Vimeo talks are read
from Vimeo's oEmbed. Other pages must answer 200 and need a year in the candidate.
"""
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from difflib import SequenceMatcher
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
OUT = HERE / "source/talks.json"
TOPICS = ["Motor learning and adaptation", "Motor control and computation", "Neural basis", "Reaching and arm movements",
          "Hand and fingers", "Eye movements", "Speech", "Walking and balance", "Skill, sequences and sport",
          "Clinical and rehabilitation", "Development and aging", "Brain-computer interfaces"]
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}
YT = re.compile(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|embed/|live/|shorts/)|youtu\.be/)([A-Za-z0-9_-]{11})")


def fetch(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404, 410):
                return e.code, ""
            time.sleep(3 * (i + 1))
        except Exception:
            time.sleep(3 * (i + 1))
    return 0, ""


def similar(a, b):
    w = lambda s: set(re.findall(r"[a-z0-9]+", s.lower())) - {"the", "a", "of", "and", "in", "to", "on", "for", "with"}
    x, y = w(a), w(b)
    return max(len(x & y) / max(1, min(len(x), len(y))), SequenceMatcher(None, a.lower(), b.lower()).ratio())


def in_text(title, text):
    words = set(re.findall(r"[a-z0-9]+", title.lower())) - {"the", "a", "of", "and", "in", "to", "on", "for", "with"}
    found = set(re.findall(r"[a-z0-9]+", text.lower()))
    return len(words) >= 2 and len(words & found) / len(words) >= 0.8


def youtube(vid):
    url = f"https://www.youtube.com/watch?v={vid}"
    code, body = fetch("https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(url, safe=""))
    if code != 200:
        return None, f"oEmbed {code}"
    o = json.loads(body)
    code, page = fetch(url)
    status = re.search(r'"playabilityStatus":\{"status":"([A-Z_]+)"', page)
    if code != 200 or not status or status.group(1) != "OK":
        return None, f"not playable ({status.group(1) if status else code})"
    secs = re.search(r'"lengthSeconds":"(\d+)"', page)
    date = re.search(r'"(?:publishDate|uploadDate)":"(\d{4})-', page)
    if not secs or not date:
        return None, "no length or date on the page"
    desc = re.search(r'"shortDescription":"((?:[^"\\]|\\.)*)"', page)
    return {"url": url, "year": int(date.group(1)), "minutes": round(int(secs.group(1)) / 60),
            "thumb": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg", "channel": o.get("author_name", ""), "source_title": o.get("title", ""),
            "description": json.loads('"' + desc.group(1) + '"') if desc else ""}, ""


def vimeo(url):
    code, body = fetch("https://vimeo.com/api/oembed.json?url=" + urllib.parse.quote(url, safe=""))
    if code != 200:
        return None, f"Vimeo oEmbed {code}"
    o = json.loads(body)
    return {"url": url, "year": int(o["upload_date"][:4]) if o.get("upload_date") else None, "minutes": round(o.get("duration", 0) / 60) or None,
            "thumb": o.get("thumbnail_url") or None, "channel": o.get("author_name", ""), "source_title": o.get("title", "")}, ""


def verify(c):
    m = YT.search(c["url"])
    if m:
        info, why = youtube(m.group(1))
    elif "vimeo.com" in c["url"]:
        info, why = vimeo(c["url"])
    else:
        code, page = fetch(c["url"])
        t = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
        info, why = ({"url": c["url"], "year": c.get("year"), "minutes": c.get("minutes"), "thumb": None, "channel": "",
                      "source_title": re.sub(r"\s+", " ", t.group(1)).strip() if t else ""}, "") if code == 200 else (None, f"page {code}")
    if not info:
        return None, why
    if info["minutes"] is not None and info["minutes"] < 5:
        return None, f"only {info['minutes']} min"
    if not info["year"]:
        return None, "no year"
    return info, ""


def tid(url):
    m = YT.search(url)
    return m.group(1) if m else re.sub(r"[^a-z0-9]+", "-", url.lower().split("//", 1)[-1]).strip("-")


def plain(s):
    return re.sub(r"\s+", " ", s.replace("\u2014", " - ").replace("\u2013", "-").replace("\u2018", "'").replace("\u2019", "'")
                  .replace("\u201c", '"').replace("\u201d", '"')).strip()


def save(talks):
    for t in talks:
        for k in ("speaker", "affiliation", "title", "series"):
            t[k] = plain(t[k])
    talks.sort(key=lambda t: (-t["year"], t["speaker"].split(" ")[-1]))
    OUT.write_text(json.dumps(talks, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def add(paths):
    talks = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else []
    have = {t["id"] for t in talks}
    added, rejected = 0, []
    for p in paths:
        for c in json.loads(Path(p).read_text(encoding="utf-8")):
            i = tid(c["url"])
            if i in have:
                continue
            topics = [x for x in c.get("topics", []) if x in TOPICS]
            if not topics or not c.get("speaker") or not c.get("title"):
                rejected.append((c["url"], "missing speaker, title or topic"))
                continue
            info, why = verify(c)
            time.sleep(0.4)
            if not info:
                rejected.append((c["url"], why))
                continue
            sim = similar(c["title"], info["source_title"]) if info["source_title"] else 1
            if sim < 0.35 and c["speaker"].split(" ")[-1].lower() in info["source_title"].lower() and in_text(c["title"], info.get("description", "")):
                sim = 1  # the video is titled with the speaker's name and the talk title is in its description
            if sim < 0.35:
                rejected.append((c["url"], f"title does not match the video ({info['source_title']!r})"))
                continue
            talks.append({"id": i, "url": info["url"], "speaker": c["speaker"].strip(), "affiliation": (c.get("affiliation") or "").strip(),
                          "title": c["title"].strip(), "series": (c.get("series") or "").strip(), "year": info["year"],
                          "minutes": info["minutes"], "topics": topics, "intro": bool(c.get("intro")), "thumb": info["thumb"],
                          "channel": info["channel"]})
            have.add(i)
            added += 1
    save(talks)
    print(f"added {added}, now {len(talks)} talks; rejected {len(rejected)}")
    for u, why in rejected:
        print("  rejected", u, "-", why)


def check():
    talks = json.loads(OUT.read_text(encoding="utf-8"))
    bad = []
    for t in talks:
        info, why = verify(t)
        time.sleep(0.4)
        if not info:
            bad.append((t["url"], why))
    print(f"{len(talks) - len(bad)} of {len(talks)} talks pass")
    for u, why in bad:
        print("  failed", u, "-", why)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    if sys.argv[1:2] == ["add"]:
        add(sys.argv[2:])
    elif sys.argv[1:2] == ["check"]:
        check()
    else:
        print(__doc__)
