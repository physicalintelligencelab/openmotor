"""Tests for tools/intake/paper_meta.py and the paper handling in worker.py. No network: every fetch is mocked.

Run from the repository root:  python3 -I -m unittest discover -s tools/intake/tests
"""
import importlib.util
import io
import json
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

INTAKE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(INTAKE))
import paper_meta as pm  # noqa: E402


def load_worker():
    spec = importlib.util.spec_from_file_location("intake_worker", INTAKE / "worker.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeFetch:
    """URL -> dict (served as JSON), bytes or (bytes, content type). Unknown URLs fail like a 404."""

    def __init__(self, routes=None):
        self.routes, self.calls = routes or {}, []

    def __call__(self, url, accept=None):
        self.calls.append(url)
        for key, val in self.routes.items():
            if url == key or url.startswith(key):
                if isinstance(val, dict):
                    return json.dumps(val).encode(), "application/json"
                if isinstance(val, tuple):
                    return val
                return val, "text/html"
        raise OSError("404 " + url)


def failing_fetch(url, accept=None):
    raise OSError("network down")


def make_pdf(lines, info_title=None, compress=True):
    """A small, valid PDF whose page shows `lines` (one Tj per line) in a FlateDecode content stream."""
    esc = lambda t: t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    content = "BT /F1 11 Tf 72 740 Td 14 TL\n" + "\n".join(f"({esc(l)}) Tj T*" for l in lines) + "\nET\n"
    raw = content.encode("latin-1")
    stream = zlib.compress(raw) if compress else raw
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d%s >>\nstream\n" % (len(stream), b" /Filter /FlateDecode" if compress else b"") + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    if info_title:
        objs.append(b"<< /Title (" + esc(info_title).encode("latin-1") + b") /Producer (Test) /CreationDate (D:20240101) >>")
    out, offs = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % x for x in offs)
    out += b"trailer\n<< /Size %d /Root 1 0 R%s >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objs) + 1, b" /Info 6 0 R" if info_title else b"", xref)
    return bytes(out)


def crossref_msg(title, authors, year, venue, short=""):
    return {"message": {"title": [title], "author": [{"given": g, "family": f} for g, f in authors],
                        "issued": {"date-parts": [[year, 3]]}, "container-title": [venue],
                        "short-container-title": [short] if short else []}}


TITLE = "Implicit adaptation of reaching in older adults"
OWN_DOI = "10.1152/jn.00321.2024"
REF_DOI = "10.1016/j.cub.2019.01.001"


class TestEnrichDoiAndZenodo(unittest.TestCase):
    """(a) only a DOI and a Zenodo link."""

    def setUp(self):
        self.fetch = FakeFetch({
            "https://api.crossref.org/works/" + OWN_DOI: crossref_msg(
                TITLE, [("Jonathan S.", "Tsay"), ("Richard B.", "Ivry")], 2024, "Journal of Neurophysiology", "J Neurophysiol"),
            "https://api.openalex.org/works/doi:" + OWN_DOI: {
                "id": "W1", "doi": "https://doi.org/" + OWN_DOI, "display_name": TITLE, "publication_year": 2024,
                "authorships": [
                    {"author_position": "first", "author": {"display_name": "Jonathan S. Tsay"},
                     "institutions": [{"display_name": "Carnegie Mellon University"}]},
                    {"author_position": "last", "author": {"display_name": "Richard B. Ivry"},
                     "institutions": [{"display_name": "University of California, Berkeley"}]}]},
            "https://zenodo.org/api/records/1234567": {
                "metadata": {"title": "Data for: implicit adaptation", "license": {"id": "cc-by-4.0"},
                             "creators": [{"name": "Tsay, Jonathan S."}], "publication_date": "2024-02-01"}},
        })

    def test_fills_everything_with_sources(self):
        meta = {"doi": OWN_DOI, "repo": "https://zenodo.org/records/1234567", "email": "x@y.org"}
        fields, found, missing = pm.enrich(meta, [], "", None, self.fetch)
        self.assertEqual(fields["title"], TITLE)
        self.assertEqual(fields["authors"], "Tsay JS, Ivry RB")
        self.assertEqual(fields["author"], "Tsay JS")
        self.assertEqual(fields["year"], 2024)
        self.assertEqual(fields["venue"], "Journal of Neurophysiology")
        self.assertEqual(fields["lab"], "Ivry (University of California, Berkeley)")
        self.assertEqual(fields["license"], "CC BY 4.0")
        self.assertEqual(fields["name"], "Tsay2024_JNeurophysiol")
        self.assertNotIn("doi", fields)          # the contributor gave it
        self.assertNotIn("email", fields)
        self.assertNotIn("license_stated", fields)
        src = {f["field"]: f["source"] for f in found}
        self.assertEqual(src["title"], "Crossref")
        self.assertEqual(src["lab"], "OpenAlex")
        self.assertEqual(src["license"], "Zenodo record")
        self.assertTrue(all(set(f) == {"field", "label", "value", "source"} for f in found))
        self.assertEqual(missing, [])

    def test_never_overwrites_given_values(self):
        meta = {"doi": OWN_DOI, "title": "My own title", "license": "CC0", "repo": "https://zenodo.org/records/1234567"}
        fields, found, _ = pm.enrich(meta, [], "", None, self.fetch)
        self.assertNotIn("title", fields)
        self.assertNotIn("license", fields)
        self.assertNotIn("title", [f["field"] for f in found])


