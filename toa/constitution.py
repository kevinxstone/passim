"""Detect constitutional-provision citations eyecite cannot parse.

eyecite is reporter-based and returns nothing for "U.S. Const. amend. V" or
"Or. Const. art. I, § 9". This targeted regex recovers them (category 7,
Constitutional Provisions), mirroring the docket/statute supplement detectors.
"""

from __future__ import annotations

import re

from toa.authority import Authority

# U.S. Const. amend. V  /  U.S. Const. amend V.  /  Or. Const. art. I, § 9
# - jurisdiction: "U.S.", a 2-5 letter state abbrev ("Or.", "Cal.", "Wash."),
#   or a two-initial one ("N.Y.", "N.J.")
# - "amend"/"art" with an OPTIONAL period (CLEAR prints "amend V" no dot)
# - a roman numeral, optional ", § N" subsection
_CONST_RE = re.compile(
    r"(?P<juris>U\.S\.|[A-Z]\.[A-Z]\.|[A-Z][a-z]{1,4}\.)\s+Const\.\s+"
    r"(?P<kind>amend|art)\.?\s+"
    r"(?P<num>[IVXLCDM]+)"
    r"(?P<sec>,?\s*§\s*\d+)?"
)


def _key(m) -> str:
    """Group key: jurisdiction + kind + numeral (+ section), normalized."""
    juris = m.group("juris")
    kind = m.group("kind")
    num = m.group("num")
    sec = re.sub(r"\s+", "", m.group("sec") or "")
    return f"{juris}|{kind}|{num}|{sec}".lower()


def find_constitutional_citations(full_text: str) -> list:
    """Return Authority objects (category Constitutional Provisions, \\c 7) for
    constitutional citations. Grouped by provision. Mark anchors sit at the end
    of the matched cite; printed-TOA-region hits are skipped by mark_document."""
    groups: dict[str, dict] = {}
    for m in _CONST_RE.finditer(full_text):
        k = _key(m)
        long_cite = " ".join(m.group(0).split())
        # a clean short cite: "U.S. Const. amend. V" (canonical dots)
        kind = m.group("kind")
        sec = re.sub(r"\s+", " ", (m.group("sec") or "")).strip()
        short_cite = (f"{m.group('juris')} Const. {kind}. {m.group('num')}"
                      + (f" {sec}" if sec else ""))
        g = groups.setdefault(k, {"long": long_cite, "short": short_cite,
                                  "occ": []})
        g["occ"].append((m.end() - 1, m.end()))

    authorities: list[Authority] = []
    for g in groups.values():
        authorities.append(Authority(
            long_cite=g["long"],
            short_cite=g["short"],
            category_label="Constitutional Provisions",
            occurrences=g["occ"],
        ))
    return authorities
