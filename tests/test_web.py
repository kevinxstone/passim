"""The upload front end: auth, the input rejections, and the privacy promise.

The marking itself is covered by test_toa.py; what matters here is that a
brief cannot be reached without the password, that bad input produces a
sentence rather than a traceback, and that nothing survives the request.
"""
import glob
import io
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))

BRIEF = ROOT / "input" / "mjma-response.docx"
PASSWORD = "test-password-1234"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", PASSWORD)
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    for mod in [m for m in list(sys.modules) if m == "app"]:
        del sys.modules[mod]
    import app as webapp
    webapp.PASSWORD = PASSWORD
    webapp.app.config["TESTING"] = True
    return webapp.app.test_client()


@pytest.fixture
def authed(client):
    client.post("/login", data={"password": PASSWORD})
    return client


def _upload(c, path, name):
    return c.post("/mark", content_type="multipart/form-data",
                  data={"docx": (io.BytesIO(Path(path).read_bytes()), name)})


def test_every_page_requires_the_password(client):
    for path in ("/", "/download/anything", "/discard/anything"):
        r = client.get(path)
        assert r.status_code == 302 and "/login" in r.headers["Location"]
    assert client.post("/login", data={"password": "wrong"}).status_code == 401
    # health is deliberately open: Railway polls it unauthenticated
    assert client.get("/health").status_code == 200


def test_a_password_protected_server_refuses_to_run_without_one(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "")
    for mod in [m for m in list(sys.modules) if m == "app"]:
        del sys.modules[mod]
    import app as webapp
    webapp.PASSWORD = ""
    webapp.app.config["TESTING"] = True
    r = webapp.app.test_client().get("/login")
    assert r.status_code == 503 and b"APP_PASSWORD" in r.data


@pytest.mark.parametrize("name, body, expect", [
    # a real format we do not read, named plainly
    ("brief.doc", b"\xd0\xcf\x11\xe0", "neither a Word document nor a PDF"),
    ("brief.rtf", b"{\\rtf1", "neither a Word document nor a PDF"),
    # right extension, unreadable content
    ("brief.docx", b"this is not a zip", "not a readable"),
    ("brief.pdf", b"%PDF-1.4 truncated", "could not be read as a PDF"),
])
def test_bad_input_gets_a_sentence_not_a_traceback(authed, tmp_path, name, body, expect):
    f = tmp_path / name
    f.write_bytes(body)
    r = _upload(authed, f, name)
    assert r.status_code == 400
    text = r.get_data(as_text=True)
    assert expect in text
    assert "Traceback" not in text and "File \"" not in text


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_marking_a_brief_returns_a_document_word_can_build(authed):
    r = _upload(authed, BRIEF, "client brief.docx")
    assert r.status_code == 200
    page = r.get_data(as_text=True)
    # the count the tool reports, and the step the operator must still perform
    assert re.search(r"\d+ authorities found", page)
    assert "F9" in page and "Update page numbers only" in page

    token = re.search(r"/download/([\w-]+)", page).group(1)
    dl = authed.get(f"/download/{token}")
    assert dl.status_code == 200
    assert dl.data[:2] == b"PK"                     # a real .docx
    assert "client brief-marked.docx" in dl.headers["Content-Disposition"]

    # the marks are really there (a .docx is a zip: read the part, don't grep bytes)
    import zipfile
    xml = zipfile.ZipFile(io.BytesIO(dl.data)).read("word/document.xml").decode("utf8")
    assert xml.count(" TA ") > 50 and "TOA \\h" in xml.replace("&quot;", '"')

    # discarding really discards
    authed.get(f"/discard/{token}")
    assert authed.get(f"/download/{token}").status_code == 404


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_nothing_is_left_on_disk_after_a_request(authed):
    before = set(glob.glob("/tmp/toa-*")) | set(glob.glob("/var/folders/**/toa-*"))
    _upload(authed, BRIEF, "brief.docx")
    after = set(glob.glob("/tmp/toa-*")) | set(glob.glob("/var/folders/**/toa-*"))
    assert after == before


