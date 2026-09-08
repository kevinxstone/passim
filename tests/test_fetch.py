"""Fetching a document from a URL.

A server that fetches any URL it is handed is a route into the network it runs
on. Most of these tests are about what must NOT be reachable.
"""
import http.server
import socket
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from toa.fetch import FetchError, _check, fetch    # noqa: E402


@pytest.mark.parametrize("url, why", [
    # cloud metadata: the reason this matters on a hosted service
    ("http://169.254.169.254/latest/meta-data/iam/", "private network"),
    ("http://[fd00::1]/", "private network"),
    ("http://127.0.0.1:8080/admin", "private network"),
    ("http://localhost/", "private network"),
    ("http://10.0.0.5/internal", "private network"),
    ("http://192.168.1.1/", "private network"),
    ("http://172.16.0.1/", "private network"),
    # other schemes are not fetches at all
    ("file:///etc/passwd", "http and https"),
    ("ftp://example.com/x", "http and https"),
    ("gopher://example.com/", "http and https"),
    # credentials in a URL are a smell and are refused outright
    ("http://user:secret@example.com/", "username or password"),
])
def test_the_places_a_server_must_never_be_made_to_fetch(url, why):
    with pytest.raises(FetchError) as e:
        _check(url)
    assert why in str(e.value)


def test_a_hostname_that_does_not_resolve_is_reported_plainly():
    with pytest.raises(FetchError) as e:
        _check("https://this-host-does-not-exist.invalid/brief.pdf")
    assert "could not be found" in str(e.value)


# ---- against a real local server -------------------------------------------
# Bound to loopback, so these also prove the guard is enforced on the request
# path and not only in _check: every one of them must be refused.

class _Handler(http.server.BaseHTTPRequestHandler):
    payload = b"%PDF-1.4 hello"
    status = 200
    location = None

    def do_GET(self):                                    # noqa: N802
        if self.status in (301, 302, 307):
            self.send_response(self.status)
            self.send_header("Location", self.location)
            self.end_headers()
            return
        self.send_response(self.status)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Length", str(len(self.payload)))
        self.end_headers()
        self.wfile.write(self.payload)

    def log_message(self, *a):                           # silence
        pass


@pytest.fixture
def server():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv = http.server.HTTPServer(("127.0.0.1", port), _Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{port}"
    srv.shutdown()


def test_a_loopback_server_is_refused_even_though_it_answers(server):
    """The guard is on the request path, not merely advisory."""
    with pytest.raises(FetchError) as e:
        fetch(f"{server}/brief.pdf")
    assert "private network" in str(e.value)


def test_a_redirect_into_a_private_address_is_refused(monkeypatch, server):
    """The first hop can be public and the second internal. Every hop is
    re-checked, not just the one the user typed.

    The local server stands in for the public first hop -- loopback is allowed
    through the guard for it alone -- and redirects to the cloud metadata
    address, which the real check must still refuse.
    """
    import toa.fetch as F
    real = F._public_address
    monkeypatch.setattr(F, "_public_address",
                        lambda host: None if host == "127.0.0.1" else real(host))
    _Handler.status, _Handler.location = 302, "http://169.254.169.254/latest/meta-data/"
    try:
        with pytest.raises(FetchError) as e:
            fetch(f"{server}/looks-fine.pdf")
    finally:
        _Handler.status, _Handler.location = 200, None
    assert "private network" in str(e.value)


def test_a_redirect_chain_is_not_followed_for_ever(monkeypatch, server):
    import toa.fetch as F
    monkeypatch.setattr(F, "_public_address", lambda host: None)
    _Handler.status, _Handler.location = 302, f"{server}/round-and-round.pdf"
    try:
        with pytest.raises(FetchError) as e:
            fetch(f"{server}/start.pdf")
    finally:
        _Handler.status, _Handler.location = 200, None
    assert "redirected too many times" in str(e.value)


def test_a_document_larger_than_the_cap_is_refused(monkeypatch, server):
    import toa.fetch as F
    monkeypatch.setattr(F, "_public_address", lambda host: None)
    _Handler.payload = b"%PDF-1.4" + b"x" * 5000
    try:
        with pytest.raises(FetchError) as e:
            fetch(f"{server}/big.pdf", max_bytes=1024)
        assert "larger than" in str(e.value)
    finally:
        _Handler.payload = b"%PDF-1.4 hello"


def test_a_fetch_returns_the_bytes_and_a_filename(monkeypatch, server):
    import toa.fetch as F
    monkeypatch.setattr(F, "_public_address", lambda host: None)
    data, name = fetch(f"{server}/briefs/Smith%20Reply.pdf")
    assert data.startswith(b"%PDF-")
    assert name == "Smith Reply.pdf"


def test_a_document_behind_a_login_says_so(monkeypatch, server):
    import toa.fetch as F
    monkeypatch.setattr(F, "_public_address", lambda host: None)
    _Handler.status = 403
    try:
        with pytest.raises(FetchError) as e:
            fetch(f"{server}/private.pdf")
        assert "not publicly readable" in str(e.value)
        assert "Google Docs" in str(e.value)      # the likeliest real case
    finally:
        _Handler.status = 200