class TestEnrichPdfOnly(unittest.TestCase):
    """(b) only a paper PDF plus data files."""

    def pdf(self):
        return make_pdf([TITLE, "Jonathan S. Tsay and Richard B. Ivry", f"https://doi.org/{OWN_DOI}",
                         "Abstract. People adapt their reaching when a cursor is rotated. We measured hand angles in older and younger "
                         "adults across many trials and found that implicit adaptation was preserved with age in this task.",
                         "References", f"Smith J (2019) Some earlier work. Curr Biol. doi:{REF_DOI}"])

    def fetch(self):
        return FakeFetch({
            "https://api.crossref.org/works/" + OWN_DOI: crossref_msg(
                TITLE, [("Jonathan S.", "Tsay"), ("Richard B.", "Ivry")], 2024, "Journal of Neurophysiology", "J Neurophysiol"),
            "https://api.crossref.org/works/" + REF_DOI: crossref_msg(
                "A different paper about cerebellar learning", [("Jane", "Smith")], 2019, "Current Biology"),
        })

    def test_candidates_order_and_reference_guard(self):
        with mock.patch.object(pm, "_pdftotext", return_value=""):
            info = pm.pdf_info(self.pdf())
        dois = [(c["doi"], c["in_refs"]) for c in info["candidates"]]
        self.assertEqual(dois[0], (OWN_DOI, False))
        self.assertIn((REF_DOI, True), dois)

    def test_right_doi_and_crossref_fields(self):
        files = [{"stored": "paper.pdf", "name": "Tsay 2024.pdf", "size": 1, "role": "paper"},
                 {"stored": "data.csv", "name": "data.csv", "size": 10}]
        variants = [("stream parser", mock.patch.object(pm, "_pdftotext", return_value=""))]
        if pm.shutil.which("pdftotext"):
            variants.append(("pdftotext", mock.patch.object(pm, "MAX_BYTES", pm.MAX_BYTES)))
        for label, patch in variants:
            with self.subTest(label), patch:
                fields, found, missing = pm.enrich({"paper_file": "paper.pdf"}, files, "", self.pdf(), self.fetch())
                self.assertEqual(fields["doi"], OWN_DOI)
                self.assertEqual(fields["title"], TITLE)
                self.assertEqual(fields["authors"], "Tsay JS, Ivry RB")
                self.assertEqual(fields["year"], 2024)
                src = {f["field"]: f["source"] for f in found}
                self.assertEqual(src["doi"], "the paper PDF")
                self.assertEqual(src["title"], "Crossref")
                self.assertIn("license", missing)
                self.assertIn("lab", missing)

    def test_reference_doi_only_is_not_taken(self):
        pdf = make_pdf(["Some title of a paper", "References", f"Smith J (2019) doi:{REF_DOI}"])
        with mock.patch.object(pm, "_pdftotext", return_value=""):
            fields, _, missing = pm.enrich({}, [], "", pdf, self.fetch())
        self.assertNotIn("doi", fields)
        self.assertIn("doi", missing)

    def test_metadata_title_picks_confirmed_doi(self):
        # two DOIs before any reference heading: the one whose Crossref title matches the PDF title wins
        pdf = make_pdf([f"See also doi:{REF_DOI}", f"This article: doi:{OWN_DOI}"], info_title=TITLE)
        with mock.patch.object(pm, "_pdftotext", return_value=""):
            fields, _, _ = pm.enrich({}, [], "", pdf, self.fetch())
        self.assertEqual(fields["doi"], OWN_DOI)


