#!/usr/bin/env python
"""Check everything about a marked .docx that can be checked without Word.

Word itself is the only thing that can answer "does the table build?" -- see
LEARNINGS L1/L3, and note LibreOffice is no substitute: it round-trips TA and
TOA fields as opaque unknown fields and has no Table of Authorities index type,
so it renders the placeholder and never builds anything.

What IS checkable is whether the file carries the structure Word needs -- in
particular the two ways a TA mark can be silently wrong: written as
w:fldSimple (hangs Word on Word-authored documents, L14) or with its field-code
runs marked hidden (opens, but Word indexes nothing, L15).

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

from lxml import etree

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


def _heading_above_first_toa(z):
    """Text of the paragraph immediately before the first TOA field's
    paragraph, whitespace-collapsed; None if there is no TOA field or nothing
    precedes it."""
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    root = etree.fromstring(z.read("word/document.xml"))
    for p in root.iter(W + "p"):
        if any(" TOA " in (it.text or "") for it in p.iter(W + "instrText")):
            prev = p.getprevious()
            while prev is not None and prev.tag != W + "p":
                prev = prev.getprevious()
            if prev is None:
                return None
            return " ".join("".join(t.text or "" for t in prev.iter(W + "t")).split())
    return None


def verify(path):
    z = zipfile.ZipFile(path)
    xml = _xml(z)
    marks = [html.unescape(m) for m in re.findall(r'<w:fldSimple[^>]*w:instr="([^"]*)"', xml)
             if " TA " in m]
    instr = [html.unescape(t) for t in
             re.findall(r"<w:instrText[^>]*>(.*?)</w:instrText>", xml, re.S)]
    complex_codes = [t for t in instr if " TA " in t]
    complex_ta = len(complex_codes)
    codes = marks + complex_codes                    # every TA code, either encoding
    toa = sorted({m.group(1) for t in instr if " TOA " in t
                  for m in [re.search(r'\\c\s+"?(\d+)', t)] if m})
    longs = [m.group(1) for i in codes for m in [re.search(r'\\l\s+"(.*?)"\s+\\s', i)] if m]
    cats = [m.group(1) for i in codes for m in [re.search(r'\\c\s+"?(\d+)', i)] if m]
    settings = z.read("word/settings.xml").decode("utf8", "replace")
    m = re.search(r'compatibilityMode[^>]*w:val="(\d+)"', settings)
    compat = int(m.group(1)) if m else 0
    got_simple, got_complex = len(marks), complex_ta
    # a TA field-code run marked hidden is silently NOT indexed by Word (L15)
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    hidden_ta = 0
    for n in z.namelist():
        if not n.endswith(PARTS):
            continue
        root = etree.fromstring(z.read(n))
        for it in root.iter(W + "instrText"):
            if " TA " in (it.text or ""):
                rpr = it.getparent().find(W + "rPr")
                if rpr is not None and rpr.find(W + "vanish") is not None:
                    hidden_ta += 1
    # the heading the reader sees above the built table. The Word check reads
    # the table bodies, not this line, so a heading trimmed to "TABLE OF"
    # shipped through three verified runs of the real brief (L19).
    heading = _heading_above_first_toa(z)
    heading_ok = heading is not None and re.search(r"table\s+of\s+authorities\s*$",
                                                  heading, re.I) is not None

    checks = [
        # LEARNINGS L1: Word for Mac indexes ONLY the fldSimple form
        ("at least one TA mark", (got_simple + got_complex) > 0, "0"),
        # L14: this form hangs Word on any document authored in Word
        ("no TA mark written as w:fldSimple", got_simple == 0,
         f"{got_simple} found -- hangs Word-authored documents (L14)"),
        # L15: Word does not index a TA field whose code runs are hidden text
        ("no TA field-code run is hidden text", hidden_ta == 0,
         f"{hidden_ta} run(s) carry <w:vanish/> -- Word will report 'No table "
         f"of authorities entries found' (L15)"),
        # every mark needs a TOA field for its category or it is tabled nowhere
        ("every mark's category has a TOA field", not (set(cats) - set(toa)),
         f"orphans: {[CATS.get(c, c) for c in sorted(set(cats) - set(toa))]}"),
        # Word groups rows by EXACT \l match, so one cite in two categories splits
        ("no long cite in two categories",
         not [l for l in set(longs) if len({c for l2, c in zip(longs, cats) if l2 == l}) > 1],
         "a long cite appears under two \\c values"),
        ("every TA mark has a \\l long cite", len(longs) == len(codes),
         f"{len(codes) - len(longs)} mark(s) missing \\l"),
        # LEARNINGS L2: schema position matters, but presence is what we can check
        ("updateFields is set", "updateFields" in settings, "absent"),
        ("heading above the first TOA field reads TABLE OF AUTHORITIES", heading_ok,
         f"reads {heading!r}" if heading is not None else "no paragraph precedes the first TOA field"),
        # not a property of the file, but the thing most likely to make Word
        # hang on it -- and it presents as "the document is corrupt"
        ("no stale Word lock file beside it", _stale_lock(path) is None,
         f"{os.path.basename(_stale_lock(path) or '')} -- delete it, or Word "
         f"will hang thinking the document is already open"),
    ]

    print(f"\n{os.path.basename(path)}")
    print(f"  {got_complex} complex + {got_simple} fldSimple TA marks | "
          f"{len(set(longs))} distinct authorities | compat {compat} | "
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
