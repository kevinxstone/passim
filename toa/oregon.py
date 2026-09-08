"""Detect Oregon statute and rule citations, which eyecite cannot parse.

Oregon cites statutes as bare ORS numbers with no section symbol and no
title/section split -- "ORS 164.205(2)", "ORS 659A.030" -- and its rules the
same way: "ORCP 21 A(8)" (Rules of Civil Procedure), "ORAP 5.05(2)(a)" (Rules of
Appellate Procedure), "UTCR 5.100" (Uniform Trial Court Rules). eyecite is
reporter-driven and returns nothing for any of them, so both official OJD
sample briefs scored 100% on cases and 0% on statutes and rules
(input/README.md, "Oregon").

Grouping follows the house conventions already used for federal material:

  ORS    by section, subsections dropped -- "ORS 164.205" for 164.205(2) --
         exactly as statute.py treats "§ 1229a(b)(4)(A)". Category Statutes.
  ORCP / ORAP / UTCR
         by the FULL cite including subsections, as rules.py does, because
         the printed tables list "ORCP 21 A(8)" as the entry. Category Rules.

OCR'd input puts stray spaces inside parentheses ("(1 )") and glues the
sub-rule letter to the number ("71B"); both are normalised. An OCR misread
such as "ORCP 718" for "71B" is input quality and is left alone.
"""

from __future__ import annotations

import re

from toa.authority import Authority

# ORS 164.205(2)   ORS 659A.030   ORS 19.270(1 )
_ORS_RE = re.compile(
    r"\bORS\s+(?P<sec>\d+[A-Z]?\.\d+)"
    r"(?P<sub>(?:\s*\(\s*[0-9a-zA-Z]+\s*\))*)"
)
# ORCP 21 A(8)   ORCP 71 B   ORCP 71B(1 )(a)   ORAP 5.05(2)(d)(ii)   UTCR 5.100
_RULE_RE = re.compile(
    r"\b(?P<set>ORCP|ORAP|UTCR)\s+(?P<num>\d+(?:\.\d+)?)"
    r"\s*(?P<letter>[A-Z])?(?![a-z])"
    r"(?P<sub>(?:\s*\(\s*[0-9a-zA-Z]+\s*\))*)"
)


def _tidy_subs(sub: str) -> str:
    return re.sub(r"\(\s*([0-9a-zA-Z]+)\s*\)", r"(\1)", sub or "").replace(" ", "")


def find_oregon_citations(full_text: str) -> list:
    """Return Authority objects for every ORS / ORCP / ORAP / UTCR citation.
    Mark anchors sit at the end of the matched cite; hits inside the printed
    TOA region are skipped by mark_document like every other detector's."""
    groups: dict[str, dict] = {}

    for m in _ORS_RE.finditer(full_text):
        long_cite = f"ORS {m.group('sec')}"
        g = groups.setdefault(("Statutes", long_cite), {"long": long_cite, "occ": []})
        g["occ"].append((m.end() - 1, m.end()))

    for m in _RULE_RE.finditer(full_text):
        rule = m.group("num") + (f" {m.group('letter')}" if m.group("letter") else "")
        long_cite = f"{m.group('set')} {rule}{_tidy_subs(m.group('sub'))}"
        g = groups.setdefault(("Rules", long_cite), {"long": long_cite, "occ": []})
        g["occ"].append((m.end() - 1, m.end()))

    return [Authority(long_cite=g["long"], short_cite=g["long"],
                      category_label=label, occurrences=g["occ"])
            for (label, _key), g in groups.items()]