class TestNothingFound(unittest.TestCase):
    """(c) no DOI in the PDF and every request failing."""

    def test_missing_without_raising(self):
        pdf = make_pdf(["A manuscript without any identifier", "Results were fine."])
        fields, found, missing = pm.enrich({"repo": "https://osf.io/abcde/"}, [], "", pdf, failing_fetch)
        self.assertEqual(fields, {})
        self.assertEqual(found, [])
        self.assertEqual(missing, pm.FIELDS)

    def test_garbage_inputs(self):
        for paper in (b"not a pdf", b"", "/nonexistent/paper.pdf", b"%PDF-1.4\nstream\n\x00\x01garbage"):
            fields, found, missing = pm.enrich({"paper_url": "https://example.org/x", "repo": "zenodo.org/records/9"},
                                               None, "", paper, failing_fetch)
            self.assertEqual(missing, pm.FIELDS)

    def test_pdf_info_title_used_when_no_registry(self):
        pdf = make_pdf(["Body text"], info_title="Grip force scaling in children with DCD")
        fields, found, _ = pm.enrich({}, [], "", pdf, failing_fetch)
        self.assertEqual(fields.get("title"), "Grip force scaling in children with DCD")
        self.assertEqual({f["source"] for f in found}, {"the paper PDF"})


