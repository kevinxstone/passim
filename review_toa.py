#!/usr/bin/env python
"""Check the Table of Authorities a document already has.

    .venv/bin/python review_toa.py "brief.docx"      # or brief.pdf

Reads the printed table, compares it against every authority the body cites,
and reports what is missing, what is tabled but never cited, and where the
page references disagree -- with a heading, a quotation and an estimated page
for each, so every finding can be checked in the document.

Changes nothing and writes nothing. `mark_toa.py` is the half of the tool that
produces a document; this half only reports.
"""
import argparse
import sys
from pathlib import Path

from docx import Document

from toa.extract import extract_runs, find_toa_region
from toa.model import build_authorities
from toa.pdf import PdfError, extract_text, is_pdf
from toa.review import review


def _show(f, indent="    "):
    loc = f.locations[0] if f.locations else None
    where = " | ".join(x for x in [
        loc.page_label if loc else "",
        loc.heading if loc and loc.heading else "",
        f"cited {f.times_cited}x" if f.times_cited else "",
    ] if x)
    print(f"{indent}{f.cite}")
    if where:
        print(f"{indent}  {where}")
    if loc and loc.snippet:
        print(f"{indent}  \"{loc.snippet}\"")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", help="the .docx or .pdf to check")
    args = ap.parse_args(argv)

    if is_pdf(args.path):
        try:
            full_text = extract_text(args.path)
        except PdfError as exc:
            print(f"error: {exc}")
            return 2
    else:
        full_text, _ = extract_runs(Document(args.path))
    region = find_toa_region(full_text)
    authorities = build_authorities(full_text, toa_region=region).authorities
    rv = review(full_text, authorities, region)

    print(f"{Path(args.path).name}\n")
    if not rv.has_table:
        print("  No Table of Authorities found to check.")
        print(f"  The brief cites {len(authorities)} authorities. "
              f"Use mark_toa.py to build a table from them.")
        return 1

    print(f"  rows in the table : {len(rv.entries)}")
    print(f"  matched           : {rv.matched}")
    print(f"  missing           : {len(rv.missing)}")
    print(f"  never cited       : {len(rv.uncited)}")
    print(f"  page differences  : {len(rv.page_diffs)}")

    if rv.clean:
        print("\n  Every authority cited appears in the table, and every row "
              "is cited.")
        return 0

    if rv.missing:
        rv.missing.sort(key=lambda f: (f.locations[0].page or 0) if f.locations else 0)
        print(f"\n  CITED IN THE BRIEF, MISSING FROM THE TABLE ({len(rv.missing)})")
        for f in rv.missing:
            _show(f)
    if rv.uncited:
        print(f"\n  IN THE TABLE, NOT FOUND IN THE BRIEF ({len(rv.uncited)})")
        for f in rv.uncited:
            print(f"    {f.cite}   [table says p. {f.table_pages}]")
    if rv.page_diffs:
        print(f"\n  PAGE REFERENCES THAT DISAGREE ({len(rv.page_diffs)})")
        for f in rv.page_diffs:
            print(f"    {f.cite}")
            print(f"      table says {f.table_pages}; found near {f.body_pages}")
    if rv.unmatched_entries:
        print(f"\n  ROWS THAT COULD NOT BE CHECKED ({len(rv.unmatched_entries)})")
        print("    No reporter citation to match on -- books and the like.")
        for e in rv.unmatched_entries:
            print(f"    {e.text}")

    print("\n  Estimated pages come from the table's own numbering. Use them to "
          "find\n  the passage, not to cite by. Every finding is a place to "
          "look, not a\n  conclusion -- confirm it against the document.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
