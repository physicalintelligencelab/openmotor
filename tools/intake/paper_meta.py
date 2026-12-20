"""Find a submission's citation and license from its paper (PDF, DOI or link) and its data link. Standard library only.

enrich(meta, files, link, paper, fetch) -> (fields_to_merge, found, missing). Every network or parse error is swallowed:
a value that cannot be found is reported as missing, never raised. All network access goes through one fetch function,
fetch(url, accept=None) -> (body bytes, content type), so tests can replace it. Titles and author lists come only from
registries (Crossref, OpenAlex, DataCite), the paper's own PDF metadata or web page tags, or the data repository; never
from an AI.
"""
import html.parser
import ipaddress
import json
import re
import shutil
import socket
import subprocess
import tempfile
import unicodedata
import urllib.parse
import urllib.request
import zlib

UA = "OpenMotor-intake (mailto:physical.intelligence.lab@gmail.com)"
LICENSES = ["CC BY 4.0", "CC0", "CC BY-NC 4.0", "CC BY-SA 4.0", "MIT", "GPL-3.0", "Other or not sure"]
FIELDS = ["name", "title", "author", "authors", "year", "lab", "license", "doi"]
LABELS = {"name": "Dataset name", "title": "Title", "author": "Lead author", "authors": "Authors", "year": "Year",
          "venue": "Journal", "doi": "DOI", "lab": "Lab", "license": "License", "license_stated": "License as stated"}
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"'<>{}|\\^`\[\]]+")
MAX_BYTES = 60_000_000


# ---------------------------------------------------------------- network
class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_public(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _check_public(url):
    """Only http(s) to public addresses (the runner must not be steered at its own metadata or local services)."""
    u = urllib.parse.urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("not a web address")
    for info in socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80)):
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            raise ValueError("not a public address")


def default_fetch(url, accept=None):
    _check_public(url)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept or "*/*"})
    with urllib.request.build_opener(_Redirect).open(req, timeout=25) as r:
        body = r.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise ValueError("too large")
        return body, r.headers.get("Content-Type", "")