class TestLinks(unittest.TestCase):
    """(d) DOIs from pasted strings and links."""

    def test_direct_forms(self):
        cases = {
            "10.1152/jn.00321.2024": "10.1152/jn.00321.2024",
            "doi: 10.1152/jn.00321.2024": "10.1152/jn.00321.2024",
            "https://doi.org/10.1038/s41586-020-2649-2": "10.1038/s41586-020-2649-2",
            "https://dx.doi.org/10.1371/journal.pone.0123456.": "10.1371/journal.pone.0123456",
            "https://journals.physiology.org/doi/full/10.1152/jn.00123.2023": "10.1152/jn.00123.2023",
            "https://onlinelibrary.wiley.com/doi/abs/10.1111/ejn.15000?af=R": "10.1111/ejn.15000",
            "https://www.frontiersin.org/articles/10.3389/fnhum.2019.00123/full": "10.3389/fnhum.2019.00123",
            "https://www.biorxiv.org/content/10.1101/2023.01.01.522000v2.full": "10.1101/2023.01.01.522000",
            "https://www.medrxiv.org/content/10.1101/2022.05.06.22274512v1": "10.1101/2022.05.06.22274512",
            "https://arxiv.org/abs/2301.01234v3": "10.48550/arXiv.2301.01234",
            "https://arxiv.org/pdf/2301.01234.pdf": "10.48550/arXiv.2301.01234",
        }
        for s, want in cases.items():
            with self.subTest(s):
                self.assertEqual(pm.doi_from_link(s, failing_fetch)["doi"], want)

    def test_pubmed_via_openalex(self):
        f = FakeFetch({"https://api.openalex.org/works/pmid:31234567": {"id": "W2", "doi": "https://doi.org/10.1523/JNEUROSCI.1234-19.2019"}})
        self.assertEqual(pm.doi_from_link("https://pubmed.ncbi.nlm.nih.gov/31234567/", f)["doi"], "10.1523/JNEUROSCI.1234-19.2019")

    def test_citation_meta_tags(self):
        page = (b'<html><head><meta name="citation_title" content="Reach adaptation">'
                b'<meta name="citation_doi" content="doi:10.1038/s41593-020-0001-1"></head></html>')
        f = FakeFetch({"https://www.nature.com/articles/s41593-020-0001-1": page})
        self.assertEqual(pm.doi_from_link("https://www.nature.com/articles/s41593-020-0001-1", f)["doi"], "10.1038/s41593-020-0001-1")
        dc = b'<meta name="DC.Identifier" content="10.7554/eLife.12345">'
        f = FakeFetch({"https://elifesciences.org/articles/12345": dc})
        self.assertEqual(pm.doi_from_link("https://elifesciences.org/articles/12345", f)["doi"], "10.7554/eLife.12345")

    def test_page_without_doi_gives_citation_fallback(self):
        page = (b'<meta name="citation_title" content="Timing in tapping"><meta name="citation_author" content="Repp, Bruno H.">'
                b'<meta name="citation_author" content="Su, Yi-Huang"><meta name="citation_publication_date" content="2013/05/01">')
        f = FakeFetch({"https://example.org/paper": page})
        fields, found, missing = pm.enrich({"paper_url": "https://example.org/paper"}, [], "", None, f)
        self.assertEqual(fields["title"], "Timing in tapping")
        self.assertEqual(fields["authors"], "Repp BH, Su YH")
        self.assertEqual(fields["year"], 2013)
        self.assertEqual({x["source"] for x in found if x["field"] != "name"}, {"the paper's web page"})
        self.assertIn("doi", missing)

    def test_link_serving_a_pdf_is_scanned(self):
        pdf = make_pdf([TITLE, f"doi:{OWN_DOI}"])
        f = FakeFetch({"https://lab.example.edu/papers/tsay.pdf": (pdf, "application/pdf"),
                       "https://api.crossref.org/works/" + OWN_DOI: crossref_msg(TITLE, [("J", "Tsay")], 2024, "J Neurophysiol")})
        with mock.patch.object(pm, "_pdftotext", return_value=""):
            fields, found, _ = pm.enrich({"paper_url": "https://lab.example.edu/papers/tsay.pdf"}, [], "", None, f)
        self.assertEqual(fields["doi"], OWN_DOI)
        self.assertEqual({x["field"]: x["source"] for x in found}["doi"], "the paper link")