def test_finished_documents_expire_and_are_capped(authed, monkeypatch):
    import app as webapp
    store = webapp._Results(ttl=0, cap=3)
    tok = store.put({"data": b"x", "audit": "", "name": "a.docx"})
    assert store.get(tok) is None                   # ttl 0 -> already gone

    store = webapp._Results(ttl=999, cap=3)
    toks = [store.put({"data": b"x", "audit": "", "name": f"{i}.docx"})
            for i in range(6)]
    assert sum(store.get(t) is not None for t in toks) <= 3
    assert store.get(toks[-1]) is not None          # the newest survives


def test_an_oversized_upload_is_refused_with_the_limit_named(authed):
    import app as webapp
    limit = webapp.app.config["MAX_CONTENT_LENGTH"]
    r = authed.post("/mark", content_type="multipart/form-data",
                    data={"docx": (io.BytesIO(b"0" * (limit + 1024)), "big.docx")})
    assert r.status_code == 413
    assert str(webapp.MAX_UPLOAD_MB) in r.get_data(as_text=True)


# ---- the two modes ----------------------------------------------------------

def _upload_mode(c, path, name, mode):
    return c.post("/mark", content_type="multipart/form-data",
                  data={"docx": (io.BytesIO(Path(path).read_bytes()), name),
                        "mode": mode})


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_review_mode_reports_the_gaps_and_produces_no_document(authed):
    """The brief's own table omits authorities its body cites. Review mode
    names them, says where to look, and hands back nothing to file."""
    r = _upload_mode(authed, BRIEF, "brief.docx", "review")
    assert r.status_code == 200
    page = r.get_data(as_text=True)

    assert "missing from the table" in page
    for cite in ["Gerstein v. Pugh", "County of Riverside", "Cheng Fan Kwok"]:
        assert cite in page
    # a place to look: an estimated page, a heading, and the quoted passage
    assert "~p. " in page and "ARGUMENT" in page
    assert "<mark>" in page                     # the citation is highlighted
    # and nothing to download
    assert "/download/" not in page
    assert "fn" not in page or "F9" not in page


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_generate_mode_warns_that_the_table_must_be_checked(authed):
    r = _upload_mode(authed, BRIEF, "brief.docx", "generate")
    assert r.status_code == 200
    page = r.get_data(as_text=True)
    assert "Check this table before you file it" in page
    assert "gets things wrong" in page
    assert "/download/" in page and "F9" in page
    # every entry is listed with somewhere to look
    assert "What will be in your table" in page
    assert "Gerstein v. Pugh" in page and "<mark>" in page


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_an_unknown_mode_falls_back_to_building(authed):
    r = _upload_mode(authed, BRIEF, "brief.docx", "nonsense")
    assert r.status_code == 200 and "/download/" in r.get_data(as_text=True)


def test_review_of_a_document_with_no_table_says_so(authed, tmp_path):
    from docx import Document as D
    d = D()
    for line in ["INTRODUCTION", "", "See Roe v. Wade, 410 U.S. 113 (1973)."]:
        d.add_paragraph(line)
    f = tmp_path / "notable.docx"
    d.save(f)
    r = _upload_mode(authed, f, "notable.docx", "review")
    assert r.status_code == 200
    page = r.get_data(as_text=True)
    assert "no Table of Authorities in this document" in page
    assert "Build a table" in page               # points at the other mode


