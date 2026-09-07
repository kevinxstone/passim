#!/usr/bin/env python
"""Produce a 'never been marked' copy of a brief, for testing.

Strips every TA mark the document already carries and deletes its printed
Table of Authorities, keeping the heading -- i.e. the input shape mark_toa.py
expects to receive from a firm. Useful for re-running the tool end to end on a
brief that arrives already marked, without hand-editing it in Word first.

    python make_clean_copy.py "in.docx" "out.docx"

Reuses the tool's own region finder and block deletion, so the deletion is the
same tested code path mark_toa.py uses, not a second implementation that can
drift from it.
"""

from __future__ import annotations

import os
import sys

from docx import Document

from toa.extract import RunLocator, commit_parts, extract_runs, find_toa_region
from toa.inject import (
    _body_child_containing,
    _delete_between,
    strip_existing_ta_marks,
)


def make_clean_copy(src, dst) -> dict:
    doc = Document(str(src))
    # before extraction: removing elements moves every offset run_index needs
    removed = strip_existing_ta_marks(doc)

    full_text, run_index = extract_runs(doc)
    region = find_toa_region(full_text)
    stats = {"ta_removed": removed, "toa_deleted_blocks": 0,
             "toa_section_breaks_kept": 0, "toa_found": region is not None}
    if region is not None:
        loc = RunLocator(run_index)
        body = doc.element.body
        head = _body_child_containing(body, loc.find(region.start)["p"])
        end = _body_child_containing(body, loc.find(region.end)["p"])
        if head is not None and end is not None and head is not end:
            _delete_between(body, head, end, stats)

    commit_parts(doc)
    doc.save(str(dst))
    return stats


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if len(argv) != 2:
        print(__doc__)
        return 2
    src, dst = (os.path.expanduser(a) for a in argv)
    if not os.path.isfile(src):
        print(f"error: {src} is not a file", file=sys.stderr)
        return 2
    s = make_clean_copy(src, dst)
    print(f"  TA marks removed    : {s['ta_removed']}")
    if s["toa_found"]:
        print(f"  TOA blocks removed  : {s['toa_deleted_blocks']}")
        print(f"  section breaks kept : {s['toa_section_breaks_kept']}")
    else:
        print("  no printed TOA heading found -- nothing to delete")
    print(f"  -> {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