class TestLicenses(unittest.TestCase):
    """(e) license mapping."""

    def test_mapping(self):
        cases = {"cc-by-4.0": ("CC BY 4.0", ""), "CC-By Attribution 4.0 International": ("CC BY 4.0", ""),
                 "CC0 1.0 Universal": ("CC0", ""), "https://spdx.org/licenses/CC0-1.0.html": ("CC0", ""),
                 "https://creativecommons.org/licenses/by-nc/4.0/": ("CC BY-NC 4.0", ""),
                 "Creative Commons Attribution Share Alike 4.0 International": ("CC BY-SA 4.0", ""),
                 "MIT": ("MIT", ""), "GPL-3.0-only": ("GPL-3.0", ""),
                 "CC BY 3.0": ("Other or not sure", "CC BY 3.0"), "Apache-2.0": ("Other or not sure", "Apache-2.0"),
                 "": ("", ""), "No license": ("", "")}
        for raw, want in cases.items():
            with self.subTest(raw):
                self.assertEqual(pm.map_license(raw), want)
        self.assertTrue(all(v[0] in pm.LICENSES + [""] for v in cases.values()))

    def test_unmapped_repository_license_is_stated(self):
        f = FakeFetch({"https://api.github.com/repos/lab/data": {"license": {"spdx_id": "Apache-2.0", "name": "Apache License 2.0"}}})
        fields, found, missing = pm.enrich({}, [], "https://github.com/lab/data", None, f)
        self.assertEqual(fields["license"], "Other or not sure")
        self.assertEqual(fields["license_stated"], "Apache-2.0")
        self.assertEqual({x["field"]: x["source"] for x in found}["license"], "GitHub repository")

    def test_other_repositories(self):
        f = FakeFetch({
            "https://api.figshare.com/v2/articles/34969099": {"title": "Data", "license": {"name": "CC0"}, "authors": []},
            "https://api.osf.io/v2/nodes/ab3cd/": {"data": {"attributes": {"title": "OSF data"}, "embeds": {"license": {
                "data": {"attributes": {"name": "CC-By Attribution-NonCommercial 4.0 International"}}}}}},
            "https://datadryad.org/api/v2/datasets/doi%3A10.5061%2Fdryad.abc123": {"title": "Dryad", "license": "https://spdx.org/licenses/CC0-1.0.html"},
            "https://api.datacite.org/dois/10.17632/xyz.1": {"data": {"attributes": {"titles": [{"title": "M"}], "rightsList": [{"rightsIdentifier": "cc-by-4.0"}]}}},
        })
        for link, want in [("https://figshare.com/articles/dataset/Data_for_x/34969099", "CC0"),
                           ("https://osf.io/ab3cd/", "CC BY-NC 4.0"),
                           ("https://datadryad.org/stash/dataset/doi:10.5061/dryad.abc123", "CC0"),
                           ("https://doi.org/10.17632/xyz.1", "CC BY 4.0")]:
            with self.subTest(link):
                self.assertEqual(pm.map_license(pm.repo_meta(link, f)["license"])[0], want)

    def test_no_stated_license_stays_empty(self):
        f = FakeFetch({"https://zenodo.org/api/records/42": {"metadata": {"title": "t"}}})
        fields, _, missing = pm.enrich({}, [], "https://zenodo.org/records/42", None, f)
        self.assertNotIn("license", fields)
        self.assertIn("license", missing)


