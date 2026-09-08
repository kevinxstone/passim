"""Detect United States Sentencing Guidelines citations.

"USSG §2D1.1(b)(5)", "USSG 6A1.3", "U.S.S.G. § 1B1.8" -- eyecite returns nothing
for any of them, so the Fifth Circuit sample brief scored 0/3 on its SENTENCING
GUIDELINES section. Grouped by guideline section with subsections dropped (the
house convention from statute.py), and the with- and without-symbol spellings of
one section collapse together. Written in the brief's dominant "USSG §" form.

Category: Word's built-in TOA categories have no guidelines slot, so these go
to Other Authorities. Moving a group between categories is a one-click edit in
Word; inventing a custom category number is not.
"""

from __future__ import annotations

import re

from toa.authority import Authority

_USSG_RE = re.compile(
    r"\bU\.?\s?S\.?\s?S\.?\s?G\.?\s*§?\s*"
    r"(?P<sec>\d[A-Z]\d+\.\d+)"
    r"(?P<sub>(?:\([0-9a-zA-Z]+\))*)"
)


def find_guideline_citations(full_text: str) -> list:
    """Return Authority objects (Other Authorities) for every USSG section."""
    groups: dict[str, dict] = {}
    for m in _USSG_RE.finditer(full_text):
        long_cite = f"USSG §{m.group('sec')}"
        g = groups.setdefault(long_cite, {"long": long_cite, "occ": []})
        g["occ"].append((m.end() - 1, m.end()))
    return [Authority(long_cite=g["long"], short_cite=g["long"],
                      category_label="Other Authorities", occurrences=g["occ"])
            for g in groups.values()]
