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

from toa.authority import Authority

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
    for m in _STATUTE_SUFFIX_RE.finditer(full_text):
        title, section = m.group(1), m.group(2)
        long_cite = f"{title} U.S.C. § {section}"
        spans.setdefault(long_cite, []).append((m.end() - 1, m.end()))

    authorities: list[Authority] = []
    for long_cite, occ in spans.items():
        authorities.append(Authority(
            long_cite=long_cite,
            short_cite=long_cite,
            category_label="Statutes",
            occurrences=occ,
        ))
    return authorities


# --------------------------------------------------------------------------
# U.S.C. / C.F.R. written WITHOUT a section symbol (Solicitor General house
# style: "8 U.S.C. 1252(b)(4)(B)", "8 U.S.C. 1101 et seq.", "8 C.F.R. 1003.1(b)")
# --------------------------------------------------------------------------
# eyecite's law parser keys on the symbol, so a whole SG brief scores zero on
# statutes. Grouped by title + section with subsections dropped, the same
# convention find_statute_supplements uses for "§ 1229a(b)(4)(A)". The long
# cite keeps the document's own symbol-less form; model.build_authorities folds
# a row into an eyecite "8 U.S.C. § 1252" row when both forms occur.
_BARE_LAW_RE = re.compile(
    r"\b(?P<title>\d+)\s+(?P<code>U\.S\.C\.|C\.F\.R\.)\s+(?!§)"
    r"(?P<sec>\d+[a-z]?(?:\.\d+)?)"
    r"(?P<sub>(?:\([0-9a-zA-Z]+\))*)"
    r"(?P<etseq>\s+et\s+seq\.)?"
)


def find_bare_law_citations(full_text: str) -> list:
    """Return Authority objects for symbol-less U.S.C. (Statutes) and C.F.R.
    (Regulations) citations, grouped by title + section."""
    groups: dict[tuple, dict] = {}
    for m in _BARE_LAW_RE.finditer(full_text):
        label = "Regulations" if m.group("code") == "C.F.R." else "Statutes"
        long_cite = f"{m.group('title')} {m.group('code')} {m.group('sec')}"
        key = (label, long_cite)
        g = groups.setdefault(key, {"long": long_cite, "occ": []})
        g["occ"].append((m.end() - 1, m.end()))
    return [Authority(long_cite=g["long"], short_cite=g["long"],
                      category_label=label, occurrences=g["occ"])
            for (label, _k), g in groups.items()]
