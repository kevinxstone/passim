"""What the operator gets to see, and what they never do.

Every run, failure and piece of feedback is one JSON line on stderr, which is
where Railway keeps process logs. The events that need a person -- a failure,
feedback, a request for a state -- are also POSTed to ALERT_WEBHOOK_URL when
it is set. The payload carries both "text" and "content", so a Slack or a
Discord incoming webhook reads it as-is.

No document text reaches an event. A run is described by who ran it, the
mode, the input's shape and size, the counts it produced and how long it
took. A failure is described by the exception's TYPE and the frames it passed
through, never its message: a message can quote the brief (a KeyError names
the key, a ValueError often repeats its input). What ties a failure to the
person who saw it is the run id, which the error page shows and asks them to
quote.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import sys
import threading
import time
import traceback
import urllib.request
from pathlib import Path

log = logging.getLogger("toa.events")
if not log.handlers:
    _h = logging.StreamHandler(sys.stderr)
    _h.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(_h)
log.setLevel(logging.INFO)

ALERT_KINDS = frozenset({"failure", "feedback", "state_request"})
WEBHOOK = os.environ.get("ALERT_WEBHOOK_URL", "")


def new_id() -> str:
    """Short enough to read out over the phone, long enough not to collide."""
    return secrets.token_hex(3)


def record(kind: str, **fields) -> dict:
    ev = {"event": kind,
          "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **fields}
    log.info(json.dumps(ev, ensure_ascii=False, default=str))
    if kind in ALERT_KINDS and WEBHOOK:
        dispatch(WEBHOOK, ev)
    return ev


def dispatch(url: str, ev: dict) -> None:
    """Off the request thread: a slow webhook must not slow the page."""
    threading.Thread(target=post, args=(url, ev), daemon=True).start()


def describe_failure(exc: BaseException) -> dict:
    """Type and path, not message. See the module docstring for why."""
    frames = [f"{Path(f.filename).name}:{f.lineno} {f.name}"
              for f in traceback.extract_tb(exc.__traceback__)]
    return {"error": type(exc).__name__, "frames": frames[-8:]}


def summarise(ev: dict) -> str:
    """One readable line for a chat channel."""
    who = ev.get("who", "?")
    kind = ev["event"]
    if kind == "failure":
        return (f"FAILURE run {ev.get('run')} by {who}: {ev.get('error')} "
                f"({ev.get('mode')}, {ev.get('format')}, {ev.get('bytes')} bytes)\n"
                + "\n".join(ev.get("frames", [])))
    if kind == "state_request":
        note = f" -- {ev['note']}" if ev.get("note") else ""
        return f"STATE REQUEST from {who}: {ev.get('state')}{note}"
    if kind == "feedback":
        if ev.get("cite"):
            head = f"{ev.get('verdict', '').upper()} from {who} on {ev.get('cite')!r}"
            head += f" [{ev.get('section')}]" if ev.get("section") else ""
        else:
            head = f"NOTE from {who}"
        note = f"\n{ev['note']}" if ev.get("note") else ""
        return f"{head} (run {ev.get('run')}){note}"
    return json.dumps(ev)


def post(url: str, ev: dict) -> bool:
    text = summarise(ev)
    body = json.dumps({"text": text, "content": text}).encode()
    try:
        req = urllib.request.Request(
            url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5):
            return True
    except Exception as exc:                        # noqa: BLE001
        log.warning(json.dumps({"event": "alert_failed",
                                "error": type(exc).__name__}))
        return False
