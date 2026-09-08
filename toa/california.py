"""Detect California code and regulation citations, which eyecite cannot parse.

California cites its codes by name rather than title number -- "Labor Code
§ 3600", "Civ. Code § 1714", "Code Civ. Proc. § 998" -- and its regulations as
"8 CCR section 3205(c)(7)" or "Cal. Code Regs., tit. 8, § 3205". eyecite is
reporter-driven and returns nothing for any of them, so the Cal. Supreme Court
brief in input/ scored 0/8 on statutes.

The same code appears under several spellings in one brief ("Labor Code",
"Lab. Code", "Lab. Code §3600" with no space), so the code name is canonicalised
to the California Style Manual abbreviation before grouping. Grouping follows the
house convention: by section with subsections dropped ("Lab. Code § 3601" for
"§ 3601(a)"), as statute.py does; a section RANGE ("§§ 3212.86-3212.88") is one
authority kept verbatim, as eyecite treats "§§ 1221-1332".
"""

from __future__ import annotations

import re

from toa.authority import Authority

# full-or-abbreviated name -> Style Manual abbreviation
_CODES = {
    "labor": "Lab.", "lab": "Lab.",
    "civil": "Civ.", "civ": "Civ.",
    "government": "Gov.", "gov": "Gov.", "gov't": "Gov.", "govt": "Gov.",
    "penal": "Pen.", "pen": "Pen.",
    "evidence": "Evid.", "evid": "Evid.",
    "bus. & prof": "Bus. & Prof.", "business and professions": "Bus. & Prof.",
    "health & saf": "Health & Saf.", "health and safety": "Health & Saf.",
    "vehicle": "Veh.", "veh": "Veh.",
    "insurance": "Ins.", "ins": "Ins.",
    "welf. & inst": "Welf. & Inst.", "welfare and institutions": "Welf. & Inst.",
    "family": "Fam.", "fam": "Fam.",
    "probate": "Prob.", "prob": "Prob.",
    "corporations": "Corp.", "corp": "Corp.",
    "education": "Educ.", "educ": "Educ.",
    "rev. & tax": "Rev. & Tax.", "revenue and taxation": "Rev. & Tax.",
    "pub. util": "Pub. Util.", "public utilities": "Pub. Util.",
    "water": "Wat.", "wat": "Wat.",
    "unemp. ins": "Unemp. Ins.", "unemployment insurance": "Unemp. Ins.",
    "financial": "Fin.", "fin": "Fin.",
    "elections": "Elec.", "elec": "Elec.",
    "food & agr": "Food & Agr.", "food and agricultural": "Food & Agr.",
    "pub. res": "Pub. Res.", "public resources": "Pub. Res.",
    "commercial": "Com.", "com": "Com.",
}
_NAME_ALT = "|".join(sorted((re.escape(k) for k in _CODES), key=len, reverse=True))

# "Labor Code § 3600"  "Lab. Code §§ 3212.86-3212.88"  "Lab. Code §3600"
# "Code Civ. Proc. § 998" (its own name already ends in a code word)
_CODE_RE = re.compile(
    r"\b(?:(?P<name>" + _NAME_ALT + r")\.?\s+Code"
    r"|(?P<ccp>Code\s+(?:Civ\.\s+Proc\.|of\s+Civil\s+Procedure)))\s*,?\s*"
    r"(?P<sym>§§?)\s*(?P<sec>\d+(?:\.\d+)?[a-z]?)"
    r"(?P<range>\s*[-–]\s*\d+(?:\.\d+)?[a-z]?)?"
    r"(?P<sub>(?:\([0-9a-zA-Z]+\))*)",
    re.IGNORECASE,
)
# "8 CCR section 3205(c)(7)"   "Cal. Code Regs., tit. 8, § 3205"
_REG_RE = re.compile(
    r"\b(?:(?P<t1>\d+)\s+CCR|Cal\.\s*Code\s*Regs\.?,?\s*tit\.\s*(?P<t2>\d+),?)"
    r"\s*(?:§|section)\s*(?P<sec>\d+(?:\.\d+)?)"
    r"(?P<sub>(?:\([0-9a-zA-Z]+\))*)",
    re.IGNORECASE,
)


def _canon(name: str) -> str:
    key = re.sub(r"\s+", " ", name.lower().rstrip(".")).strip()
    return _CODES.get(key, name.strip())


def find_california_citations(full_text: str) -> list:
    """Return Authority objects for California codes (Statutes) and CCR /
    Cal. Code Regs. (Regulations), grouped by canonical code + section."""
    groups: dict[tuple, dict] = {}

    for m in _CODE_RE.finditer(full_text):
        # "Code Civ. Proc." already contains the code word; every other code
        # is NAME + " Code"
        code = "Code Civ. Proc." if m.group("ccp") else f"{_canon(m.group('name'))} Code"
        if m.group("range"):
            rng = re.sub(r"\s*[-–]\s*", "-", m.group("range"))
            long_cite = f"{code} §§ {m.group('sec')}{rng}"
        else:
            long_cite = f"{code} § {m.group('sec')}"
        g = groups.setdefault(("Statutes", long_cite), {"long": long_cite, "occ": []})
        g["occ"].append((m.end() - 1, m.end()))

    for m in _REG_RE.finditer(full_text):
        title = m.group("t1") or m.group("t2")
        long_cite = f"{title} CCR § {m.group('sec')}"
        g = groups.setdefault(("Regulations", long_cite), {"long": long_cite, "occ": []})
        g["occ"].append((m.end() - 1, m.end()))

    return [Authority(long_cite=g["long"], short_cite=g["long"],
                      category_label=label, occurrences=g["occ"])
            for (label, _k), g in groups.items()]
