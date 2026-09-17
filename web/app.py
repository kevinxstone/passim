"""Web front end for the TOA marker: upload a brief, get it back marked.

Deliberately small. One process, no database, no object store. Nothing reaches
disk: an upload lives in a temp directory for the length of one request, and
everything kept afterwards is kept in memory, capped, expiring, and gone when
the process restarts.

Two things outlive a request, both on purpose:

  RESULTS  the marked .docx, so the person who uploaded it can download it.
  SHARED   the RENDERED result page, so a colleague can be sent a read-only
           link. This is the one place the findings -- including the passages
           they quote -- are held for someone other than the uploader, so the
           share box says exactly that before anyone clicks it, and the shared
           copy carries no download, no form, and no link back into the app.

The document itself is never in either store.

Env:
    APP_PASSWORD       required. The shared access code; there are no accounts.
    TESTER_CODES       optional. "code=Name,code=Name": one code per tester,
                       so a run or a piece of feedback says who it came from
                       and one person's code can be withdrawn on its own.
    ALERT_WEBHOOK_URL  optional. Failures, feedback and state requests are
                       POSTed here (Slack or Discord incoming-webhook shape).
    SECRET_KEY         required in production; signs the session cookie.
    RESULT_TTL         seconds a finished document stays downloadable (1800).
    SHARED_RESULT_TTL  seconds a shared read-only result lives (86400).
    SHARE_TTL          seconds a signed URL share link lives (14 days).
    MAX_UPLOAD_MB      default 25.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import os
import secrets
import tempfile
import threading
import time
from pathlib import Path

from flask import (Flask, abort, g, redirect, render_template, request,
                   send_file, session, url_for)
from markupsafe import Markup, escape
from werkzeug.middleware.proxy_fix import ProxyFix

from docx import Document

import events
from mark_toa import run_pipeline
from toa.build_demo_docx import build_docx_from_text
from toa.extract import extract_runs, find_toa_region
from toa.model import build_authorities
from toa.fetch import FetchError, fetch as fetch_url
from toa.pdf import PdfError, extract_text as pdf_text, is_pdf
from toa.preflight import inspect
from toa.review import describe_authorities, document_title
from toa.review import review as review_document

MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "25"))
RESULT_TTL = int(os.environ.get("RESULT_TTL", "1800"))
# A shared result outlives the upload that made it, because the point is for
# someone else to open it later. It is the ONE thing here that is kept beyond
# a request, so it is kept deliberately: the rendered page only, never the
# document, in memory only, capped, expiring, and gone on restart.
SHARED_RESULT_TTL = int(os.environ.get("SHARED_RESULT_TTL", str(24 * 3600)))
LOGIN_WINDOW, LOGIN_MAX_TRIES = 300, 8

app = Flask(__name__)
app.config.update(
    MAX_CONTENT_LENGTH=MAX_UPLOAD_MB * 1024 * 1024,
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("RAILWAY_ENVIRONMENT") is not None,
    PERMANENT_SESSION_LIFETIME=60 * 60 * 8,
)
PASSWORD = os.environ.get("APP_PASSWORD", "")


def _roster() -> dict:
    """Access code -> tester name. The shared password is the code named
    "shared", so nothing changes for a deployment that has only that."""
    r = {}
    for item in os.environ.get("TESTER_CODES", "").split(","):
        code, _, name = item.partition("=")
        if code.strip() and name.strip():
            r[code.strip()] = name.strip()
    if PASSWORD:
        r[PASSWORD] = "shared"
    return r


ROSTER = _roster()


def _who_for(code: str):
    """The tester a code belongs to, or None. Every code is compared so the
    time taken does not say which one matched."""
    found = None
    for c, name in ROSTER.items():
        if secrets.compare_digest(code, c):
            found = name
    return found


def _who() -> str:
    return g.get("who") or session.get("who") or "?"

# Railway terminates TLS at its edge and forwards plain HTTP, so without this
# the app believes it is serving over http:// and every absolute URL it builds
# -- share links above all -- comes out with the wrong scheme. Trust exactly
# one hop, and only when actually deployed: trusting the header locally would
# let anything set its own scheme and host.
if os.environ.get("RAILWAY_ENVIRONMENT"):
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)


class _Results:
    """Finished documents, in memory, keyed by an unguessable token.

    Capped and time-limited so a long-running process cannot accumulate client
    briefs in RAM. Every read and write prunes; there is no background thread.
    """

    def __init__(self, ttl=RESULT_TTL, cap=40):
        self._d, self._lock, self._ttl, self._cap = {}, threading.Lock(), ttl, cap

    def _prune(self, now):
        for k in [k for k, v in self._d.items() if now - v["at"] > self._ttl]:
            del self._d[k]
        while len(self._d) > self._cap:
            del self._d[min(self._d, key=lambda k: self._d[k]["at"])]

    def put(self, payload):
        token, now = secrets.token_urlsafe(24), time.time()
        with self._lock:
            self._prune(now)
            self._d[token] = {"at": now, **payload}
        return token

    def get(self, token):
        with self._lock:
            self._prune(time.time())
            return self._d.get(token)

    def drop(self, token):
        with self._lock:
            self._d.pop(token, None)


RESULTS = _Results()
# Shared read-only snapshots. Separate store so the two lifetimes and caps do
# not have to agree, and so a download token can never be used as a share link
# or the reverse.
SHARED = _Results(ttl=SHARED_RESULT_TTL, cap=60)
_LOGIN_HITS: list = []


def _rate_limited() -> bool:
    now = time.time()
    _LOGIN_HITS[:] = [t for t in _LOGIN_HITS if now - t < LOGIN_WINDOW]
    return len(_LOGIN_HITS) >= LOGIN_MAX_TRIES


SHARE_TTL = int(os.environ.get("SHARE_TTL", str(14 * 24 * 3600)))


def _share_sig(doc_url: str, mode: str, expires: int) -> str:
    """HMAC over exactly the three things the link authorises."""
    msg = f"{doc_url}\n{mode}\n{expires}".encode()
    return hmac.new(app.config["SECRET_KEY"].encode() if isinstance(
        app.config["SECRET_KEY"], str) else app.config["SECRET_KEY"],
        msg, hashlib.sha256).hexdigest()[:32]


def share_link(doc_url: str, mode: str, ttl: int = SHARE_TTL) -> str:
    """A link that opens one document in one mode, and expires.

    Preferred over putting the password in the query string: it grants exactly
    this one result rather than the whole service, it cannot be replayed
    against a different document, and it stops working on its own.
    """
    expires = int(time.time()) + ttl
    return url_for("check", url=doc_url, mode=mode, exp=expires,
                   sig=_share_sig(doc_url, mode, expires), _external=True)


def _share_ok(doc_url: str, mode: str, exp: str, sig: str) -> bool:
    if not (exp and sig and exp.isdigit()):
        return False
    if int(exp) < time.time():
        return False
    return hmac.compare_digest(_share_sig(doc_url, mode, int(exp)), sig)


@app.template_filter("highlight")
def _highlight(location):
    """The snippet with the citation marked. Escapes first, then inserts the
    one tag, so document text can never inject markup."""
    snippet = escape(location.snippet or "")
    needle = escape(location.highlight or "")
    if needle and needle in snippet:
        snippet = snippet.replace(needle, Markup("<mark>") + needle
                                  + Markup("</mark>"), 1)
    return Markup(snippet)


@app.after_request
def _headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("Cache-Control", "no-store")
    return resp


def _authed() -> bool:
    # a code withdrawn from the roster signs its holder out on the next request
    return session.get("ok") is True and session.get("who") in ROSTER.values()


@app.context_processor
def _run_context():
    ev = g.get("ev") or {}
    return {"run_id": ev.get("run")}


@app.get("/health")
def health():
    return {"ok": True}, 200


@app.route("/login", methods=["GET", "POST"])
def login():
    if not ROSTER:
        return render_template("error.html",
                               msg="This server has no APP_PASSWORD set, so it "
                                   "refuses to accept documents. Set it in the "
                                   "Railway variables and redeploy."), 503
    if request.method == "POST":
        if _rate_limited():
            return render_template("login.html",
                                   error="Too many attempts. Wait five minutes."), 429
        _LOGIN_HITS.append(time.time())
        who = _who_for(request.form.get("password", ""))
        if who:
            nxt = session.get("next")
            session.clear()
            session["ok"] = True
            session["who"] = who
            session.permanent = True
            _LOGIN_HITS.clear()
            # a share link that needed a password lands where it was going
            if nxt and nxt.startswith("/") and not nxt.startswith("//"):
                return redirect(nxt)
            return redirect(url_for("index"))
        return render_template("login.html", error="That code is not recognised."), 401
    return render_template("login.html")


@app.get("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.get("/")
def index():
    if not _authed():
        return redirect(url_for("login"))
    return render_template("upload.html", max_mb=MAX_UPLOAD_MB)


def _normalise_mode(value, default="generate"):
    return value if value in ("generate", "review") else default


def _process(data: bytes, name: str, mode: str):
    """Run one document through one mode, and record that it ran.

    The event is the operator's only view of the beta: who, which mode, what
    shape of input, what came out, how long it took, and -- when it failed --
    the exception's type and path under a run id the error page shows. No
    document text, and no exception message, because a message can quote the
    document (see events.py).
    """
    g.ev = {"run": events.new_id(), "who": _who(), "mode": mode,
            "input": g.get("input_kind") or ("url" if g.get("source_url") else "upload"),
            "format": ("pdf" if data[:5] == b"%PDF-" else
                       "docx" if data[:2] == b"PK" else "other"),
            "bytes": len(data)}
    started = time.monotonic()
    resp = _process_inner(data, name, mode)
    status = resp[1] if isinstance(resp, tuple) else 200
    if status == 200:
        g.ev.setdefault("outcome", "ok")
    elif "outcome" not in g.ev:
        g.ev["outcome"] = "rejected"
    events.record("failure" if g.ev["outcome"] == "failure" else "run",
                  status=status, ms=int((time.monotonic() - started) * 1000),
                  **g.ev)
    return resp


def _process_inner(data: bytes, name: str, mode: str):
    """The single path for an uploaded file, one fetched from a URL, and the
    sample, so they cannot drift apart."""
    name = Path(name).name or "document"
    if not name.lower().endswith((".docx", ".pdf")):
        # a URL often ends in something else entirely; trust the bytes
        if data[:5] == b"%PDF-":
            name += ".pdf"
        elif data[:2] == b"PK":
            name += ".docx"
        else:
            return render_template(
                "error.html",
                msg=f"{name} is neither a Word document nor a PDF. Word's older "
                    f".doc format is a different format again; open it in Word "
                    f"and Save As .docx first."), 400

    # One temp directory, deleted on the way out of this block. The marked
    # document is read back into memory before that happens.
    with tempfile.TemporaryDirectory(prefix="toa-") as tmp:
        tmp = Path(tmp)
        src, out_docx, out_audit = tmp / name, tmp / "marked.docx", tmp / "audit.md"
        src.write_bytes(data)

        pf = inspect(src, check_lock=False)
        if not pf.ok:
            g.ev["outcome"] = "unreadable"
            # PDF errors are already whole sentences aimed at a reader
            msg = pf.error if pf.is_pdf else f"{name} is {pf.error}"
            return render_template("error.html", msg=msg), 400
        if mode == "generate" and not pf.can_mark:
            g.ev["outcome"] = "cannot_build"
            return render_template("cannot_build.html", name=name), 200
        verb = "reviewed" if mode == "review" else "marked"
        try:
            if mode == "review":
                return _review(src, name, pf)
            pre_text, _ = extract_runs(Document(str(src)))
            pre_region = find_toa_region(pre_text)
            summary = run_pipeline(src, out_docx, out_audit,
                                   strip_existing=pf.strip_existing)
        except Exception as exc:                    # noqa: BLE001
            # never surface a traceback: it can quote the document's text
            g.ev.update(outcome="failure", **events.describe_failure(exc))
            return render_template(
                "error.html",
                msg=f"{name} could not be {verb} ({type(exc).__name__}). If it "
                    f"opens normally in Word, tell Kevin and quote the "
                    f"reference below.",
                ref=g.ev["run"]), 500

        payload = {
            "data": out_docx.read_bytes(),
            "audit": out_audit.read_text(),
            "name": f"{Path(name).stem}-marked.docx",
        }

    result = summary.result
    counts: dict = {}
    for a in result.authorities:
        counts[a.category_label] = counts.get(a.category_label, 0) + 1
    ma = summary.mark_audit
    # located entries, so "check the table before filing" has somewhere to look.
    # Read from the ORIGINAL upload: the marked copy's printed table is gone.
    by_category = describe_authorities(pre_text, result.authorities, pre_region)
    token = RESULTS.put(payload)
    g.ev.update(authorities=len(result.authorities),
                marks=ma["marked"] + ma.get("marked_crossrun", 0),
                skipped=ma.get("skipped_unmappable", 0),
                heading_found=ma.get("toa_heading_found",
                                     summary.toa_region is not None))
    ctx = dict(
        name=document_title(pre_text, name),
        filename=name,
        source=g.get("source_url"),
        out_name=payload["name"],
        counts=counts,
        by_category=by_category,
        has_pages=any(e.first and e.first.page
                      for items in by_category.values() for e in items),
        total=len(result.authorities),
        marks=ma["marked"] + ma.get("marked_crossrun", 0),
        skipped=ma.get("skipped_unmappable", 0),
        heading_found=ma.get("toa_heading_found", summary.toa_region is not None),
        warnings=pf.warnings,
        audit=payload["audit"],
        ttl_min=RESULT_TTL // 60,
    )
    snapshot = url_for("shared",
                       token=_publish_snapshot("result.html", token=None, **ctx),
                       _external=True)
    return render_template("result.html", token=token,
                           share=g.get("share_url"),
                           share_snapshot=snapshot,
                           snapshot_hours=SHARED_RESULT_TTL // 3600, **ctx)


@app.post("/mark")
def mark():
    if not _authed():
        return redirect(url_for("login"))
    mode = _normalise_mode(request.form.get("mode"))
    doc_url = (request.form.get("url") or "").strip()
    up = request.files.get("docx")

    if doc_url:
        try:
            data, name = fetch_url(doc_url, max_bytes=app.config["MAX_CONTENT_LENGTH"])
        except FetchError as exc:
            return render_template("error.html", msg=str(exc)), 400
        g.share_url = share_link(doc_url, mode)
        g.source_url = doc_url
        return _process(data, name, mode)

    if not up or not up.filename:
        return render_template(
            "error.html", msg="Choose a file, or paste a link to one."), 400
    return _process(up.read(), up.filename, mode)


@app.get("/check")
def check():
    """Open one document straight from a link.

        /check?url=<document>&mode=review&key=<password>
        /check?url=<document>&mode=review&exp=...&sig=...   (signed, expiring)

    The signed form is what the Share button produces and what should be sent
    to anyone else. The `key` form exists because it is the obvious thing to
    reach for, but a password in a link travels into browser history, server
    logs and chat previews, and hands over the whole service rather than one
    result.
    """
    doc_url = (request.args.get("url") or "").strip()
    mode = _normalise_mode(request.args.get("mode"), "review")
    if not doc_url:
        return redirect(url_for("index"))

    key = request.args.get("key") or ""
    signed = _share_ok(doc_url, mode, request.args.get("exp", ""),
                       request.args.get("sig", ""))
    key_owner = _who_for(key) if key else None
    if key_owner:
        g.who = key_owner
    elif signed:
        g.who = "link"
    if not (_authed() or signed or key_owner):
        if request.args.get("exp") or request.args.get("sig"):
            return render_template(
                "error.html",
                msg="That share link has expired or is not valid. Ask whoever "
                    "sent it for a new one."), 403
        session["next"] = request.full_path
        return redirect(url_for("login"))

    try:
        data, name = fetch_url(doc_url, max_bytes=app.config["MAX_CONTENT_LENGTH"])
    except FetchError as exc:
        return render_template("error.html", msg=str(exc)), 400
    g.share_url = share_link(doc_url, mode)
    g.source_url = doc_url
    return _process(data, name, mode)


def _review(src, name, pf):
    """Compare a brief's printed table against what its body cites.

    Nothing is produced for filing -- the output is a list of places to look,
    which is why this mode is the safer one to hand to someone else.
    """
    full_text = (pdf_text(src) if is_pdf(src)
                 else extract_runs(Document(str(src)))[0])
    region = find_toa_region(full_text)
    authorities = build_authorities(full_text, toa_region=region).authorities
    rv = review_document(full_text, authorities, region)
    title = document_title(full_text, name)
    if not rv.has_table:
        g.ev.update(outcome="no_table", authorities=len(authorities),
                    heading_found=region is not None)
        return render_template(
            "no_table.html", name=title, filename=name,
            source=g.get("source_url"),
            heading_found=region is not None,
            cited=len(authorities), share=g.get("share_url")), 200

    # everything sorted by where it appears, so a reader can work top to bottom
    for bucket in (rv.missing, rv.page_diffs):
        bucket.sort(key=lambda f: (f.locations[0].page or 0,
                                   f.locations[0].offset) if f.locations else (0, 0))
    g.ev.update(authorities=len(authorities), entries=len(rv.entries),
                matched=rv.matched, missing=len(rv.missing),
                uncited=len(rv.uncited), page_diffs=len(rv.page_diffs),
                unchecked=len(rv.unmatched_entries))
    ctx = dict(name=title, filename=name, rv=rv, entries=len(rv.entries),
               warnings=pf.review_warnings, is_pdf=pf.is_pdf,
               source=g.get("source_url"))
    snapshot = url_for("shared", token=_publish_snapshot("review.html", **ctx),
                       _external=True)
    return render_template("review.html", share=g.get("share_url"),
                           share_snapshot=snapshot,
                           snapshot_hours=SHARED_RESULT_TTL // 3600, **ctx)


def _publish_snapshot(template: str, **ctx) -> str:
    """Render the read-only variant of a result page and keep it for sharing.

    The snapshot is HTML, not the document: whoever opens the link sees the
    findings and the passages they quote, and has no way to reach the file.
    """
    html = render_template(template, shared_view=True, share=None,
                           share_snapshot=None, **ctx)
    return SHARED.put({"html": html})


@app.get("/shared/<token>")
def shared(token):
    """A shared result. No password: the token is the credential, and it is
    24 unguessable bytes."""
    item = SHARED.get(token)
    if not item:
        return render_template(
            "error.html",
            msg="That shared link has expired. Results are kept for a short "
                "time and then deleted, and they do not survive a restart of "
                "the service. Ask whoever sent it to run the check again."), 404
    return item["html"]


@app.get("/download/<token>")
def download(token):
    if not _authed():
        return redirect(url_for("login"))
    item = RESULTS.get(token)
    if not item:
        abort(404)
    return send_file(io.BytesIO(item["data"]), as_attachment=True,
                     download_name=item["name"],
                     mimetype="application/vnd.openxmlformats-officedocument."
                              "wordprocessingml.document")


@app.get("/discard/<token>")
def discard(token):
    if not _authed():
        return redirect(url_for("login"))
    RESULTS.drop(token)
    return redirect(url_for("index"))


SAMPLE_TXT = Path(__file__).resolve().parent / "samples" / "perrodin.txt"
_SAMPLE: dict = {}


def _sample_docx() -> bytes:
    """The sample brief as a Word document, built once from its text."""
    if "docx" not in _SAMPLE:
        with tempfile.TemporaryDirectory(prefix="toa-sample-") as tmp:
            out = build_docx_from_text(SAMPLE_TXT, Path(tmp) / "sample.docx")
            _SAMPLE["docx"] = Path(out).read_bytes()
    return _SAMPLE["docx"]


@app.get("/sample")
def sample():
    """Try either mode on a public brief before uploading one of your own."""
    if not _authed():
        return redirect(url_for("login"))
    g.input_kind = "sample"
    return _process(_sample_docx(), "State-v-Perrodin-sample.docx",
                    _normalise_mode(request.args.get("mode"), "review"))


@app.get("/about")
def about():
    """What this is, what happens to a document, and how to test. Open
    without a code on purpose: it is what a lawyer reads before deciding
    whether to sign in."""
    return render_template("about.html", max_mb=MAX_UPLOAD_MB,
                           ttl_min=RESULT_TTL // 60,
                           snapshot_hours=SHARED_RESULT_TTL // 3600,
                           signed_in=_authed())


FEEDBACK_KINDS = ("finding", "page", "state")


@app.post("/feedback")
def feedback():
    """A tester's verdict on one finding, a note on a page, or a state they
    need covered. Kept as an event, never with the document."""
    if not _authed():
        abort(401)
    kind = request.form.get("kind", "")
    if kind not in FEEDBACK_KINDS:
        abort(400)
    ev = {"who": _who(), "form": kind,
          "run": (request.form.get("run") or "")[:16]}
    note = (request.form.get("note") or "").strip()[:2000]
    if note:
        ev["note"] = note
    if kind == "finding":
        ev["cite"] = (request.form.get("cite") or "").strip()[:300]
        ev["section"] = (request.form.get("section") or "")[:40]
        verdict = request.form.get("verdict", "")
        if verdict not in ("right", "wrong"):
            abort(400)
        ev["verdict"] = verdict
    elif kind == "state":
        ev["state"] = (request.form.get("state") or "").strip()[:80]
        if not ev["state"]:
            abort(400)
    events.record("state_request" if kind == "state" else "feedback", **ev)
    if request.headers.get("X-Requested-With") == "fetch":
        return {"ok": True}, 200
    return render_template("thanks.html", kind=kind), 200


@app.errorhandler(413)
def _too_big(_):
    events.record("run", who=_who(), outcome="too_big", status=413)
    return render_template(
        "error.html",
        msg=f"That file is larger than {MAX_UPLOAD_MB} MB. Briefs are normally "
            f"well under that; if this one is genuinely bigger, tell Kevin and "
            f"the limit can be raised."), 413


@app.errorhandler(404)
def _missing(_):
    return render_template(
        "error.html",
        msg="That link has expired. Finished documents are kept for a short "
            "time only, then deleted. Upload the brief again."), 404


if __name__ == "__main__":
    app.run(port=int(os.environ.get("PORT", 8000)), debug=False)
