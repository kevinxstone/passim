#!/usr/bin/env python
"""Auto-mark legal citations in a .docx so Word can build a Table of Authorities.

Usage:
    python mark_toa.py input/brief.docx
    python mark_toa.py input/brief.docx --out out/x.docx --audit out/x.md

Flow: open -> extract runs (body + tables + footnotes) -> eyecite + detector
authorities -> find printed-TOA region -> stamp TA marks + swap in live TOA
fields -> save -> write audit.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from docx import Document

from toa.additional import load_additional_authorities
from toa.audit import write_audit
from toa.extract import (
    commit_parts,
    compatibility_mode,
    extract_runs,
    find_toa_region,
)
from toa.inject import mark_document, strip_existing_ta_marks
from toa.model import AuthorityResult, build_authorities


@dataclass
class RunSummary:
    result: AuthorityResult
    mark_audit: dict
    toa_region: object
    additional_not_found: list
    out_docx: Path
    out_audit: Path


def choose_ta_encoding(doc, requested: str = "auto") -> str:
    """The TA mark encoding. "auto" is always the complex field: it is the only
    form that both opens and indexes on every document we have tested
    (LEARNINGS L15). fldSimple hangs Word on documents authored in Word (L14)
    and survives only as an explicit override for experiments. `doc` is kept
    in the signature so a future rule can look at the document again."""
    if requested != "auto":
        return requested
    return "complex"


def run_pipeline(src, out_docx, out_audit, *, exclude_declaration_dockets=False,
                 additional=None, strip_existing=False,
                 ta_encoding="auto") -> RunSummary:
    """Mark `src` and write the marked .docx + audit report. Returns a
    RunSummary so callers (CLI, tests) can inspect the counts."""
    src, out_docx, out_audit = Path(src), Path(out_docx), Path(out_audit)
    out_docx.parent.mkdir(parents=True, exist_ok=True)
    out_audit.parent.mkdir(parents=True, exist_ok=True)

    doc = Document(str(src))
    # before extraction: removing elements moves every offset run_index needs
    stripped = strip_existing_ta_marks(doc) if strip_existing else 0
    full_text, run_index = extract_runs(doc)
    # the region is found FIRST so build_authorities can refuse to take an
    # authority's long cite from the printed table (see model._pick_anchor)
    toa_region = find_toa_region(full_text)
    result = build_authorities(
        full_text, exclude_declaration_dockets=exclude_declaration_dockets,
        toa_region=toa_region)

    additional_not_found: list = []
    if additional:
        added, additional_not_found = load_additional_authorities(
            additional, full_text)
        result.authorities.extend(added)

    mark_audit = mark_document(doc, result.authorities, run_index, toa_region,
                               full_text, encoding=choose_ta_encoding(doc, ta_encoding))
    commit_parts(doc)
    doc.save(str(out_docx))
    mark_audit["stripped_existing_ta"] = stripped
    write_audit(out_audit, result, mark_audit, additional_not_found)
    return RunSummary(result, mark_audit, toa_region, additional_not_found,
                      out_docx, out_audit)


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input_docx", help="source .docx to mark")
    ap.add_argument("--out", default=None,
                    help="output .docx (default: out/<name>-marked.docx)")
    ap.add_argument("--audit", default=None,
                    help="audit report path (default: out/<name>-audit.md)")
    ap.add_argument("--platform", choices=["mac", "windows"], default="mac",
                    help="target Word platform (both use the same fldSimple "
                         "TA encoding; kept so they can diverge if needed)")
    ap.add_argument("--exclude-declaration-dockets", action="store_true",
                    help="drop docket cases whose every occurrence is a "
                         "declaration / 'filed at' reference (e.g. Clear Clinic "
                         "v. Noem) rather than a cited authority")
    ap.add_argument("--ta-encoding", choices=["auto", "simple", "complex"],
                    default="auto",
                    help="how TA marks are written. auto (default) = complex, "
                         "the form Word itself writes; the only one that both "
                         "opens and indexes everywhere (L15). simple (w:fldSimple) "
                         "is an experiment-only override: it hangs Word on "
                         "documents authored in Word (L14)")
    ap.add_argument("--strip-existing-marks", action="store_true",
                    help="remove TA marks the document already carries (from "
                         "hand-marking with Alt+Shift+I) before stamping. "
                         "Without this the two sets stack and Word for Windows "
                         "tables every authority twice")
    ap.add_argument("--additional", default=None,
                    help="sidecar file of manually-added authorities, one per "
                         "line: 'CATEGORY | LONG_CITE | LOCATE_STRING'")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    src = Path(args.input_docx)
    if not src.is_file():
        print(f"error: {src} is not a file", file=sys.stderr)
        return 2
    if src.suffix.lower() != ".docx":
        print(f"error: {src} is not a .docx (PDF / legacy .doc are not "
              f"supported; see README 'Input format')", file=sys.stderr)
        return 2
    stem = src.stem
    out_docx = Path(args.out) if args.out else Path("out") / f"{stem}-marked.docx"
    out_audit = Path(args.audit) if args.audit else Path("out") / f"{stem}-audit.md"

    if args.platform == "windows":
        print("[note] --platform windows: Word for Windows also indexes TA marks "
              "as w:fldSimple, so the mac encoding is reused as-is.")

    summary = run_pipeline(
        src, out_docx, out_audit,
        exclude_declaration_dockets=args.exclude_declaration_dockets,
        additional=args.additional, strip_existing=args.strip_existing_marks,
        ta_encoding=args.ta_encoding)
    result, mark_audit = summary.result, summary.mark_audit

    # ---- console summary -------------------------------------------------
    cat_counts = Counter(a.category_label for a in result.authorities)
    total_marks = mark_audit["marked"] + mark_audit["marked_crossrun"]
    if mark_audit.get("stripped_existing_ta"):
        print(f"Pre-existing TA marks removed: "
              f"{mark_audit['stripped_existing_ta']}")
    print(f"TA encoding: {mark_audit.get('ta_encoding')} "
          f"(compatibilityMode {compatibility_mode(Document(str(out_docx)))})")
    print(f"Authorities: {len(result.authorities)}  {dict(cat_counts)}")
    print(f"TA marks stamped: {total_marks} "
          f"({mark_audit['marked']} single-run + "
          f"{mark_audit['marked_crossrun']} cross-run)")
    print(f"Skipped in printed-TOA region: {mark_audit['skipped_toa']}")
    print(f"Truly unmappable (skipped): {mark_audit['skipped_unmappable']}")
    if result.excluded_dockets:
        print(f"Excluded declaration-context dockets: "
              f"{len(result.excluded_dockets)}")
    if summary.additional_not_found:
        print(f"Manually-added authorities not located in body: "
              f"{len(summary.additional_not_found)} (see audit)")
    if summary.toa_region is None:
        print("WARNING: no printed TABLE OF AUTHORITIES heading found. TOA "
              "fields were inserted at the START of the document -- move them "
              "where the table belongs. (see audit)", file=sys.stderr)
    else:
        print(f"Printed-TOA region: chars {tuple(summary.toa_region)}; "
              f"{mark_audit['toa_deleted_blocks']} block(s) replaced, "
              f"{mark_audit['toa_section_breaks_kept']} section break(s) kept")
    print(f"TOA field categories: {mark_audit['toa_categories']}")
    if mark_audit.get("empty_categories"):
        print(f"No TOA field for {mark_audit['empty_categories']}: authorities "
              f"found but every occurrence was skipped (front matter / not "
              f"located), so the section would have been empty (see audit)")
    print(f"-> {out_docx}")
    print(f"-> {out_audit}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