class TestPaperIsNotData(unittest.TestCase):
    """(f) the paper is excluded from the data files and can never end up in a standardized ZIP."""

    @classmethod
    def setUpClass(cls):
        cls.w = load_worker()

    def sub(self):
        return {"id": "s1", "meta": {"paper_file": "paper.pdf"},
                "files": [{"stored": "paper.pdf", "name": "Tsay 2024.pdf", "size": 5, "role": "paper"},
                          {"stored": "data.csv", "name": "data.csv", "size": 6}]}

    def test_stage_files(self):
        with tempfile.TemporaryDirectory() as d:
            raw, pdir = Path(d, "raw"), Path(d, "paper")
            raw.mkdir()
            (raw / "paper.pdf").write_bytes(make_pdf(["x"]))
            (raw / "data.csv").write_text("a,b\n1,2\n")
            sub = self.sub()
            self.assertEqual([f["stored"] for f in self.w.data_files(sub)], ["data.csv"])
            p = self.w.stage_files(sub, raw, pdir)
            self.assertEqual(p, pdir / "paper.pdf")
            self.assertFalse((raw / "paper.pdf").exists())
            self.assertTrue(p.exists())
            self.assertEqual([s["file"] for s in json.loads((raw / "SOURCES.json").read_text())], ["data.csv"])
            # meta.paper_file alone (no role) also marks the paper
            sub2 = {"meta": {"paper_file": "p.pdf"}, "files": [{"stored": "p.pdf", "size": 1}, {"stored": "d.csv", "size": 1}]}
            self.assertEqual([f["stored"] for f in self.w.data_files(sub2)], ["d.csv"])

    def test_zip_checks(self):
        body = ("Participants made reaching movements to visual targets while the cursor was rotated by fifteen degrees. "
                "Hand angle was measured at peak velocity and implicit adaptation reached an asymptote after eighty trials. ") * 6
        with tempfile.TemporaryDirectory() as d:
            pdir = Path(d, "paper")
            pdir.mkdir()
            paper = make_pdf([TITLE, f"doi:{OWN_DOI}", body[:400], body[400:800]])
            (pdir / "paper.pdf").write_bytes(paper)
            (pdir / "paper.txt").write_text(f"{TITLE}\n{body}")
            names = ["paper.pdf", "Tsay 2024.pdf"]

            def zip_with(members):
                zp = Path(d, "t.zip")
                with zipfile.ZipFile(zp, "w") as z:
                    for n, b in dict({"DS/README.txt": "r", "DS/DS.csv": "a\n1\n"}, **members).items():
                        z.writestr(n, b)
                return zp

            codebook = make_pdf(["Codebook", "hand_angle: degrees, counter-clockwise positive", "trial: 0-based trial index"])
            self.assertEqual(self.w.zip_paper_problems(zip_with({}), pdir, names, OWN_DOI), [])
            cites = make_pdf(["Codebook", f"Please cite https://doi.org/{OWN_DOI}"])
            self.assertEqual(self.w.zip_paper_problems(zip_with({"DS/docs/cite.pdf": cites}), pdir, names, OWN_DOI), [],
                             "a codebook that cites the paper's DOI in its text still publishes")
            self.assertEqual(self.w.zip_paper_problems(zip_with({"DS/docs/codebook.pdf": codebook,
                                                                  "DS/docs/protocol.txt": "Step 1. Sit down. Step 2. Reach."}),
                                                         pdir, names, OWN_DOI), [])
            inner = io.BytesIO()
            with zipfile.ZipFile(inner, "w") as z:
                z.writestr("raw/article.pdf", paper)
            blocked = {"the paper under another name": {"DS/notes.dat": paper},
                       "the paper's own file name": {"DS/Tsay 2024.pdf": codebook},
                       "a PDF with the paper's DOI in its metadata": {"DS/preprint.pdf": make_pdf(["Preprint"]).replace(
                           b"%%EOF", f"<x:xmpmeta><prism:doi>{OWN_DOI}</prism:doi></x:xmpmeta>\n%%EOF".encode())},
                       "the extracted text, byte for byte": {"DS/x.txt": (pdir / "paper.txt").read_bytes()},
                       "the paper's text, lightly edited": {"DS/methods.txt": body.replace("fifteen", "15")},
                       "the paper inside a nested ZIP": {"DS/raw.zip": inner.getvalue()}}
            for label, members in blocked.items():
                with self.subTest(label):
                    self.assertTrue(self.w.zip_paper_problems(zip_with(members), pdir, names, OWN_DOI))