def test_document_text_cannot_inject_markup_into_a_snippet(authed, tmp_path):
    """Snippets are quoted document text. It is escaped before the one
    highlight tag goes in, so a brief containing markup stays inert."""
    from docx import Document as D
    d = D()
    for line in ["TABLE OF AUTHORITIES", "",
                 "Roe v. Wade, 410 U.S. 113 (1973)\t5", "",
                 "INTRODUCTION", "",
                 "<script>alert(1)</script> See Doe v. Poe, 500 U.S. 44 (1991)."]:
        d.add_paragraph(line)
    f = tmp_path / "inject.docx"
    d.save(f)
    page = _upload_mode(authed, f, "inject.docx", "review").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_the_summary_boxes_jump_to_their_sections(authed):
    """A first-time reader should reach any finding in one click, not by
    scrolling. Every count box that has a section links to it, and every
    section it names exists on the page."""
    page = _upload_mode(authed, BRIEF, "brief.docx", "review").get_data(as_text=True)
    import re
    linked = set(re.findall(r'class="stat[^"]*" href="#([a-z]+)"', page))
    assert "missing" in linked, "the headline finding must be reachable"
    # every box that links has a section to land on, and vice versa
    for anchor in linked:
        assert f'id="{anchor}"' in page, f"nothing to land on at #{anchor}"
    for section in ("missing", "uncited", "pages", "unchecked"):
        if f'id="{section}"' in page:
            assert f'href="#{section}"' in page, f"#{section} has no jump link"
    # counts with no section behind them stay plain text
    assert 'href="#matched"' not in page


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_each_section_opens_with_a_scannable_table_of_its_findings(authed):
    page = _upload_mode(authed, BRIEF, "brief.docx", "review").get_data(as_text=True)
    assert page.count('class="scan"') >= 3          # missing, uncited, unchecked
    # every row links to the detail card for that finding, and it is there
    import re
    links = re.findall(r'<a href="#(m\d+)">', page)
    assert len(links) == 12                         # one per missing authority
    for anchor in links:
        assert f'id="{anchor}"' in page


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_the_build_page_is_navigable_by_category(authed):
    page = _upload_mode(authed, BRIEF, "brief.docx", "generate").get_data(as_text=True)
    import re
    cats = re.findall(r'href="#(cat-\d+)"', page)
    assert len(cats) >= 4                           # Cases, Statutes, Rules, ...
    for c in cats:
        assert f'id="{c}"' in page
    entries = re.findall(r'<a href="#(e\d+-\d+)">', page)
    assert len(entries) == 85                       # every authority is listed
    for e in entries[:5]:
        assert f'id="{e}"' in page


# ---- PDFs ------------------------------------------------------------------

PDF = ROOT / "input" / "dor-pcun-opp.pdf"


@pytest.mark.skipif(not PDF.exists(), reason="corpus PDF not present")
def test_a_pdf_can_be_reviewed_through_the_web(authed):
    r = _upload_mode(authed, PDF, "appeal brief.pdf", "review")
    assert r.status_code == 200
    page = r.get_data(as_text=True)
    assert "Rows in the table" in page
    assert "/download/" not in page             # nothing produced


@pytest.mark.skipif(not PDF.exists(), reason="corpus PDF not present")
def test_building_from_a_pdf_is_refused_with_the_reason_and_the_alternative(authed):
    r = _upload_mode(authed, PDF, "appeal brief.pdf", "generate")
    assert r.status_code == 200
    page = r.get_data(as_text=True)
    assert "cannot be built into a PDF" in page
    assert "Check this PDF instead" in page     # points at the mode that works
    assert "Word original" in page
    assert "/download/" not in page


def test_a_docx_renamed_to_pdf_is_handled_by_its_content(authed, tmp_path):
    """Extension is a hint; the format is decided by the bytes. A Word file
    named .pdf must still be markable."""
    f = tmp_path / "really-a-docx.pdf"
    f.write_bytes(BRIEF.read_bytes())
    r = _upload_mode(authed, f, "really-a-docx.pdf", "generate")
    assert r.status_code == 200
    assert "/download/" in r.get_data(as_text=True)


# ---- links: fetching a document, and sharing a result ----------------------

@pytest.fixture
def local_doc(monkeypatch, tmp_path):
    """A tiny http server offering the corpus brief, with the private-address
    guard opened for loopback only."""
    import http.server, socket, threading
    import toa.fetch as F
    real = F._public_address
    monkeypatch.setattr(F, "_public_address",
                        lambda h: None if h == "127.0.0.1" else real(h))
    body = BRIEF.read_bytes()

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):                                 # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    s0 = socket.socket(); s0.bind(("127.0.0.1", 0)); port = s0.getsockname()[1]; s0.close()
    srv = http.server.HTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}/petition.docx"
    srv.shutdown()


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_a_document_can_be_given_as_a_link_instead_of_a_file(authed, local_doc):
    r = authed.post("/mark", data={"url": local_doc, "mode": "review"})
    assert r.status_code == 200
    page = r.get_data(as_text=True)
    assert "missing from the table" in page
    assert "Send this check to someone" in page       # offers a share link


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_a_link_opens_the_check_directly_with_the_password(authed, local_doc, client):
    """The form the user asked for: everything in the query string."""
    import urllib.parse as up
    q = up.urlencode({"url": local_doc, "mode": "review", "key": PASSWORD})
    r = client.get(f"/check?{q}")                     # a FRESH client, no session
    assert r.status_code == 200
    assert "missing from the table" in r.get_data(as_text=True)


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_a_signed_share_link_works_without_the_password(authed, local_doc, client):
    page = authed.post("/mark", data={"url": local_doc, "mode": "review"}
                       ).get_data(as_text=True)
    import re
    share = re.search(r'value="(http[^"]*?/check\?[^"]*)"', page).group(1)
    from markupsafe import Markup
    share = str(Markup(share).unescape())
    assert "key=" not in share and "sig=" in share    # no password in the link
    path = share[share.index("/check"):]
    r = client.get(path)                              # fresh client, no session
    assert r.status_code == 200
    assert "missing from the table" in r.get_data(as_text=True)


