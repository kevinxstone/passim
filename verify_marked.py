#!/usr/bin/env python
"""Check everything about a marked .docx that can be checked without Word.

Word itself is the only thing that can answer "does the table build?" -- see
LEARNINGS L1/L3, and note LibreOffice is no substitute: it round-trips TA and
TOA fields as opaque unknown fields and has no Table of Authorities index type,
so it renders the placeholder and never builds anything.

What IS checkable is whether the file carries the structure Word needs:

    python verify_marked.py out/brief-marked.docx [...]

Exit status is non-zero if any invariant fails.
"""

from __future__ import annotations

import html
import os
import re
import sys
import zipfile
from collections import Counter

PARTS = ("document.xml", "footnotes.xml", "endnotes.xml")
CATS = {"1": "Cases", "2": "Statutes", "3": "Other Authorities",
        "4": "Rules", "5": "Treatises", "6": "Regulations",
        "7": "Constitutional Provisions"}


def _xml(z):
    return "".join(z.read(n).decode("utf8", "replace")
                   for n in z.namelist() if n.endswith(PARTS))


def _stale_lock(path):
    """Word's leftover `~$<name>` owner file, which makes Word hang on open."""
    d, n = os.path.split(os.path.abspath(path))
    for cand in (os.listdir(d) if os.path.isdir(d) else []):
        if cand.startswith("~$") and n.endswith(cand[2:]):
            return os.path.join(d, cand)
    return None


def verify(path):
    z = zipfile.ZipFile(path)
    xml = _xml(z)
    marks = [html.unescape(m) for m in re.findall(r'<w:fldSimple[^>]*w:instr="([^"]*)"', xml)
             if " TA " in m]
    complex_ta = len([t for t in re.findall(r"<w:instrText[^>]*>(.*?)</w:instrText>", xml, re.S)
                      if " TA " in t])
    instr = [html.unescape(t) for t in
             re.findall(r"<w:instrText[^>]*>(.*?)</w:instrText>", xml, re.S)]
    toa = sorted({m.group(1) for t in instr if " TOA " in t
                  for m in [re.search(r'\\c\s+"?(\d+)', t)] if m})
    longs = [m.group(1) for i in marks for m in [re.search(r'\\l\s+"(.*?)"\s+\\s', i)] if m]
    cats = [m.group(1) for i in marks for m in [re.search(r'\\c\s+"?(\d+)', i)] if m]
    settings = z.read("word/settings.xml").decode("utf8", "replace")

    checks = [
        # LEARNINGS L1: Word for Mac indexes ONLY the fldSimple form
        ("at least one TA mark", len(marks) > 0, f"{len(marks)}"),
        ("no TA mark encoded as a complex field", complex_ta == 0,
         f"{complex_ta} found -- Word for Mac will ignore these (L1)"),
        # every mark needs a TOA field for its category or it is tabled nowhere
        ("every mark's category has a TOA field", not (set(cats) - set(toa)),
         f"orphans: {[CATS.get(c, c) for c in sorted(set(cats) - set(toa))]}"),
        # Word groups rows by EXACT \l match, so one cite in two categories splits
        ("no long cite in two categories",
         not [l for l in set(longs) if len({c for l2, c in zip(longs, cats) if l2 == l}) > 1],
         "a long cite appears under two \\c values"),
        ("every TA mark has a \\l long cite", len(longs) == len(marks),
         f"{len(marks) - len(longs)} mark(s) missing \\l"),
        # LEARNINGS L2: schema position matters, but presence is what we can check
        ("updateFields is set", "updateFields" in settings, "absent"),
        # not a property of the file, but the thing most likely to make Word
        # hang on it -- and it presents as "the document is corrupt"
        ("no stale Word lock file beside it", _stale_lock(path) is None,
         f"{os.path.basename(_stale_lock(path) or '')} -- delete it, or Word "
         f"will hang thinking the document is already open"),
    ]

    print(f"\n{os.path.basename(path)}")
    print(f"  {len(marks)} TA marks | {len(set(longs))} distinct authorities | "
          f"TOA fields: {[CATS.get(c, c) for c in toa]}")
    ok = True
    for name, passed, detail in checks:
        print(f"  {'PASS' if passed else 'FAIL'}  {name}" + ("" if passed else f"  ({detail})"))
        ok &= passed
    per = Counter(CATS.get(c, c) for c in cats)
    print(f"  marks per category: {dict(sorted(per.items()))}")
    return ok


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    if not argv:
        print(__doc__)
        return 2
    ok = all([verify(os.path.expanduser(a)) for a in argv])
    print("\n" + ("all structural invariants pass -- the remaining question "
                  "(does Word build the table?) needs real Word: Cmd+A, fn+F9"
                  if ok else "FAILURES above"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