class TestLicenseAtApproval(unittest.TestCase):
    """The license the contributor picks when approving reaches the published ZIP's README."""

    @classmethod
    def setUpClass(cls):
        cls.w = load_worker()
        import stdlib
        cls.sha = staticmethod(stdlib.sha256)

    def build(self, d, license_lines):
        readme = "\r\n".join(["OpenMotor dataset DS", "", "Paper", "  Tsay JS (2024). T. J Neurophysiol.", "", "License"]
                               + license_lines + ["  Changes made: Participant codes reassigned.", "", "How this file was made",
                                                  "  One row is one trial."]) + "\r\n"
        zp, rp = Path(d, "DS.zip"), Path(d, "DS.json")
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("DS/columns.csv", "column,description\nhand_angle,deg\n")
            z.writestr("DS/DS.csv", "subject,trial,hand_angle\n" + "".join(f"1,{i},{i * 0.5}\n" for i in range(5000)))
            z.writestr("DS/README.txt", readme)
            z.writestr("DS/samples/s1.csv", "t,x\n0,1\n")
        rp.write_text(json.dumps({"id": "DS", "zip_sha256": self.sha(zp), "zip_bytes": zp.stat().st_size, "checks": []}))
        return zp, rp

    def readme(self, zp):
        with zipfile.ZipFile(zp) as z:
            return z.read("DS/README.txt").decode()

    def test_license_set_at_approval(self):
        with tempfile.TemporaryDirectory() as d:
            # what release() writes for an empty license
            zp, rp = self.build(d, ["  The authors posted these data without a license. This converted version is shared with credit to the",
                                    "  authors and will be removed on request (open an issue at the OpenMotor GitHub repository)."])
            self.w.note_preview_license(zp, rp, "DS", {"license": ""})
            text = self.readme(zp)
            self.assertIn("The authors choose the license when they approve publication; see the OpenMotor listing.", text)
            self.assertNotIn("without a license", text)
            self.assertNotIn("None", text)
            rec = json.loads(rp.read_text())
            self.assertEqual((rec["readme_license"], rec["zip_sha256"]), ("", self.sha(zp)))
            previewed = zp.read_bytes()
            with zipfile.ZipFile(zp) as z:
                before = {i.filename: (z.read(i), i.CRC, i.compress_type, i.date_time) for i in z.infolist()}

            self.assertEqual(self.w.settle_license(zp, rp, "DS", {"license": "CC BY 4.0"}), "")
            text = self.readme(zp)
            self.assertIn("The original data are licensed CC BY 4.0 by their authors (https://creativecommons.org/licenses/by/4.0/).", text)
            self.assertIn("  Changes made: Participant codes reassigned.\r\n\r\nHow this file was made", text)
            self.assertNotIn("choose the license", text)
            with zipfile.ZipFile(zp) as z:
                after = {i.filename: (z.read(i), i.CRC, i.compress_type, i.date_time) for i in z.infolist()}
            self.assertEqual(list(after), list(before))
            for n in before:
                if n != "DS/README.txt":
                    self.assertEqual(after[n], before[n], n)
            rec = json.loads(rp.read_text())
            self.assertEqual(rec["zip_sha256"], self.sha(zp))
            self.assertEqual(rec["zip_bytes"], zp.stat().st_size)
            self.assertEqual(rec["license_set_at_approval"], {"from": "", "to": "CC BY 4.0", "previewed_sha256": self.sha_bytes(previewed)})
            patched = zp.read_bytes()
            # publish() downloads the previewed ZIP again: the same rewrite gives the same file
            zp.write_bytes(previewed)
            self.assertEqual(self.w.settle_license(zp, rp, "DS", {"license": "CC BY 4.0"}), "")
            self.assertEqual(zp.read_bytes(), patched)
            # a different file is refused
            zp.write_bytes(previewed[:-30] + b"x" * 30)
            self.assertTrue(self.w.settle_license(zp, rp, "DS", {"license": "CC BY 4.0"}))

    def test_same_license_leaves_zip_untouched(self):
        with tempfile.TemporaryDirectory() as d:
            zp, rp = self.build(d, ["  The original data are licensed CC0 by their authors ().",
                                    "  This converted version is shared under the same license."])
            self.w.note_preview_license(zp, rp, "DS", {"license": "CC0"})
            zb, rb = zp.read_bytes(), rp.read_text()
            self.assertEqual(self.w.settle_license(zp, rp, "DS", {"license": "CC0"}), "")
            self.assertEqual(zp.read_bytes(), zb)
            self.assertEqual(json.loads(rp.read_text()), json.loads(rb))

    @staticmethod
    def sha_bytes(b):
        import hashlib
        return hashlib.sha256(b).hexdigest()


class _Shape(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = load_worker()

    def test_citation_fields_shape(self):
        m = {"name": "Tsay2024", "title": "T", "author": "Tsay JS", "authors": "Tsay JS, Ivry RB", "year": 2024,
             "doi": OWN_DOI, "lab": "", "license": ""}
        found, missing = self.w.citation_fields(m, {}, "meta", {"title": "Crossref"})
        self.assertEqual(missing, ["lab", "license"])
        by = {f["field"]: f for f in found}
        self.assertEqual(by["title"], {"field": "title", "label": "Title", "value": "T", "source": "Crossref"})
        self.assertEqual(by["name"]["source"], "your submission")


if __name__ == "__main__":
    unittest.main()