def test_a_tampered_or_expired_share_link_is_refused(client):
    import time, urllib.parse as up
    import app as webapp
    doc = "https://example.com/brief.pdf"
    # right signature, expired
    exp = int(time.time()) - 10
    q = up.urlencode({"url": doc, "mode": "review", "exp": exp,
                      "sig": webapp._share_sig(doc, "review", exp)})
    assert client.get(f"/check?{q}").status_code == 403
    # live signature, but pointed at a different document
    exp = int(time.time()) + 600
    q = up.urlencode({"url": "https://evil.example/other.pdf", "mode": "review",
                      "exp": exp, "sig": webapp._share_sig(doc, "review", exp)})
    assert client.get(f"/check?{q}").status_code == 403
    # live signature, but escalated to the mode that writes a document
    q = up.urlencode({"url": doc, "mode": "generate", "exp": exp,
                      "sig": webapp._share_sig(doc, "review", exp)})
    assert client.get(f"/check?{q}").status_code == 403


def test_check_without_any_credential_asks_for_the_password_and_returns_there(client):
    import urllib.parse as up
    q = up.urlencode({"url": "https://example.com/brief.pdf", "mode": "review"})
    r = client.get(f"/check?{q}")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    with client.session_transaction() as sess:
        assert "/check" in sess["next"]


def test_the_server_will_not_fetch_its_own_network(authed):
    for target in ("http://169.254.169.254/latest/meta-data/",
                   "http://localhost:8080/admin",
                   "file:///etc/passwd"):
        r = authed.post("/mark", data={"url": target, "mode": "review"})
        assert r.status_code == 400
        body = r.get_data(as_text=True)
        assert "private network" in body or "http and https" in body


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_every_result_reached_by_link_offers_a_share_link(authed, local_doc):
    """A share link is the point of the URL form, so it must not depend on
    which result page you happen to land on."""
    for mode in ("review", "generate"):
        page = authed.post("/mark", data={"url": local_doc, "mode": mode}
                           ).get_data(as_text=True)
        assert "/check?" in page and "sig=" in page, f"no share link in {mode}"
    # an uploaded file has no URL to share, so it offers none
    page = _upload_mode(authed, BRIEF, "b.docx", "review").get_data(as_text=True)
    assert "Send this" not in page