def _get_json(fetch, url):
    try:
        body, _ = fetch(url, "application/json")
        return json.loads(body.decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001  (a lookup that fails is a missing value, never an error)
        return None


# ---------------------------------------------------------------- small helpers
def clean_doi(s):
    s = urllib.parse.unquote(str(s or "").strip())
    s = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", s, flags=re.I).strip()
    m = DOI_RE.match(s)
    return _trim_doi(m.group(0)) if m else ""


def _trim_doi(d):
    d = re.sub(r"(/(full|abstract|pdf|epdf|meta|html|fulltext|full\.pdf|figures|references|suppl_file/.*))$", "", d, flags=re.I)
    d = re.sub(r"\.(pdf|full|html)$", "", d, flags=re.I)
    return d.rstrip(".,;:)]}'\"")


def _fold(s):
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()


def _words(s):
    stop = {"the", "and", "for", "with", "from", "into", "that", "this", "are", "was", "were", "its", "our", "but", "not"}
    return {w for w in re.findall(r"[a-z0-9]+", _fold(s).lower()) if len(w) >= 3 and w not in stop}


def title_match(title, pdf_title="", text=""):
    tw = _words(title)
    if len(tw) < 2:
        return False
    if pdf_title and len(tw & _words(pdf_title)) / len(tw) >= 0.6:
        return True
    return bool(text) and len(tw & _words(text)) / len(tw) >= 0.8


def person(given, family):
    """'Jonathan S.', 'Tsay' -> 'Tsay JS' (the catalog's and worker.crossref()'s convention)."""
    return f"{family or ''} {''.join(p[0] for p in (given or '').replace('-', ' ').split() if p)}".strip()


def person_from_name(name):
    """'Tsay, Jonathan S.' or 'Jonathan S. Tsay' -> 'Tsay JS'."""
    name = re.sub(r"\s+", " ", str(name or "")).strip()
    if not name:
        return ""
    if "," in name:
        fam, given = name.split(",", 1)
        return person(given, fam.strip())
    parts = name.split(" ")
    if len(parts) > 1 and re.fullmatch(r"[A-Z]{1,3}", parts[-1]):
        return name
    return person(" ".join(parts[:-1]), parts[-1])


def make_name(author, year, venue_short=""):
    """Dataset name in the form's convention, e.g. 'Tsay2024_JNeurophysiol' (first author surname + year)."""
    a = str(author or "").strip()
    toks = a.split(",")[0].split() if "," in a else a.split()
    if len(toks) > 1 and "," not in a:
        toks = toks[:-1] if re.fullmatch(r"[A-Z]{1,3}", toks[-1]) else toks[-1:]
    fam = re.sub(r"[^A-Za-z-]", "", _fold("".join(toks)))
    if not fam or not year:
        return ""
    fam = fam[:1].upper() + fam[1:]
    v = re.sub(r"[^A-Za-z0-9]", "", _fold(venue_short or ""))[:40]
    return f"{fam}{year}" + (f"_{v}" if len(v) >= 2 else "")


def _year(v):
    try:
        y = int(str(v)[:4])
        return y if 1900 <= y <= 2100 else None
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- licenses
def map_license(raw):
    """Stated license -> (one of LICENSES or '', the raw text when it is not one of them). No license stated -> ('', '')."""
    raw = re.sub(r"\s+", " ", str(raw or "")).strip()
    s = raw.lower()
    if not s or s in ("none", "no license", "not specified", "unspecified", "null", "other", "notspecified"):
        return "", ""
    s = re.sub(r"https?://(www\.)?", "", s)
    m = re.search(r"creativecommons\.org/licenses/([a-z-]+)/(\d\.\d)", s)
    if m:
        s = "cc " + m.group(1).replace("-", " ") + " " + m.group(2)
    if "creativecommons.org/publicdomain/zero" in s:
        return "CC0", ""
    s = re.sub(r"spdx\.org/licenses/|\.html?$|\.txt$", "", s)
    t = " " + re.sub(r"[^a-z0-9.]+", " ", s.replace("_", " ").replace("-", " ")) + " "
    for a, b in [(" creative commons ", " cc "), (" attribution ", " by "), (" non commercial ", " nc "),
                 (" noncommercial ", " nc "), (" share alike ", " sa "), (" sharealike ", " sa "),
                 (" no derivatives ", " nd "), (" noderivatives ", " nd "), (" noderivs ", " nd "), (" ccby ", " cc by ")]:
        t = t.replace(a, b)
    w = set(t.split())
    if "cc0" in w or ("cc" in w and "zero" in w) or "public domain" in t:
        return "CC0", ""
    if "cc" in w and "by" in w:
        ver = re.search(r"\b(\d\.\d)\b", t)
        if ver and ver.group(1) == "4.0" and "nd" not in w:
            if not ({"nc", "sa"} & w):
                return "CC BY 4.0", ""
            if "nc" in w and "sa" not in w:
                return "CC BY-NC 4.0", ""
            if "sa" in w and "nc" not in w:
                return "CC BY-SA 4.0", ""
        return "Other or not sure", raw
    if "mit" in w and len(w) <= 3:
        return "MIT", ""
    if ("gpl" in w or "gplv3" in w or "gnu general public" in t) and not ({"lgpl", "agpl", "lesser", "affero"} & w):
        if "gplv3" in w or re.search(r"\b(v|version )?3(\.0)?\b", t):
            return "GPL-3.0", ""
    if s in ("noassertion",):
        return "Other or not sure", "a license file the repository could not identify"
    return "Other or not sure", raw


# ---------------------------------------------------------------- registries
def crossref_work(doi, fetch):
    d = _get_json(fetch, "https://api.crossref.org/works/" + urllib.parse.quote(doi))
    try:
        w = d["message"]
    except (TypeError, KeyError):
        return None
    authors = [x for x in w.get("author") or [] if x.get("family") or x.get("name")]
    names = [person(x.get("given"), x.get("family")) if x.get("family") else x.get("name") for x in authors]
    year = None
    for k in ("issued", "published-print", "published-online", "published", "created"):
        year = _year(((w.get(k) or {}).get("date-parts") or [[None]])[0][0])
        if year:
            break
    last = authors[-1] if authors else {}
    aff = [a.get("name") for a in last.get("affiliation") or [] if a.get("name")]
    out = {"title": re.sub(r"<[^>]+>", "", (w.get("title") or [""])[0]).strip(), "authors": ", ".join(names),
           "author": names[0] if names else "", "year": year, "venue": (w.get("container-title") or [""])[0],
           "venue_short": (w.get("short-container-title") or [""])[0], "last_family": last.get("family", ""),
           "last_affiliation": aff[0] if aff else "", "doi": doi.lower()}
    return out if out["title"] or out["authors"] else None


def openalex_work(doi, fetch=None, pmid=None):
    key = f"pmid:{pmid}" if pmid else "doi:" + urllib.parse.quote(doi)
    w = _get_json(fetch, "https://api.openalex.org/works/" + key)
    if not isinstance(w, dict) or not (w.get("id") or w.get("doi")):
        return None
    auths = w.get("authorships") or []
    names = [person_from_name((a.get("author") or {}).get("display_name")) for a in auths]
    last = next((a for a in auths if a.get("author_position") == "last"), auths[-1] if auths else {})
    insts = [i.get("display_name") for i in last.get("institutions") or [] if i.get("display_name")]
    src = ((w.get("primary_location") or {}).get("source") or {}).get("display_name") or ""
    return {"title": w.get("display_name") or w.get("title") or "", "authors": ", ".join(n for n in names if n),
            "author": names[0] if names else "", "year": _year(w.get("publication_year")), "venue": src,
            "last_name": person_from_name((last.get("author") or {}).get("display_name")).split(" ")[0] if last else "",
            "last_institution": insts[0] if insts else "", "doi": clean_doi(w.get("doi") or "")}


def datacite_work(doi, fetch):
    d = _get_json(fetch, "https://api.datacite.org/dois/" + urllib.parse.quote(doi))
    try:
        a = d["data"]["attributes"]
    except (TypeError, KeyError):
        return None
    names = [person(c.get("givenName"), c.get("familyName")) if c.get("familyName") else person_from_name(c.get("name"))
             for c in a.get("creators") or []]
    rights = [r.get("rightsIdentifier") or r.get("rights") or r.get("rightsUri") for r in a.get("rightsList") or []]
    rel = [r.get("relatedIdentifier") for r in a.get("relatedIdentifiers") or []
           if (r.get("relatedIdentifierType") or "").upper() == "DOI"
           and r.get("relationType") in ("IsSupplementTo", "IsCitedBy", "IsDescribedBy", "IsReferencedBy", "IsDocumentedBy")]
    return {"title": ((a.get("titles") or [{}])[0]).get("title", ""), "authors": ", ".join(n for n in names if n),
            "author": names[0] if names else "", "year": _year(a.get("publicationYear")),
            "venue": a.get("publisher") if isinstance(a.get("publisher"), str) else "",
            "license": next((r for r in rights if r), ""), "paper_dois": [clean_doi(x) for x in rel if clean_doi(x)]}


# ---------------------------------------------------------------- data repositories
def repo_meta(link, fetch):
    """{'source', 'license', 'title', 'authors', 'author', 'year', 'paper_dois'} from the data link, or None."""
    link = str(link or "").strip()
    if not link:
        return None
    u = urllib.parse.urlparse(link if "://" in link else "https://" + link)
    host, path = (u.hostname or "").lower().replace("www.", ""), urllib.parse.unquote(u.path)
    q = urllib.parse.parse_qs(u.query)
    doi = clean_doi(link) or (clean_doi(re.sub(r"^.*?(?=10\.\d{4,9}/)", "", path + "?" + u.query)) if "10." in link else "")
    try:
        m = re.search(r"/records?/(\d+)", path) if host.endswith("zenodo.org") else None
        zid = m.group(1) if m else (re.search(r"zenodo\.(\d+)", doi, re.I).group(1) if re.search(r"zenodo\.(\d+)", doi, re.I) else None)
        if zid:
            d = _get_json(fetch, f"https://zenodo.org/api/records/{zid}")
            if d:
                md = d.get("metadata") or {}
                lic = md.get("license") or d.get("license") or {}
                lic = lic.get("id") or lic.get("title") if isinstance(lic, dict) else lic
                names = [person_from_name(c.get("name")) for c in md.get("creators") or []]
                rel = [r.get("identifier") for r in md.get("related_identifiers") or []
                       if r.get("scheme") == "doi" and r.get("relation") in ("isSupplementTo", "isCitedBy", "isDescribedBy",
                                                                             "isReferencedBy", "isDocumentedBy")]
                return {"source": "Zenodo record", "license": lic or "", "title": md.get("title", ""),
                        "authors": ", ".join(names), "author": names[0] if names else "",
                        "year": _year(md.get("publication_date")), "paper_dois": [clean_doi(x) for x in rel if clean_doi(x)]}
        if host.endswith("figshare.com") or re.search(r"figshare\.(\d+)", doi, re.I):
            m = re.search(r"/(\d{5,})(?:/\d+)?/?$", path) or re.search(r"figshare\.(\d+)", doi, re.I)
            d = _get_json(fetch, f"https://api.figshare.com/v2/articles/{m.group(1)}") if m else None
            if d:
                names = [person_from_name(a.get("full_name")) for a in d.get("authors") or []]
                return {"source": "Figshare record", "license": (d.get("license") or {}).get("name", ""),
                        "title": d.get("title", ""), "authors": ", ".join(names), "author": names[0] if names else "",
                        "year": _year(d.get("published_date")), "paper_dois": [clean_doi(d.get("resource_doi"))] if clean_doi(d.get("resource_doi")) else []}
        if host == "osf.io" or re.search(r"10\.17605/osf\.io/([a-z0-9]{5})", doi, re.I):
            m = re.match(r"/([a-z0-9]{5})(/|$)", path, re.I) or re.search(r"osf\.io/([a-z0-9]{5})", doi, re.I)
            d = _get_json(fetch, f"https://api.osf.io/v2/nodes/{m.group(1).lower()}/?embed=license") if m else None
            if d and d.get("data"):
                a = d["data"].get("attributes") or {}
                lic = ((((d["data"].get("embeds") or {}).get("license") or {}).get("data") or {}).get("attributes") or {}).get("name", "")
                return {"source": "OSF project", "license": lic, "title": a.get("title", ""), "authors": "", "author": "",
                        "year": _year(a.get("date_created")), "paper_dois": []}
        if host == "github.com":
            m = re.match(r"/([\w.-]+)/([\w.-]+)", path)
            d = _get_json(fetch, f"https://api.github.com/repos/{m.group(1)}/{m.group(2).removesuffix('.git')}") if m else None
            if d:
                lic = d.get("license") or {}
                spdx = lic.get("spdx_id") or ""
                return {"source": "GitHub repository", "license": "noassertion" if spdx == "NOASSERTION" else spdx or lic.get("name") or "",
                        "title": "", "authors": "", "author": "", "year": None, "paper_dois": []}
        if host.endswith("datadryad.org") or doi.lower().startswith("10.5061/dryad"):
            dd = doi or clean_doi(path.split("doi:")[-1])
            d = _get_json(fetch, "https://datadryad.org/api/v2/datasets/" + urllib.parse.quote("doi:" + dd, safe="")) if dd else None
            if d:
                names = [person(a.get("firstName"), a.get("lastName")) for a in d.get("authors") or []]
                rel = [w.get("identifier") for w in d.get("relatedWorks") or [] if (w.get("identifierType") or "").upper() == "DOI"
                       and w.get("relationship") in ("primary_article", "article")]
                return {"source": "Dryad record", "license": d.get("license", ""), "title": d.get("title", ""),
                        "authors": ", ".join(names), "author": names[0] if names else "",
                        "year": _year(d.get("publicationDate")), "paper_dois": [clean_doi(x) for x in rel if clean_doi(x)]}
        pid = (q.get("persistentId") or [""])[0]
        if pid and ("dataset.xhtml" in path or "dataverse" in host):
            d = _get_json(fetch, f"https://{u.hostname}/api/datasets/:persistentId/?persistentId=" + urllib.parse.quote(pid, safe=":"))
            v = ((d or {}).get("data") or {}).get("latestVersion") or {}
            if v:
                fields = {f.get("typeName"): f.get("value") for f in ((v.get("metadataBlocks") or {}).get("citation") or {}).get("fields") or []}
                lic = v.get("license")
                lic = (lic.get("name") if isinstance(lic, dict) else lic) or v.get("termsOfUse") or ""
                names = [person_from_name(((a.get("authorName") or {}).get("value"))) for a in fields.get("author") or []]
                pubs = [((p.get("publicationIDNumber") or {}).get("value")) for p in fields.get("publication") or []]
                return {"source": "Dataverse record", "license": lic, "title": fields.get("title") or "",
                        "authors": ", ".join(n for n in names if n), "author": names[0] if names else "",
                        "year": _year(v.get("releaseTime")), "paper_dois": [clean_doi(x) for x in pubs if clean_doi(x)]}
        if doi:
            d = datacite_work(doi, fetch)
            if d:
                return dict(d, source="DataCite record")
    except Exception:  # noqa: BLE001
        return None
    return None


# ---------------------------------------------------------------- web pages and links
class _Meta(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            a = dict(attrs)
            n = (a.get("name") or a.get("property") or "").lower()
            if n and a.get("content"):
                self.tags.append((n, a["content"].strip()))


def page_meta(html_text):
    p = _Meta()
    try:
        p.feed(html_text[:3_000_000])
    except Exception:  # noqa: BLE001
        pass
    doi = ""
    for n, c in p.tags:
        if n in ("citation_doi", "prism.doi", "dc.identifier", "dc.identifier.doi", "bepress_citation_doi", "doi") and clean_doi(c):
            doi = clean_doi(c)
            break
    get = lambda *ks: next((c for n, c in p.tags if n in ks), "")
    authors = [person_from_name(c) for n, c in p.tags if n in ("citation_author", "dc.creator")]
    return {"doi": doi, "title": get("citation_title", "dc.title"), "authors": ", ".join(a for a in authors if a),
            "author": authors[0] if authors else "",
            "year": _year(get("citation_publication_date", "citation_date", "citation_online_date", "dc.date")),
            "venue": get("citation_journal_title")}


def doi_from_link(s, fetch):
    """A pasted DOI or paper link -> {'doi', 'page': {...} or None, 'pdf': bytes or None}."""
    s = str(s or "").strip()
    out = {"doi": "", "page": None, "pdf": None}
    if not s:
        return out
    d = clean_doi(s)
    if d:
        out["doi"] = d
        return out
    url = s if "://" in s else ("https://" + s if re.match(r"[\w.-]+\.[a-z]{2,}/", s) else "")
    if not url:
        m = DOI_RE.search(s)
        out["doi"] = _trim_doi(m.group(0)) if m else ""
        return out
    u = urllib.parse.urlparse(url)
    host, path = (u.hostname or "").lower().replace("www.", ""), urllib.parse.unquote(u.path)
    if host.endswith("arxiv.org"):
        m = re.search(r"/(?:abs|pdf|html)/((?:\d{4}\.\d{4,5})|(?:[a-z.-]+/\d{7}))(v\d+)?", path, re.I)
        if m:
            out["doi"] = "10.48550/arXiv." + m.group(1)
            return out
    if host.endswith("biorxiv.org") or host.endswith("medrxiv.org"):
        m = re.search(r"/content/(?:early/[\d/]+/)?(10\.1101/[\d.]+)", path)
        if m:
            out["doi"] = re.sub(r"v\d+$", "", m.group(1)).rstrip(".")
            return out
    if "pubmed" in host or "/pubmed/" in path:
        m = re.search(r"/(?:pubmed/)?(\d{5,9})/?$", path)
        if m:
            w = openalex_work("", fetch, pmid=m.group(1))
            if w and w.get("doi"):
                out["doi"] = w["doi"]
                return out
    m = re.search(r"(10\.\d{4,9}/[^?#\s]+)", path + ("?" + u.query if u.query else ""))
    if m:
        out["doi"] = _trim_doi(re.sub(r"[?&#].*$", "", m.group(1)))
        if out["doi"]:
            return out
    try:
        body, ctype = fetch(url, "text/html,application/pdf")
    except Exception:  # noqa: BLE001
        return out
    if body[:5] == b"%PDF-" or "pdf" in (ctype or "").lower():
        out["pdf"] = body
        return out
    pm = page_meta(body.decode("utf-8", "replace"))
    out["doi"], out["page"] = pm["doi"], pm
    return out


# ---------------------------------------------------------------- PDFs
def _pdf_string(raw):
    """Decode a PDF literal string body (without the outer parentheses) or a hex string."""
    if raw.startswith(b"<"):
        h = re.sub(rb"[^0-9A-Fa-f]", b"", raw)
        b = bytes.fromhex((h + b"0" * (len(h) % 2)).decode())
    else:
        b, i, out = raw, 0, bytearray()
        esc = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}
        while i < len(b):
            c = b[i:i + 1]
            if c == b"\\" and i + 1 < len(b):
                n = b[i + 1:i + 2]
                m = re.match(rb"[0-7]{1,3}", b[i + 1:i + 4])
                if m:
                    out.append(int(m.group(0), 8) & 255)
                    i += 1 + len(m.group(0))
                    continue
                out += esc.get(n, b"" if n in b"\r\n" else n)
                i += 2
                continue
            out += c
            i += 1
        b = bytes(out)
    if b[:2] == b"\xfe\xff":
        return b[2:].decode("utf-16-be", "replace")
    return b.decode("latin-1")


_LIT = rb"\((?:\\.|[^\\()]|\((?:\\.|[^\\()])*\))*\)"


def _streams(data, budget=80_000_000):
    """Raw and zlib-inflated stream bodies (FlateDecode), images skipped."""
    out, total = [], 0
    for m in re.finditer(rb"stream(?:\r\n|\n|\r)", data):
        if len(out) >= 3000 or total > budget:
            break
        start = m.end()
        end = data.find(b"endstream", start)
        if end < 0:
            break
        head = data[max(0, m.start() - 400):m.start()]
        if re.search(rb"/Subtype\s*/Image|/DCTDecode|/JPXDecode|/FontFile", head[head.rfind(b"<<"):] if b"<<" in head else head):
            continue
        chunk = data[start:end]
        try:
            body = zlib.decompressobj().decompress(chunk, 40_000_000)
        except zlib.error:
            body = chunk
        total += len(body)
        out.append(body)
    return out


def _content_text(s):
    """Text shown by Tj/TJ operators in a content stream (fonts with plain encodings only)."""
    parts = []
    for m in re.finditer(rb"\[((?:" + _LIT + rb"|<[0-9A-Fa-f\s]*>|[^\]])*)\]\s*TJ|(" + _LIT + rb")\s*(?:Tj|'|\")|(T\*|(?:Td|TD|Tm|ET)\b)", s):
        if m.group(1) is not None:
            for t in re.finditer(rb"(" + _LIT + rb")|(-?\d+(?:\.\d+)?)", m.group(1)):
                if t.group(1):
                    parts.append(_pdf_string(t.group(1)[1:-1]))
                elif float(t.group(2)) < -250:
                    parts.append(" ")
        elif m.group(2) is not None:
            parts.append(_pdf_string(m.group(2)[1:-1]))
        else:
            parts.append("\n" if m.group(3) in (b"ET", b"T*") else " ")
    return re.sub(r"[ \t]+", " ", "".join(parts))


def _pdftotext(data):
    exe = shutil.which("pdftotext")
    if not exe:
        return ""
    try:
        with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
            f.write(data)
            f.flush()
            r = subprocess.run([exe, "-q", "-l", "40", "-enc", "UTF-8", f.name, "-"], capture_output=True, timeout=60)
        return r.stdout.decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return ""


_REFS = re.compile(r"^\s*(?:\d+\.?\s*)?(References|REFERENCES|Bibliography|BIBLIOGRAPHY|Literature [Cc]ited|LITERATURE CITED|"
                   r"Works [Cc]ited|Reference [Ll]ist)\s*:?\s*$", re.M)


def pdf_info(data):
    """{'candidates': [{'doi', 'where', 'in_refs'}], 'title', 'authors', 'text'} from PDF bytes, best evidence first."""
    data = bytes(data or b"")
    streams = _streams(data)
    blobs = [data] + streams
    cands, title, authors = [], "", ""

    def add(doi, where, in_refs=False):
        doi = _trim_doi(doi)
        if doi and doi.lower() not in {c["doi"].lower() for c in cands}:
            cands.append({"doi": doi, "where": where, "in_refs": in_refs})

    for b in blobs:   # XMP metadata
        for m in re.finditer(rb"<(prism:doi|pdfx:doi|crossmark:DOI|dc:identifier)[^>]*>\s*(?:<rdf:\w+>\s*<rdf:li[^>]*>)?\s*([^<]{6,200})<", b):
            d = clean_doi(m.group(2).decode("utf-8", "replace"))
            if d:
                add(d, "metadata")
        for m in re.finditer(rb"(?:prism:doi|pdfx:doi|crossmark:DOI)=\"([^\"]{6,200})\"", b):
            if clean_doi(m.group(1).decode("utf-8", "replace")):
                add(clean_doi(m.group(1).decode("utf-8", "replace")), "metadata")
        if not title:
            m = re.search(rb"<dc:title>.*?<rdf:li[^>]*>([^<]{4,400})</rdf:li>", b, re.S)
            title = m.group(1).decode("utf-8", "replace").strip() if m else ""
        if not authors:
            m = re.search(rb"<dc:creator>(.*?)</dc:creator>", b, re.S)
            if m:
                names = [person_from_name(x.decode("utf-8", "replace")) for x in re.findall(rb"<rdf:li[^>]*>([^<]{2,120})</rdf:li>", m.group(1))]
                authors = ", ".join(n for n in names if n)
    for b in blobs:   # the Info dictionary (also inside compressed object streams)
        for m in re.finditer(rb"<<(?:(?!<<|>>).){0,4000}?/(?:Producer|Creator|CreationDate|ModDate)(?:(?!<<|>>).){0,4000}?>>", b, re.S):
            dct = m.group(0)
            for k in (rb"doi", rb"DOI", rb"Subject", rb"WPS-ARTICLEDOI", rb"Keywords"):
                v = re.search(rb"/" + k + rb"\s*(" + _LIT + rb"|<[0-9A-Fa-f\s]+>)", dct)
                if v:
                    t = _pdf_string(v.group(1)[1:-1] if v.group(1)[:1] == b"(" else v.group(1))
                    for dm in DOI_RE.finditer(t):
                        add(dm.group(0), "metadata")
            v = re.search(rb"/Title\s*(" + _LIT + rb"|<[0-9A-Fa-f\s]+>)", dct)
            if v and not title:
                t = _pdf_string(v.group(1)[1:-1] if v.group(1)[:1] == b"(" else v.group(1)).strip()
                if len(t.split()) >= 3 and not re.search(r"\.(docx?|tex|pdf|indd)$|^Microsoft Word", t, re.I):
                    title = t
    text = _pdftotext(data)
    if len(text.strip()) < 200:
        text = "\n".join(t for t in (_content_text(s) for s in streams if re.search(rb"T[Jj]\b", s)) if t.strip())
    text = re.sub(r"(10\.\d{4,9}/)[ \t]+", r"\1", text[:3_000_000])   # a DOI broken after its prefix
    ref = _REFS.search(text, len(text) // 10 if len(text) > 2000 else 0)
    cut = ref.start() if ref else len(text)
    for m in DOI_RE.finditer(text):
        add(m.group(0), "text", in_refs=m.start() >= cut)
    return {"candidates": cands, "title": title, "authors": authors, "text": text[:cut][:20000] or text[:20000]}


def pick_pdf_doi(info, fetch, cache=None):
    """The paper's own DOI: one Crossref confirms by title, else the earliest candidate outside the reference list."""
    cache = {} if cache is None else cache
    own = [c["doi"] for c in info["candidates"] if not c["in_refs"]][:6]
    refs = [c["doi"] for c in info["candidates"] if c["in_refs"]][:3]
    for d in own + refs:
        if d not in cache:
            cache[d] = crossref_work(d, fetch)
        cr = cache[d]
        if cr and title_match(cr["title"], info.get("title"), info.get("text", "")[:8000]):
            return d
    return own[0] if own else ""


# ---------------------------------------------------------------- the paper file among the submission's files
def paper_entry(meta, files):
    """The file entry the contributor marked as the paper (role 'paper', or the stored name in meta.paper_file), or None."""
    for f in files or []:
        if f.get("role") == "paper" or (meta.get("paper_file") and f.get("stored") == meta.get("paper_file")):
            return f
    return None


# ---------------------------------------------------------------- enrich
def enrich(meta, files=None, link="", paper=None, fetch=None):
    """(fields to merge into meta, found [{field, label, value, source}], missing [field]). Never raises, never overwrites
    a value the contributor gave."""
    fetch = fetch or default_fetch
    meta = dict(meta or {})
    have = lambda k: str(meta.get(k) if meta.get(k) is not None else "").strip() != ""
    got = {}

    def put(field, value, source):
        if value in (None, "") or have(field) or field in got:
            return
        got[field] = (value, source)

    try:
        _enrich(meta, files, link, paper, fetch, have, put, got)
    except Exception:  # noqa: BLE001  (a missing value must never block processing)
        pass
    fields = {k: v for k, (v, _) in got.items()}
    found = [{"field": k, "label": LABELS.get(k, k), "value": v, "source": s} for k, (v, s) in got.items()]
    final = dict(meta, **fields)
    missing = [k for k in FIELDS if str(final.get(k) if final.get(k) is not None else "").strip() == ""]
    return fields, found, missing


def _enrich(meta, files, link, paper, fetch, have, put, got):
    cache = {}
    doi, doi_src, page, pdf = clean_doi(meta.get("doi")), "", None, None
    if not doi and have("doi"):          # a link typed in the DOI box: use it for lookups, keep what they typed
        doi = doi_from_link(meta["doi"], fetch).get("doi", "")
    if not doi and meta.get("paper_url"):
        r = doi_from_link(meta["paper_url"], fetch)
        doi, doi_src, page, pdf = r["doi"], "the paper link", r["page"], r["pdf"]
    if paper is not None and not isinstance(paper, (bytes, bytearray)):
        try:
            with open(paper, "rb") as fh:
                paper = fh.read(MAX_BYTES)
        except OSError:
            paper = None
    pinfo = None
    for src_bytes, label in ((paper, "the paper PDF"), (pdf, "the paper link")):
        if not doi and src_bytes:
            pinfo = pdf_info(src_bytes)
            doi = pick_pdf_doi(pinfo, fetch, cache)
            doi_src = label if doi else doi_src
        elif src_bytes and pinfo is None:
            pinfo = pdf_info(src_bytes)
    data_link = link or meta.get("repo") or ""
    repo = repo_meta(data_link, fetch) if data_link else None
    if not doi and repo:
        for d in repo.get("paper_dois") or []:
            if d not in cache:
                cache[d] = crossref_work(d, fetch)
            if cache[d]:
                doi, doi_src = d, repo["source"]
                break
    if doi and doi_src:
        put("doi", doi, doi_src)
    cr = (cache.get(doi) if doi in cache else crossref_work(doi, fetch)) if doi else None
    oa = openalex_work(doi, fetch) if doi else None
    dc = datacite_work(doi, fetch) if doi and not cr else None
    for rec, src in ((cr, "Crossref"), (oa, "OpenAlex"), (dc, "DataCite")):
        if rec:
            for k in ("title", "authors", "author", "year", "venue"):
                put(k, rec.get(k), src)
    if oa and oa.get("last_institution"):
        fam = (cr or {}).get("last_family") or oa.get("last_name")
        put("lab", f"{fam} ({oa['last_institution']})" if fam else oa["last_institution"], "OpenAlex")
    if cr and cr.get("last_affiliation") and cr.get("last_family"):
        put("lab", f"{cr['last_family']} ({cr['last_affiliation']})", "Crossref")
    if pinfo:
        put("title", pinfo.get("title"), "the paper PDF")
        put("authors", pinfo.get("authors"), "the paper PDF")
        put("author", (pinfo.get("authors") or "").split(", ")[0], "the paper PDF")
    if page:
        for k in ("title", "authors", "author", "year", "venue"):
            put(k, page.get(k), "the paper's web page")
    if repo:
        lic, stated = map_license(repo.get("license"))
        put("license", lic, repo["source"])
        put("license_stated", stated, repo["source"])
        for k in ("title", "authors", "author", "year"):
            put(k, repo.get(k), repo["source"])
    val = lambda k: meta.get(k) if have(k) else (got.get(k) or (None,))[0]
    author = val("author") or (val("authors") or "").split(",")[0].strip() or None
    put("name", make_name(author, val("year"), (cr or {}).get("venue_short") or ""), "made from the lead author and year")
