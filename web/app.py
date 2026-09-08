"""Web front end for the TOA marker: upload a brief, get it back marked.

Deliberately small. One process, no database, no object store. An upload lives
in a temp directory for the length of one request and the marked result lives
in memory for RESULT_TTL, so a brief is never written anywhere durable -- see
`_Results` and `mark()` below. That is the whole privacy design: this handles
privileged client documents, and the safest store is no store.

Env:
    APP_PASSWORD  required. Single shared password; there are no user accounts.
    SECRET_KEY    required in production; signs the session cookie.
    RESULT_TTL    seconds a finished result stays downloadable (default 1800).
    MAX_UPLOAD_MB default 25.
"""
from __future__ import annotations

import io
import os
import secrets
import tempfile
import threading
import time
from pathlib import Path

from flask import (Flask, abort, flash, redirect, render_template, request,
                   send_file, session, url_for)

from mark_toa import run_pipeline
from toa.preflight import inspect

MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "25"))
RESULT_TTL = int(os.environ.get("RESULT_TTL", "1800"))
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
_LOGIN_HITS: list = []


def _rate_limited() -> bool:
    now = time.time()
    _LOGIN_HITS[:] = [t for t in _LOGIN_HITS if now - t < LOGIN_WINDOW]
    return len(_LOGIN_HITS) >= LOGIN_MAX_TRIES


@app.after_request
def _headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("Cache-Control", "no-store")
    return resp


def _authed() -> bool:
    return session.get("ok") is True


@app.get("/health")
def health():
    return {"ok": True}, 200


@app.route("/login", methods=["GET", "POST"])
def login():
    if not PASSWORD:
        return render_template("error.html",
                               msg="This server has no APP_PASSWORD set, so it "
                                   "refuses to accept documents. Set it in the "
                                   "Railway variables and redeploy."), 503
    if request.method == "POST":
        if _rate_limited():
            return render_template("login.html",
                                   error="Too many attempts. Wait five minutes."), 429
        _LOGIN_HITS.append(time.time())
        if secrets.compare_digest(request.form.get("password", ""), PASSWORD):
            session.clear()
            session["ok"] = True
            session.permanent = True
            _LOGIN_HITS.clear()
            return redirect(url_for("index"))
        return render_template("login.html", error="Incorrect password."), 401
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


@app.post("/mark")
def mark():
    if not _authed():
        return redirect(url_for("login"))
    up = request.files.get("docx")
    if not up or not up.filename:
        return render_template("error.html", msg="No file was chosen."), 400
    name = Path(up.filename).name
    if not name.lower().endswith(".docx"):
        return render_template(
            "error.html",
            msg=f"{name} is not a .docx file. Word's older .doc format and PDFs "
                f"cannot be marked. Open it in Word and Save As .docx first."), 400

    # One temp directory, deleted on the way out of this block. The marked
    # document is read back into memory before that happens.
    with tempfile.TemporaryDirectory(prefix="toa-") as tmp:
        tmp = Path(tmp)
        src, out_docx, out_audit = tmp / name, tmp / "marked.docx", tmp / "audit.md"
        up.save(src)

        pf = inspect(src, check_lock=False)
        if not pf.ok:
            return render_template("error.html",
                                   msg=f"{name} is {pf.error}"), 400
        try:
            summary = run_pipeline(src, out_docx, out_audit,
                                   strip_existing=pf.strip_existing)
        except Exception as exc:                    # noqa: BLE001
            # never surface a traceback: it can quote the document's text
            return render_template(
                "error.html",
                msg=f"{name} could not be marked ({type(exc).__name__}). If it "
                    f"opens normally in Word, send it to Kevin to look at."), 500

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
    token = RESULTS.put(payload)
    return render_template(
        "result.html",
        token=token,
        name=name,
        out_name=payload["name"],
        counts=counts,
        total=len(result.authorities),
        marks=ma["marked"] + ma.get("marked_crossrun", 0),
        skipped=ma.get("skipped_unmappable", 0),
        heading_found=ma.get("toa_heading_found", summary.toa_region is not None),
        warnings=pf.warnings,
        audit=payload["audit"],
        ttl_min=RESULT_TTL // 60,
    )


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


@app.errorhandler(413)
def _too_big(_):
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