def _app_with_env(monkeypatch, **env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("APP_PASSWORD", PASSWORD)
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    for mod in [m for m in list(sys.modules) if m == "app"]:
        del sys.modules[mod]
    import app as webapp
    webapp.PASSWORD = PASSWORD
    webapp.app.config["TESTING"] = True
    return webapp


def test_share_links_use_https_when_deployed_behind_the_proxy(monkeypatch):
    """Railway terminates TLS and forwards plain HTTP, so without the proxy
    middleware every absolute URL comes out http:// -- which for a share link
    means handing someone an insecure link to a legal document.

    Checked at the WSGI layer, which is where the middleware actually runs.
    """
    deployed = _app_with_env(monkeypatch, RAILWAY_ENVIRONMENT="production")
    seen = {}

    @deployed.app.route("/__sharetest")
    def _t():                                          # pragma: no cover
        seen["link"] = deployed.share_link("https://example.com/b.pdf", "review")
        return "ok"

    c = deployed.app.test_client()
    c.post("/login", data={"password": PASSWORD})
    c.get("/__sharetest", headers={"X-Forwarded-Proto": "https",
                                   "X-Forwarded-Host": "toa.example.com"})
    assert seen["link"].startswith("https://toa.example.com/check?")


def test_the_forwarded_scheme_is_ignored_when_not_deployed(monkeypatch):
    """Trusting that header off a proxy would let any caller choose the host
    its share links point at."""
    local = _app_with_env(monkeypatch)                 # no RAILWAY_ENVIRONMENT
    monkeypatch.delenv("RAILWAY_ENVIRONMENT", raising=False)
    seen = {}

    @local.app.route("/__sharetest2")
    def _t2():                                         # pragma: no cover
        seen["link"] = local.share_link("https://example.com/b.pdf", "review")
        return "ok"

    c = local.app.test_client()
    c.post("/login", data={"password": PASSWORD})
    c.get("/__sharetest2", headers={"X-Forwarded-Host": "evil.example.com"})
    assert "evil.example.com" not in seen["link"]


@pytest.mark.skipif(not PDF.exists(), reason="corpus PDF not present")
def test_a_pdf_review_says_it_is_the_less_reliable_input(authed):
    """Someone checking a PDF should be told, on the page, that this is the
    weaker path and that the Word original is better."""
    # HTML wraps freely, so compare against collapsed whitespace: the reader
    # sees one sentence however the template happens to be laid out
    page = " ".join(_upload_mode(authed, PDF, "brief.pdf", "review")
                    .get_data(as_text=True).split())
    assert "the weaker input" in page
    assert "If you have the Word original, check that instead" in page


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_a_word_review_does_not_carry_the_pdf_caveat(authed):
    page = " ".join(_upload_mode(authed, BRIEF, "brief.docx", "review")
                    .get_data(as_text=True).split())
    assert "the weaker input" not in page
    assert "the input this check handles best" in page


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_a_document_fetched_by_link_shows_its_name_and_a_link_back(authed, local_doc):
    page = " ".join(authed.post("/mark", data={"url": local_doc, "mode": "review"})
                    .get_data(as_text=True).split())
    assert "open the source document" in page
    assert local_doc in page                       # the link really points there
    assert "petition.docx" in page                 # and the filename is still shown


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_an_uploaded_document_offers_no_source_link(authed):
    page = _upload_mode(authed, BRIEF, "brief.docx", "review").get_data(as_text=True)
    assert "open the source document" not in page


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
@pytest.mark.parametrize("mode", ["review", "generate"])
def test_every_result_says_it_is_computer_generated_and_unreviewed(authed, mode):
    """A lawyer may open this from a link, having been sent it by someone else.
    Neither page may leave the impression a professional has looked at it."""
    page = " ".join(_upload_mode(authed, BRIEF, "brief.docx", mode)
                    .get_data(as_text=True).split())
    assert "computer generated" in page
    assert "no legal professional has" in page.lower()


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_every_page_carries_the_beta_notice(authed, client):
    """Including the ones a stranger lands on from a shared link, and the
    login page they see before that."""
    pages = [client.get("/login"),
             authed.get("/"),
             _upload_mode(authed, BRIEF, "b.docx", "review"),
             _upload_mode(authed, BRIEF, "b.docx", "generate")]
    for r in pages:
        body = " ".join(r.get_data(as_text=True).split())
        assert 'class="beta"' in body and ">Beta<" in body
        assert "computer generated" in body


# ---- sharing the results of an UPLOADED document ---------------------------

def _snapshot_link(page: str) -> str:
    import re
    from markupsafe import Markup
    m = re.search(r'value="(http[^"]*?/shared/[^"]*)"', page)
    return str(Markup(m.group(1)).unescape()) if m else ""


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
@pytest.mark.parametrize("mode", ["review", "generate"])
def test_an_uploaded_document_can_be_shared_as_a_read_only_result(authed, client, mode):
    """An upload has no URL to re-fetch, so sharing means keeping the rendered
    findings. A stranger with the link sees them without a password."""
    page = _upload_mode(authed, BRIEF, "brief.docx", mode).get_data(as_text=True)
    link = _snapshot_link(page)
    assert link, "no share link offered for an uploaded document"

    shared = client.get(link[link.index("/shared/"):])   # fresh client, no session
    assert shared.status_code == 200
    body = shared.get_data(as_text=True)
    assert "Petitioner" in body or "authorities" in body
    assert 'class="beta"' in body                        # still says what it is
    assert "computer generated" in body


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_a_shared_result_cannot_reach_the_document_or_run_anything(authed, client):
    """Read-only means read-only: no download of the marked file, no way to
    start another check, and no share box of its own to re-share from."""
    import re
    page = _upload_mode(authed, BRIEF, "brief.docx", "generate").get_data(as_text=True)
    assert "/download/" in page                          # the owner keeps it
    link = _snapshot_link(page)
    body = client.get(link[link.index("/shared/"):]).get_data(as_text=True)

    # every place the page can send you, and every form it can submit
    targets = set(re.findall(r'(?:href|action)="([^"]*)"', body))
    for t in targets:
        assert "/download/" not in t, f"shared copy links to a download: {t}"
        assert "/discard/" not in t, f"shared copy links to discard: {t}"
        assert not t.rstrip("/").endswith("/mark"), f"shared copy can run a check: {t}"
    assert not re.search(r"<form\b", body), "shared copy carries a form"
    assert "Share these results" not in body             # nothing to re-share from


def test_an_expired_or_unknown_share_link_says_so(client):
    r = client.get("/shared/does-not-exist")
    assert r.status_code == 404
    assert "expired" in r.get_data(as_text=True)


def test_a_download_token_is_not_a_share_link(authed, client):
    """The two stores are separate on purpose, so one kind of token can never
    be redeemed as the other."""
    import re
    page = _upload_mode(authed, BRIEF, "brief.docx", "generate").get_data(as_text=True)
    dl = re.search(r"/download/([\w-]+)", page).group(1)
    assert client.get(f"/shared/{dl}").status_code == 404
    snap = _snapshot_link(page).rsplit("/", 1)[-1]
    assert authed.get(f"/download/{snap}").status_code == 404


# ---------------------------------------------------------------------------
# The beta plumbing: who ran it, what happened, and what they thought of it.
# None of it may carry the document.

import json
import logging


def _events(caplog, kind=None):
    out = []
    for rec in caplog.records:
        if rec.name != "toa.events":
            continue
        ev = json.loads(rec.getMessage())
        if kind is None or ev["event"] == kind:
            out.append(ev)
    return out


@pytest.fixture
def testers(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", PASSWORD)
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setenv("TESTER_CODES", "alice-code-1=Alice, bob-code-2=Bob")
    for mod in [m for m in list(sys.modules) if m in ("app", "events")]:
        del sys.modules[mod]
    import app as webapp
    webapp.app.config["TESTING"] = True
    return webapp


@pytest.fixture
def alerts(monkeypatch):
    """Capture what would have gone to the webhook, synchronously."""
    import events
    sent = []
    monkeypatch.setattr(events, "WEBHOOK", "https://hooks.example.invalid/x")
    monkeypatch.setattr(events, "dispatch", lambda url, ev: sent.append(ev))
    return sent


def test_each_tester_has_a_code_and_the_run_says_who(testers, caplog):
    caplog.set_level(logging.INFO, logger="toa.events")
    c = testers.app.test_client()
    assert c.post("/login", data={"password": "nope"}).status_code == 401
    assert b"not recognised" in c.post("/login", data={"password": "nope"}).data
    c.post("/login", data={"password": "alice-code-1"})
    c.post("/mark", content_type="multipart/form-data",
           data={"docx": (io.BytesIO(BRIEF.read_bytes()), "b.docx"), "mode": "review"})
    (ev,) = _events(caplog, "run")
    assert ev["who"] == "Alice"

    # the plain APP_PASSWORD still works, and is labelled as the shared code
    c2 = testers.app.test_client()
    c2.post("/login", data={"password": PASSWORD})
    caplog.clear()
    c2.get("/sample?mode=review")
    assert _events(caplog, "run")[0]["who"] == "shared"


def test_withdrawing_a_code_signs_its_holder_out(testers):
    c = testers.app.test_client()
    c.post("/login", data={"password": "bob-code-2"})
    assert c.get("/").status_code == 200
    testers.ROSTER.pop("bob-code-2")           # what redeploying without it does
    r = c.get("/")
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_every_run_is_recorded_by_shape_and_never_by_text(authed, caplog):
    caplog.set_level(logging.INFO, logger="toa.events")
    _upload(authed, BRIEF, "b.docx")           # build
    authed.post("/mark", content_type="multipart/form-data",
                data={"docx": (io.BytesIO(BRIEF.read_bytes()), "b.docx"),
                      "mode": "review"})
    build, review = _events(caplog, "run")
    assert build["mode"] == "generate" and build["outcome"] == "ok"
    assert build["format"] == "docx" and build["input"] == "upload"
    assert build["authorities"] > 50 and build["marks"] > 100
    assert build["ms"] >= 0 and build["status"] == 200 and build["run"]
    assert review["mode"] == "review" and review["missing"] >= 1
    assert review["entries"] > 50 and "matched" in review
    # a brief this heavily cited would leak at once if anything quoted it
    everything = "\n".join(r.getMessage() for r in caplog.records)
    for name in ("Gerstein", "Riverside", "Cheng Fan Kwok", "Wamsley"):
        assert name not in everything


def test_a_failure_is_logged_by_type_and_path_under_a_reference_the_user_sees(
        authed, caplog, monkeypatch, alerts):
    caplog.set_level(logging.INFO, logger="toa.events")
    import app as webapp

    def boom(*a, **k):
        raise ValueError("SECRET LINE QUOTED FROM THE BRIEF")
    monkeypatch.setattr(webapp, "run_pipeline", boom)
    r = _upload(authed, BRIEF, "b.docx")
    page = r.get_data(as_text=True)
    assert r.status_code == 500
    assert "SECRET LINE" not in page and "Traceback" not in page
    (ev,) = _events(caplog, "failure")
    assert ev["error"] == "ValueError" and ev["outcome"] == "failure"
    assert any("app.py" in f for f in ev["frames"])
    # the reference on the page is the run id in the log
    m = re.search(r"Reference <code>([0-9a-f]{6})</code>", page)
    assert m and m.group(1) == ev["run"]
    # the message is the one part of an exception that can quote the document
    assert "SECRET LINE" not in "\n".join(r.getMessage() for r in caplog.records)
    # and it is worth a person's attention
    assert alerts and alerts[0]["event"] == "failure"
    import events
    text = events.summarise(alerts[0])
    assert "ValueError" in text and ev["run"] in text and "SECRET" not in text


def test_a_plain_run_does_not_page_anyone(authed, alerts):
    _upload(authed, BRIEF, "b.docx")
    assert alerts == []


def test_a_verdict_on_a_finding_names_the_citation_and_the_tester(authed, caplog, alerts):
    caplog.set_level(logging.INFO, logger="toa.events")
    r = authed.post("/feedback", data={"kind": "finding", "run": "abc123",
                                       "cite": "Gerstein v. Pugh, 420 U.S. 103",
                                       "section": "missing", "verdict": "wrong",
                                       "note": "It is in the table under G."},
                    headers={"X-Requested-With": "fetch"})
    assert r.status_code == 200 and r.get_json() == {"ok": True}
    (ev,) = _events(caplog, "feedback")
    assert ev["who"] == "shared" and ev["verdict"] == "wrong"
    assert ev["cite"].startswith("Gerstein") and ev["run"] == "abc123"
    assert ev["note"] == "It is in the table under G."
    import events
    text = events.summarise(alerts[0])
    assert "WRONG" in text and "Gerstein" in text and "under G." in text

    # without JavaScript the same post lands on a plain page
    r = authed.post("/feedback", data={"kind": "page", "note": "slow"})
    assert r.status_code == 200 and b"Thanks" in r.data


def test_feedback_needs_a_code_and_a_known_kind(authed):
    import app as webapp
    stranger = webapp.app.test_client()
    assert stranger.post("/feedback", data={"kind": "page", "note": "x"}).status_code == 401
    assert authed.post("/feedback", data={"kind": "other"}).status_code == 400
    assert authed.post("/feedback", data={"kind": "finding", "verdict": "maybe"}).status_code == 400
    assert authed.post("/feedback", data={"kind": "state", "state": "  "}).status_code == 400


def test_a_state_request_says_which_state(authed, caplog, alerts):
    caplog.set_level(logging.INFO, logger="toa.events")
    r = authed.post("/feedback", data={"kind": "state", "state": "Washington",
                                       "note": "RCW 9A.36.021"})
    assert r.status_code == 200 and b"Kevin has your request" in r.data
    (ev,) = _events(caplog, "state_request")
    assert ev["state"] == "Washington" and ev["note"] == "RCW 9A.36.021"
    import events
    assert "Washington" in events.summarise(alerts[0])
    # the ask lives on the upload page, and nowhere a stranger can reach
    assert b'name="kind" value="state"' in authed.get("/").data


@pytest.mark.parametrize("mode", ["review", "generate"])
def test_every_finding_asks_whether_it_is_right_and_every_page_takes_a_note(authed, mode):
    r = authed.post("/mark", content_type="multipart/form-data",
                    data={"docx": (io.BytesIO(BRIEF.read_bytes()), "b.docx"),
                          "mode": mode})
    page = r.get_data(as_text=True)
    forms = re.findall(r'<form class="fb"', page)
    assert len(forms) >= 5
    assert 'name="cite" value="Gerstein v. Pugh' in page
    assert 'class="fbpage"' in page and 'name="kind" value="page"' in page
    # and the run id on the page is a real one
    m = re.search(r'name="run" value="([0-9a-f]{6})"', page)
    assert m


def test_both_keyboards_are_given_for_the_word_step(authed, tmp_path):
    page = _upload(authed, BRIEF, "b.docx").get_data(as_text=True)
    assert "Ctrl" in page and "F9" in page and "Cmd" in page
    from docx import Document
    d = Document()
    d.add_paragraph("TABLE OF AUTHORITIES")
    d.add_paragraph("ARGUMENT")
    d.add_paragraph("See Gerstein v. Pugh, 420 U.S. 103 (1975).")
    d.save(tmp_path / "t.docx")
    r = authed.post("/mark", content_type="multipart/form-data",
                    data={"docx": (io.BytesIO((tmp_path / "t.docx").read_bytes()), "t.docx"),
                          "mode": "review"})
    page = r.get_data(as_text=True)
    assert "no Table of Authorities" in page or "There is no Table" in page
    assert "Ctrl" in page and "Cmd" in page


def test_the_about_page_is_open_and_says_what_happens_to_a_document(client):
    r = client.get("/about")
    assert r.status_code == 200
    page = r.get_data(as_text=True)
    assert "There is no database" in page
    assert "How to test" in page and "Windows" in page
    assert "Oregon Style" in page and "California codes" in page
    # reachable from the front door and from the banner on every page
    assert "/about" in client.get("/login").get_data(as_text=True)


def test_the_sample_brief_runs_in_both_modes_without_an_upload(authed, caplog):
    caplog.set_level(logging.INFO, logger="toa.events")
    import app as webapp
    r = webapp.app.test_client().get("/sample?mode=review")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    r = authed.get("/sample?mode=review")
    page = r.get_data(as_text=True)
    assert r.status_code == 200 and "Perrodin" in page
    assert "missing from the table" in page
    assert "State v. Webber" not in page, "the page-break artifact is back"
    r = authed.get("/sample?mode=generate")
    page = r.get_data(as_text=True)
    assert r.status_code == 200 and "Download" in page and "Perrodin" in page
    kinds = [e["input"] for e in _events(caplog, "run")]
    assert kinds == ["sample", "sample"]
    # offered on the upload page
    assert "/sample?mode=review" in authed.get("/").get_data(as_text=True)


def test_the_webhook_speaks_both_slack_and_discord(monkeypatch):
    import events
    seen = {}

    class _Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b""

    def fake_open(req, timeout):
        seen["body"] = json.loads(req.data)
        seen["ct"] = req.get_header("Content-type")
        return _Resp()
    monkeypatch.setattr(events.urllib.request, "urlopen", fake_open)
    ok = events.post("https://hooks.example.invalid/x",
                     {"event": "state_request", "who": "Alice", "state": "Texas"})
    assert ok and seen["ct"] == "application/json"
    assert seen["body"]["text"] == seen["body"]["content"]
    assert "Texas" in seen["body"]["text"]
