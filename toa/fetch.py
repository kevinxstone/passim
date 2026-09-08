"""Fetch a document from a URL, safely enough to do it on a server.

A server that will fetch any URL it is handed is a way into the network it
runs on: cloud metadata endpoints hand out credentials, internal admin pages
answer without authentication, and Railway gives every service a private
`*.railway.internal` name. So the host is resolved and every address it maps
to must be public, the check is repeated on each redirect, and the response is
capped in both size and time.

Residual risk, named rather than hidden: the addresses are validated before the
request and the connection is made by name, so a hostname that resolves
differently a moment later (DNS rebinding) is not defeated by this. Closing
that means connecting to a pinned IP and carrying the Host header through TLS
verification. For a password-gated internal tool the trade is deliberate; for
anything public it would not be.
"""
from __future__ import annotations

import ipaddress
import socket
import urllib.error
import urllib.parse
import urllib.request
from email.message import Message

MAX_BYTES = 25 * 1024 * 1024
TIMEOUT = 30
MAX_REDIRECTS = 5
UA = "toa-checker/1.0 (+table-of-authorities review)"

_ALLOWED_SCHEMES = {"http", "https"}


class FetchError(Exception):
    """Something a reader can act on, not a stack trace."""


def _public_address(host: str) -> None:
    """Every address `host` resolves to must be routable on the open internet."""
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise FetchError(f"The address “{host}” could not be found.") from None
    if not infos:
        raise FetchError(f"The address “{host}” could not be found.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            raise FetchError(
                "That address is on a private network, so it cannot be fetched "
                "from here. Use a link that anyone on the internet can open.")


def _check(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme.lower() not in _ALLOWED_SCHEMES:
        raise FetchError("Only http and https links can be fetched.")
    if parts.username or parts.password:
        raise FetchError("Links with a username or password in them are not "
                         "accepted.")
    if not parts.hostname:
        raise FetchError("That does not look like a web address.")
    _public_address(parts.hostname)
    return url


def _filename(url: str, headers) -> str:
    """A name for the downloaded file, from the Content-Disposition if the
    server sent one, otherwise from the path."""
    cd = headers.get("Content-Disposition", "") if headers else ""
    if cd:
        m = Message()
        m["Content-Disposition"] = cd
        name = m.get_filename()
        if name:
            return name.strip().replace("/", "_")[:120]
    path = urllib.parse.unquote(urllib.parse.urlsplit(url).path)
    name = path.rsplit("/", 1)[-1].strip()
    return (name or "document")[:120]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Redirects are followed by hand so each hop can be re-validated."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(url: str, *, max_bytes: int = MAX_BYTES, timeout: int = TIMEOUT):
    """Return (content_bytes, filename) for `url`.

    Raises FetchError, always with a sentence meant for a reader.
    """
    url = _check(url.strip())
    opener = urllib.request.build_opener(_NoRedirect)

    for _ in range(MAX_REDIRECTS + 1):
        req = urllib.request.Request(url, headers={
            "User-Agent": UA,
            # Word and PDF, and a low-priority wildcard so servers that ignore
            # the header are not refused outright
            "Accept": ("application/vnd.openxmlformats-officedocument."
                       "wordprocessingml.document, application/pdf, */*;q=0.5"),
        })
        try:
            resp = opener.open(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308):
                nxt = e.headers.get("Location")
                if not nxt:
                    raise FetchError("That link redirected to nowhere.") from None
                url = _check(urllib.parse.urljoin(url, nxt))
                continue
            if e.code in (401, 403):
                raise FetchError(
                    "That document is not publicly readable. The link has to be "
                    "one that opens without signing in -- in Google Docs or "
                    "SharePoint, use the download or publish-to-web link."
                ) from None
            if e.code == 404:
                raise FetchError("That link returned “not found”.") from None
            raise FetchError(
                f"The server returned an error ({e.code}) for that link."
            ) from None
        except (urllib.error.URLError, socket.timeout, TimeoutError) as e:
            reason = getattr(e, "reason", e)
            raise FetchError(f"That link could not be reached ({reason}).") from None

        with resp:
            declared = resp.headers.get("Content-Length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise FetchError(
                    f"That document is larger than "
                    f"{max_bytes // (1024 * 1024)} MB.")
            data = resp.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise FetchError(
                    f"That document is larger than "
                    f"{max_bytes // (1024 * 1024)} MB.")
            if not data:
                raise FetchError("That link returned an empty file.")
            return data, _filename(resp.geturl() or url, resp.headers)

    raise FetchError("That link redirected too many times.")
