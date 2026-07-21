"""Detect U.S.C. statute sections eyecite cannot parse.

eyecite returns an UnknownCitation for letter-suffixed sections such as
"8 U.S.C. § 1229a(b)(4)(A)" -- the trailing letter on the section number breaks
its law-citation parser -- so those authorities silently vanish (and § 1229a is
NOT the same authority as § 1229). This targeted regex recovers them; it is
scoped ONLY to letter-suffixed sections (plain numeric sections like § 1357 are
parsed correctly by eyecite, so we never touch them and cannot double-count).
"""

from __future__ import annotations

import re

from toa.model import Authority

# N U.S.C. § SECTION where SECTION ends in a letter (1229a, 1252a, ...),
# tolerating a single line-wrap after the section sign.
_STATUTE_SUFFIX_RE = re.compile(
    r"(\d+)\s+U\.S\.C\.\s+§\s*\n?\s*(\d+[a-z])\b"
)


def find_statute_supplements(full_text: str) -> list:
    """Return Authority objects (category Statutes, \\c 2) for letter-suffixed
    U.S.C. sections eyecite missed. Grouped by full section string, so § 1229a
    and § 1229 are DISTINCT authorities. Mark anchors sit at the section end;
    printed-TOA-region hits are skipped later by mark_document, as usual."""
    spans: dict[str, list] = {}
    long_cites: dict[str, str] = {}
    for m in _STATUTE_SUFFIX_RE.finditer(full_text):
        title, section = m.group(1), m.group(2)
        long_cite = f"{title} U.S.C. § {section}"
        spans.setdefault(long_cite, []).append((m.end() - 1, m.end()))
        long_cites[long_cite] = long_cite

    authorities: list[Authority] = []
    for long_cite, occ in spans.items():
        authorities.append(Authority(
            long_cite=long_cite,
            short_cite=long_cite,
            category_label="Statutes",
            category_num=2,
            occurrences=occ,
        ))
    return authorities
