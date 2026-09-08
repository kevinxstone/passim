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
    ("brief.pdf", b"%PDF-1.4", "not a .docx"),
    ("brief.doc", b"\xd0\xcf\x11\xe0", "not a .docx"),
    ("brief.docx", b"this is not a zip", "not a readable"),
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
