"""Map an eyecite citation object to a Word TOA category (label + number).

Word's built-in TOA categories are addressed by number in the TA \\c switch and
the TOA \\c switch. We use the standard Word ordering:

    1 Cases           2 Statutes                3 Other Authorities
    4 Rules           6 Regulations             7 Constitutional Provisions

(5 = "Treatises" in Word's default set; unused here.)
"""

from __future__ import annotations

import re

from eyecite.models import (
    FullCaseCitation,
    FullJournalCitation,
    FullLawCitation,
    IdCitation,
    ReferenceCitation,
    ShortCaseCitation,
    SupraCitation,
)

CATEGORY_NUMBERS = {
    "Cases": 1,
    "Statutes": 2,
    "Other Authorities": 3,
    "Rules": 4,
    "Regulations": 6,
    "Constitutional Provisions": 7,
}

# Category display order for emitting TOA fields (conventional legal ordering).
CATEGORY_ORDER = [
    "Cases",
    "Constitutional Provisions",
    "Statutes",
    "Regulations",
    "Rules",
    "Other Authorities",
]

# Fed. R. Civ. P. / Crim. P. / Evid. / App. P. and friends.
_RULE_RE = re.compile(r"\bR\.\s*(Civ|Crim|Evid|App|Bankr)", re.IGNORECASE)

_CASE_TYPES = (
    FullCaseCitation,
    ShortCaseCitation,
    SupraCitation,
    IdCitation,
    ReferenceCitation,
)


def classify(citation) -> tuple[str, int]:
    """Return (category_label, category_number) for an eyecite citation."""
    if isinstance(citation, _CASE_TYPES):
        return "Cases", CATEGORY_NUMBERS["Cases"]

    if isinstance(citation, FullLawCitation):
        reporter = ((citation.groups or {}).get("reporter") or "").upper()
        raw = citation.matched_text().upper()
        if "C.F.R" in reporter or "C.F.R" in raw:
            return "Regulations", CATEGORY_NUMBERS["Regulations"]
        if "CONST" in reporter or "CONST" in raw:
            return "Constitutional Provisions", \
                CATEGORY_NUMBERS["Constitutional Provisions"]
        if _RULE_RE.search(raw) or ("FED. R." in raw):
            return "Rules", CATEGORY_NUMBERS["Rules"]
        return "Statutes", CATEGORY_NUMBERS["Statutes"]

    if isinstance(citation, FullJournalCitation):
        return "Other Authorities", CATEGORY_NUMBERS["Other Authorities"]

    return "Other Authorities", CATEGORY_NUMBERS["Other Authorities"]
