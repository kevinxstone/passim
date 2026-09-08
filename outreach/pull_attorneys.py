#!/usr/bin/env python
"""Build a list of attorneys who file TOA briefs, from CourtListener's API.

    python outreach/pull_attorneys.py --court ca9 --since 2025-01-01 --out leads.csv

CourtListener is run by Free Law Project, who also maintain eyecite -- the
library this tool already parses citations with. Their RECAP archive carries
the party and attorney blocks scraped out of PACER, which is where real
signature-block contact details live.

WHAT THIS CAN AND CANNOT TELL YOU
    The API knows who appeared in a case. It does not know whether a given
    filing carried a Table of Authorities, so "files TOA briefs" has to be
    approximated by where they practise:

      ca9   Ninth Circuit. FRAP 28(a)(2) REQUIRES a table of authorities in
            every principal brief, so an attorney of record on a merits appeal
            files them by rule. This is the highest-signal court to pull.
      ord   District of Oregon. Substantive motion briefs usually carry one;
            routine filings do not. Expect a lower hit rate.

    Court coverage in RECAP is contributed, not exhaustive: it holds what
    people have donated, so absence from these results is not absence from the
    court.

RATE LIMITS ARE THE BINDING CONSTRAINT
    CourtListener allows 5 requests/minute, 50/hour and 125/day, whichever
    bites first. One docket costs one request, so a day's budget is roughly a
    hundred dockets. This script is built around that rather than against it:
    every response is cached on disk, every processed docket is checkpointed,
    and a re-run skips everything it already has. Stop it whenever; run it
    again tomorrow and it picks up where it stopped.

A TOKEN IS REQUIRED
    The parties and attorneys endpoints reject anonymous requests. Get a token
    from your CourtListener profile (free) and either export it or pass it:

        export COURTLISTENER_TOKEN=...
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://www.courtlistener.com/api/rest/v4"
UA = "toa-poc attorney lookup (contact: kevin.x.stone@gmail.com)"

# CourtListener's published ceilings. Kept slightly under the real numbers so a
# clock skew between us and them cannot push a run over.
PER_MINUTE, PER_HOUR, PER_DAY = 5, 48, 120
MIN_GAP = 60.0 / PER_MINUTE          # 12s between requests


class Budget:
    """Request budget across a run AND across runs.

    The daily and hourly ceilings outlive a single invocation, so the
    timestamps are persisted. Without that, running the script twice in an
    afternoon silently blows the hourly limit and every later call 429s.
    """

    def __init__(self, path: Path):
        self.path = path
        self.hits: list = []
        if path.exists():
            try:
                self.hits = [float(t) for t in json.loads(path.read_text())]
            except (ValueError, json.JSONDecodeError):
                self.hits = []

    def _prune(self, now):
        self.hits = [t for t in self.hits if now - t < 86400]

    def remaining_today(self) -> int:
        self._prune(time.time())
        return PER_DAY - len(self.hits)

    def wait_for_slot(self) -> None:
        """Block until the next request is allowed by all three ceilings."""
        while True:
            now = time.time()
            self._prune(now)
            if len(self.hits) >= PER_DAY:
                oldest = min(self.hits)
                raise Budget.Exhausted(
                    f"daily limit of {PER_DAY} requests reached; the budget "
                    f"frees up in {(86400 - (now - oldest)) / 3600:.1f} hours. "
                    f"Everything fetched so far is cached -- re-run then and it "
                    f"continues from the checkpoint.")
            waits = [0.0]
            hour = [t for t in self.hits if now - t < 3600]
            if len(hour) >= PER_HOUR:
                waits.append(3600 - (now - min(hour)) + 1)
            minute = [t for t in self.hits if now - t < 60]
            if len(minute) >= PER_MINUTE:
                waits.append(60 - (now - min(minute)) + 1)
            if self.hits:
                waits.append(MIN_GAP - (now - max(self.hits)))
            wait = max(waits)
            if wait <= 0:
                self.hits.append(now)
                self.path.write_text(json.dumps(self.hits))
                return
            print(f"    ... rate limit: waiting {wait:.0f}s", file=sys.stderr)
            time.sleep(min(wait, 60))

    class Exhausted(RuntimeError):
        pass


class Client:
    def __init__(self, token: str, cache: Path, budget: Budget):
        self.token, self.cache, self.budget = token, cache, budget
        cache.mkdir(parents=True, exist_ok=True)

    def get(self, path: str, **params) -> dict:
        """GET with an on-disk cache. A cached URL costs no request."""
        url = f"{API}/{path.strip('/')}/"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        return self.get_url(url)

    def get_url(self, url: str) -> dict:
        """As `get`, but for a URL the API handed us -- a `next` link.

        Following that link verbatim is the only pagination that is correct for
        both of CourtListener's schemes: cursor pagination is only available
        when ordering by id/date_created/date_modified, so ordering by
        date_filed silently falls back to `?page=N`. Parsing out a `cursor`
        parameter finds nothing there and stops after the first page.
        """
        key = self.cache / (hashlib.sha256(url.encode()).hexdigest()[:24] + ".json")
        if key.exists():
            return json.loads(key.read_text())

        self.budget.wait_for_slot()
        req = urllib.request.Request(url, headers={
            "Authorization": f"Token {self.token}",
            "User-Agent": UA,
            "Accept": "application/json",
        })
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    body = json.loads(r.read().decode())
                key.write_text(json.dumps(body))
                return body
            except urllib.error.HTTPError as e:
                if e.code == 401:
                    raise SystemExit(
                        "CourtListener rejected the token. The header must read "
                        "'Authorization: Token <value>' -- check the token is "
                        "current at courtlistener.com/profile/api/")
                if e.code == 429:
                    retry = int(e.headers.get("Retry-After", 60))
                    print(f"    ... 429 from the server, waiting {retry}s",
                          file=sys.stderr)
                    time.sleep(retry + 1)
                    continue
                if 500 <= e.code < 600 and attempt < 3:
                    time.sleep(5 * (attempt + 1))
                    continue
                raise
            except (urllib.error.URLError, TimeoutError):
                if attempt == 3:
                    raise
                time.sleep(5 * (attempt + 1))
        raise RuntimeError(f"gave up on {url}")


# --- turning a PACER contact block into a firm -------------------------------
# contact_raw is the address block as PACER printed it, e.g.
#     "Innovation Law Lab\n333 SW 5th Ave., Suite 200\nPortland, OR 97204"
# The firm is whichever line is neither a street, a city/state/zip, nor a
# phone -- usually but not always the first.
_STREET = re.compile(r"^\s*(?:\d|P\.?\s?O\.?\s+Box|Suite|Ste\.?|Floor|Fl\.?"
                     r"|Attn|One |Two |Three )", re.I)
_CITYZIP = re.compile(r",\s*[A-Z]{2}\s+\d{5}(?:-\d{4})?\s*$")
_PHONE = re.compile(r"^\s*(?:\+?1[-. ]?)?\(?\d{3}\)?[-. ]?\d{3}[-. ]?\d{4}|"
                    r"^\s*(?:Tel|Ph|Fax|Email|E-mail)", re.I)
_FIRMISH = re.compile(r"\b(LLP|L\.L\.P|LLC|L\.L\.C|PC|P\.C|PLLC|LP|Ltd|Inc"
                      r"|Law|Legal|Attorneys?|Counsel|Group|Firm|Office|Center"
                      r"|Project|Associates|Partners|&)\b", re.I)


def firm_from_contact(contact_raw: str, attorney_name: str = "") -> str:
    """Best guess at the firm. Never the last word: contact_raw is kept in the
    CSV so a human can check any row."""
    if not contact_raw:
        return ""
    lines = [l.strip() for l in contact_raw.splitlines() if l.strip()]
    surname = (attorney_name or "").split()[-1].lower() if attorney_name else ""
    cands = []
    for line in lines:
        if _STREET.match(line) or _CITYZIP.search(line) or _PHONE.match(line):
            continue
        if "@" in line:
            continue
        # the attorney's own name repeated at the top of the block
        if surname and surname in line.lower() and not _FIRMISH.search(line):
            continue
        cands.append(line)
    if not cands:
        return ""
    firmish = [c for c in cands if _FIRMISH.search(c)]
    return (firmish or cands)[0]


def dockets(cl: Client, court: str, since: str, limit: int):
    """Docket stubs for a court, newest first, one page at a time.

    Ordered by -date_filed, which is what makes the list useful and also what
    rules out cursor pagination (allowed only on id/date_created/date_modified),
    so the API paginates by page number here. Either way we just follow `next`.
    """
    params = {"court": court, "order_by": "-date_filed",
              "fields": "id,case_name,date_filed,docket_number,court"}
    if since:
        params["date_filed__gte"] = since
    page = cl.get("dockets", **params)
    seen = 0
    while True:
        for d in page.get("results") or []:
            yield d
            seen += 1
            if seen >= limit:
                return
        nxt = page.get("next")
        if not nxt:
            return
        page = cl.get_url(nxt)


def attorneys_for(cl: Client, docket_id: int):
    """Every attorney of record on one docket. One request per docket, which
    is the whole cost model: the daily budget is a hundred-odd dockets."""
    page = cl.get("attorneys", docket=docket_id, filter_nested_results="true")
    return page.get("results") or []


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--court", default="ca9",
                    help="CourtListener court id. ca9 = Ninth Circuit (FRAP 28 "
                         "requires a TOA); ord = District of Oregon. (default: ca9)")
    ap.add_argument("--since", default="",
                    help="only dockets filed on or after this date (YYYY-MM-DD)")
    ap.add_argument("--max-dockets", type=int, default=60,
                    help="how many dockets to walk this run (default: 60)")
    ap.add_argument("--out", default="outreach/leads.csv", help="CSV to write")
    ap.add_argument("--state", default="",
                    help="keep only attorneys whose address is in this state, "
                         "e.g. OR")
    ap.add_argument("--cache", default="outreach/.cache",
                    help="response cache; delete it to force a refetch")
    ap.add_argument("--token", default=os.environ.get("COURTLISTENER_TOKEN", ""))
    args = ap.parse_args(argv)

    if not args.token:
        raise SystemExit(
            "No API token. The parties and attorneys endpoints reject anonymous\n"
            "requests. Get one (free) at https://www.courtlistener.com/profile/api/\n"
            "then:  export COURTLISTENER_TOKEN=...")

    cache = Path(args.cache)
    budget = Budget(cache / "budget.json")
    seen_path = cache / f"done-{args.court}.json"
    done = set(json.loads(seen_path.read_text())) if seen_path.exists() else set()
    cl = Client(args.token, cache, budget)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    rows: dict = {}
    if out.exists():                       # merge with an earlier run
        with out.open() as fh:
            for r in csv.DictReader(fh):
                rows[(r["email"] or f"{r['name']}|{r['firm']}").lower()] = r

    print(f"court {args.court} | {budget.remaining_today()} requests left today "
          f"| {len(rows)} attorneys already in {out}", file=sys.stderr)

    walked = 0
    try:
        for d in dockets(cl, args.court, args.since, args.max_dockets):
            if d["id"] in done:
                continue
            walked += 1
            print(f"  [{walked}] {d.get('case_name', '?')[:60]} "
                  f"({d.get('date_filed')})", file=sys.stderr)
            for a in attorneys_for(cl, d["id"]):
                name = (a.get("name") or "").strip()
                email = (a.get("email") or "").strip().lower()
                contact = a.get("contact_raw") or ""
                if not name:
                    continue
                if args.state and not re.search(
                        rf",\s*{re.escape(args.state)}\s+\d{{5}}", contact, re.I):
                    continue
                roles = {p.get("role") for p in (a.get("parties_represented") or [])}
                key = email or f"{name}|{firm_from_contact(contact, name)}".lower()
                row = {
                    "name": name,
                    "firm": firm_from_contact(contact, name),
                    "email": email,
                    "phone": (a.get("phone") or "").strip(),
                    "court": args.court,
                    "case_name": d.get("case_name", ""),
                    "docket_number": d.get("docket_number", ""),
                    "date_filed": d.get("date_filed", ""),
                    "roles": "; ".join(sorted(r for r in roles if r)),
                    "contact_raw": contact.replace("\n", " / "),
                }
                if key in rows and rows[key].get("email"):
                    continue               # first sighting wins; keep it stable
                rows[key] = row
            done.add(d["id"])
    except Budget.Exhausted as e:
        print(f"\nstopping: {e}", file=sys.stderr)
    except KeyboardInterrupt:
        print("\ninterrupted -- writing what we have", file=sys.stderr)
    finally:
        seen_path.write_text(json.dumps(sorted(done)))
        cols = ["name", "firm", "email", "phone", "court", "case_name",
                "docket_number", "date_filed", "roles", "contact_raw"]
        with out.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            for r in sorted(rows.values(), key=lambda r: (r["firm"], r["name"])):
                w.writerow({c: r.get(c, "") for c in cols})
        withmail = sum(1 for r in rows.values() if r.get("email"))
        print(f"\n{len(rows)} attorneys ({withmail} with an email address) "
              f"-> {out}\n{len(done)} dockets processed for {args.court}; "
              f"{budget.remaining_today()} requests left today", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
