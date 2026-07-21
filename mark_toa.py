#!/usr/bin/env python
"""Auto-mark legal citations in a .docx so Word can build a Table of Authorities.

Usage:
    python mark_toa.py input/brief.docx
    python mark_toa.py input/brief.docx --out out/x.docx --audit out/x.md

Flow: open -> extract runs -> eyecite authorities -> find printed-TOA region ->
stamp TA marks + swap in live TOA field -> save -> write audit.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from docx import Document

from toa.audit import write_audit
from toa.extract import extract_runs
from toa.inject import find_toa_region, mark_document
from toa.model import build_authorities


def parse_args():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input_docx", help="source .docx to mark")
    ap.add_argument("--out", default=None,
                    help="output .docx (default: out/<name>-marked.docx)")
    ap.add_argument("--audit", default=None,
                    help="audit report path (default: out/<name>-audit.md)")
    ap.add_argument("--platform", choices=["mac", "windows"], default="mac",
                    help="target Word platform (only mac implemented)")
    ap.add_argument("--exclude-declaration-dockets", action="store_true",
                    help="drop docket cases whose every occurrence is a "
                         "declaration / 'filed at' reference (e.g. Clear Clinic "
                         "v. Noem) rather than a cited authority")
    ap.add_argument("--additional", default=None,
                    help="sidecar file of manually-added authorities, one per "
                         "line: 'CATEGORY | LONG_CITE | LOCATE_STRING'")
    return ap.parse_args()


def main() -> None:
    args = parse_args()
    src = Path(args.input_docx)
    stem = src.stem
    out_docx = Path(args.out) if args.out else Path("out") / f"{stem}-marked.docx"
    out_audit = Path(args.audit) if args.audit else Path("out") / f"{stem}-audit.md"
    out_docx.parent.mkdir(parents=True, exist_ok=True)
    out_audit.parent.mkdir(parents=True, exist_ok=True)

    if args.platform == "windows":
        print("[note] --platform windows: Word for Windows also indexes TA marks "
              "as w:fldSimple, so the mac encoding is reused as-is.")

    doc = Document(str(src))
    full_text, run_index = extract_runs(doc)
    authorities, cites, resolved, merges, excluded_dockets = build_authorities(
        full_text, exclude_declaration_dockets=args.exclude_declaration_dockets)

    additional_not_found = []
    if args.additional:
        from toa.additional import load_additional_authorities
        added, additional_not_found = load_additional_authorities(
            args.additional, full_text)
        authorities.extend(added)

    toa_region = find_toa_region(full_text)

    mark_audit = mark_document(doc, authorities, run_index, toa_region, full_text)
    doc.save(str(out_docx))
    write_audit(out_audit, authorities, cites, resolved, mark_audit, full_text,
                merges, excluded_dockets, additional_not_found)

    # ---- console summary -------------------------------------------------
    from collections import Counter
    cat_counts = Counter(a.category_label for a in authorities)
    region_txt = f"chars {toa_region}" if toa_region else "NOT FOUND"
    total_marks = mark_audit["marked"] + mark_audit.get("marked_crossrun", 0)
    print(f"Authorities: {len(authorities)}  {dict(cat_counts)}")
    print(f"TA marks stamped: {total_marks} "
          f"({mark_audit['marked']} single-run + "
          f"{mark_audit.get('marked_crossrun', 0)} cross-run)")
    print(f"Skipped in printed-TOA region: {mark_audit['skipped_toa']}")
    print(f"Truly unmappable (skipped): {mark_audit.get('skipped_unmappable', 0)}")
    if excluded_dockets:
        print(f"Excluded declaration-context dockets: {len(excluded_dockets)}")
    print(f"Printed-TOA region: {region_txt}")
    print(f"TOA field categories: {mark_audit.get('toa_categories')}")
    print(f"-> {out_docx}")
    print(f"-> {out_audit}")


if __name__ == "__main__":
    main()
