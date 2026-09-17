#!/usr/bin/env python
"""Run the citation detectors over every Oregon opinion text and report what
they see -- and what they do not.

    .venv/bin/python outreach/oregon-opinions/benchmark.py            # all texts
    .venv/bin/python outreach/oregon-opinions/benchmark.py --limit 200

Not a test. The opinions carry no table of authorities, so there is no ground
truth to score against; what a corpus of 1,600 dense Oregon documents is good
for is finding the NEXT citation family the detectors cannot see. The report
has three parts:

  1. category totals: how many rows each category received across the corpus,
     so a change to a detector shows up as a moved number;
  2. "acronym + number" tokens that no detector claimed -- the raw material for
     the next detector (this is how OEC, OAR, Or Laws and Or Const were found,
     L28);
  3. rows that look like record cites or docket numbers, which must be zero.

Reads `fulltxt/` (pdftotext -layout of `pdfs/`, both gitignored; regenerate
with or_counsel.py and pdftotext). Writes `benchmark-report.md` beside it.
"""
from __future__ import annotations

import argparse
import collections
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))

from toa.extract import find_toa_region          # noqa: E402
from toa.model import build_authorities           # noqa: E402

# An upper-case token of 2-5 letters followed by a number: "OEC 403",
# "OAR 660-004-0040", "UTCR 5.100", "ORS 19.010", but also "ER 12" and
# "PGE 3" and "COVID 19". Everything a detector already claims is subtracted;
# what remains, ranked by frequency, is the candidate list.
_ACRONYM_NUM = re.compile(r"\b([A-Z]{2,5})\s+(\d[\d.\-()a-zA-Z]*)")
_CLAIMED = re.compile(r"^(ORS|ORCP|ORAP|UTCR|OEC|OAR|USSG|CCR|CFR|USC)$")
_RECORD = re.compile(r"^(?:A\d{6}|S\d{6}|SC\s*S\d{6}|(?:Tr|ER|App|Rec|SER)\s+\d+)$")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--texts", default=str(HERE / "fulltxt"))
    args = ap.parse_args(argv)

    texts = sorted(Path(args.texts).glob("*.txt"))
    if args.limit:
        texts = texts[: args.limit]
    if not texts:
        print(f"no texts under {args.texts}; run or_counsel.py then pdftotext", file=sys.stderr)
        return 1

    cats = collections.Counter()
    rows_per_doc = []
    unclaimed = collections.Counter()
    unclaimed_docs = collections.Counter()
    record_like = collections.Counter()
    families = collections.Counter()
    errors = 0

    for i, p in enumerate(texts, 1):
        text = p.read_text(errors="ignore")
        try:
            region = find_toa_region(text)
            auths = build_authorities(text, toa_region=region).authorities
        except Exception as e:                       # a crash IS a finding
            errors += 1
            print(f"ERROR {p.name}: {e!r}", file=sys.stderr)
            continue
        rows_per_doc.append(len(auths))
        for a in auths:
            cats[a.category_label] += 1
            if _RECORD.match(a.long_cite):
                record_like[a.long_cite] += 1
            fam = re.match(r"^(ORS|ORCP|ORAP|UTCR|OEC|OAR|Or Laws|Or Const|US Const)\b", a.long_cite)
            if fam:
                families[fam.group(1)] += 1
        seen_here = set()
        for m in _ACRONYM_NUM.finditer(text):
            tok = m.group(1)
            if _CLAIMED.match(tok):
                continue
            unclaimed[tok] += 1
            seen_here.add(tok)
        for tok in seen_here:
            unclaimed_docs[tok] += 1
        if i % 200 == 0:
            print(f"{i}/{len(texts)}", file=sys.stderr)

    n = len(rows_per_doc)
    lines = ["# Detector benchmark over the Oregon opinion corpus", "",
             f"{n} opinions parsed, {errors} crashed, "
             f"{sum(rows_per_doc)} authority rows ({sum(rows_per_doc) / max(n, 1):.1f} per opinion).", "",
             "## Rows by category", "", "| category | rows |", "|---|---:|"]
    lines += [f"| {c} | {k} |" for c, k in cats.most_common()]
    lines += ["", "## Oregon families the detector claims", "", "| family | rows |", "|---|---:|"]
    lines += [f"| {f} | {k} |" for f, k in families.most_common()]
    lines += ["", "## Unclaimed acronym + number tokens (candidate families)", "",
              "Ranked by the number of opinions containing the token. Most are not "
              "citations (record references, agency names, statute chapter headers); "
              "the ones that are belong in a detector.", "",
              "| token | opinions | occurrences | example |", "|---|---:|---:|---|"]
    for tok, docs in unclaimed_docs.most_common(40):
        lines.append(f"| {tok} | {docs} | {unclaimed[tok]} | |")
    lines += ["", "## Record-cite or docket-number rows (must be empty)", ""]
    lines += ([f"- {r} ({k})" for r, k in record_like.most_common()] or ["- none"])

    report = HERE / "benchmark-report.md"
    report.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nwrote {report}", file=sys.stderr)
    return 1 if (errors or record_like) else 0


if __name__ == "__main__":
    sys.exit(main())
