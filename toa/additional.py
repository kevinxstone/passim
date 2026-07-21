"""Manual-add path for freeform authorities that no detector can find reliably.

Books, dictionaries, treatises, settlement agreements -- there is no reliable
regex for these, so the operator supplies a pipe-delimited sidecar file:

    CATEGORY | LONG_CITE | LOCATE_STRING

  CATEGORY      a category NAME ("Other Authorities", "Constitutional
                Provisions", ...) resolved to its number via CATEGORY_NUMBERS
  LONG_CITE     the exact TOA text to stamp (the \\l value)
  LOCATE_STRING a short unique substring to find in the body (the \\s value and
                the anchor used to place marks)

Blank lines and lines starting with '#' are ignored.
"""

from __future__ import annotations

from toa.classify import CATEGORY_NUMBERS
from toa.model import Authority


def _find_occurrences(full_text: str, locate: str) -> list:
    """Every (start, end) span where `locate` occurs in the body. The mark is
    anchored at the END of the match (like the other detectors)."""
    occ = []
    if not locate:
        return occ
    start = 0
    while True:
        i = full_text.find(locate, start)
        if i == -1:
            break
        end = i + len(locate)
        occ.append((end - 1, end))
        start = end
    return occ


def load_additional_authorities(path, full_text: str):
    """Parse the sidecar at `path` and return (authorities, not_found).

    Each valid line becomes an Authority. Its occurrences are the body positions
    of LOCATE_STRING (mark_document skips any inside the printed-TOA region). If
    LOCATE_STRING is absent from the body, the authority is still added (0
    marks) and its long_cite is collected in `not_found` for the audit.
    """
    authorities: list[Authority] = []
    not_found: list[str] = []
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = [p.strip() for p in line.split("|")]
            if len(parts) != 3:
                raise ValueError(
                    f"additional-authorities line must be "
                    f"'CATEGORY | LONG_CITE | LOCATE_STRING', got: {line!r}")
            category, long_cite, locate = parts
            if category not in CATEGORY_NUMBERS:
                raise ValueError(
                    f"unknown category {category!r}; valid: "
                    f"{sorted(CATEGORY_NUMBERS)}")
            occ = _find_occurrences(full_text, locate)
            if not occ:
                not_found.append(long_cite)
            authorities.append(Authority(
                long_cite=long_cite,
                short_cite=locate,
                category_label=category,
                category_num=CATEGORY_NUMBERS[category],
                occurrences=occ,
            ))
    return authorities, not_found
