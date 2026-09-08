"""Detect Federal Rules citations eyecite cannot parse.

eyecite returns nothing for "Fed. R. Civ. P. 25(d)" / "Fed. R. Civ. Proc.
65(c)". This targeted regex recovers them (category 4, Rules). Both the "P." and
"Proc." abbreviation variants are handled, and each full rule cite (25(d) vs
65(c)) is a DISTINCT authority.
"""

from __future__ import annotations

import re

from toa.authority import Authority

# Fed. R. Civ. P. 25(d)  /  Fed. R. Civ. Proc. 65(c)  /  Fed. Rules Civ. Proc.
# 12(b)(6)  /  Fed. R. Evid. 702
# - "R." or "Rules" (the California Style Manual spells it out)
# - set: Civ / Crim / App / Evid / Bankr
# - "P." or "Proc." (Evid/Bankr often have no P.); make it optional
# - rule number with optional (a)(1) subsections
_RULE_RE = re.compile(
    r"Fed\.\s+(?:R\.|Rules)\s+(?P<set>Civ|Crim|App|Evid|Bankr)\.\s+"
    r"(?:(?:P|Proc)\.\s+)?"
    r"(?P<rule>\d+(?:\([a-z0-9]+\))*)"
)


def find_rule_citations(full_text: str) -> list:
    """Return Authority objects (category Rules, \\c 4). Grouped by the FULL
    rule cite so 25(d) and 65(c) are distinct authorities. Mark anchors sit at
    the end of the matched cite; printed-TOA-region hits are skipped by
    mark_document."""
    groups: dict[str, dict] = {}
    for m in _RULE_RE.finditer(full_text):
        long_cite = " ".join(m.group(0).split())
        # group by the normalized full cite (so P./Proc. variants of the SAME
        # rule number collapse, but different rule numbers stay distinct)
        key = re.sub(r"\s+", "", f"{m.group('set')}|{m.group('rule')}").lower()
        g = groups.setdefault(key, {"long": long_cite, "occ": []})
        g["occ"].append((m.end() - 1, m.end()))

    authorities: list[Authority] = []
    for g in groups.values():
        authorities.append(Authority(
            long_cite=g["long"],
            short_cite=g["long"],
            category_label="Rules",
            occurrences=g["occ"],
        ))
    return authorities
