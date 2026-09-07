"""Map an eyecite citation object to a Word TOA category label.

Word's built-in TOA categories are addressed by number in the TA \\c switch and
the TOA \\c switch. We use the standard Word ordering:

    1 Cases           2 Statutes                3 Other Authorities
    4 Rules           6 Regulations             7 Constitutional Provisions

(5 = "Treatises" in Word's default set; unused here.) Authority.category_num
derives the number from the label via CATEGORY_NUMBERS.

eyecite never emits a citation object for constitutional provisions or
federal rules (see constitution.py / rules.py), so a FullLawCitation is either
a regulation (C.F.R.) or a statute.
"""

from __future__ import annotations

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

_CASE_TYPES = (
    FullCaseCitation,
    ShortCaseCitation,
    SupraCitation,
    IdCitation,
    ReferenceCitation,
)


def classify(citation) -> str:
    """Return the category label for an eyecite citation."""
    if isinstance(citation, _CASE_TYPES):
        return "Cases"
    if isinstance(citation, FullLawCitation):
        reporter = ((citation.groups or {}).get("reporter") or "").upper()
        raw = citation.matched_text().upper()
        if "C.F.R" in reporter or "C.F.R" in raw:
            return "Regulations"
        return "Statutes"
    if isinstance(citation, FullJournalCitation):
        return "Other Authorities"
    return "Other Authorities"
