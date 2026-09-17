"""Detect Oregon citations that eyecite cannot parse.

Oregon cites statutes as bare ORS numbers with no section symbol and no
title/section split -- "ORS 164.205(2)", "ORS 659A.030" -- and its rules the
same way: "ORCP 21 A(8)" (Rules of Civil Procedure), "ORAP 5.05(2)(a)" (Rules of
Appellate Procedure), "UTCR 5.100" (Uniform Trial Court Rules). eyecite is
reporter-driven and returns nothing for any of them, so both official OJD
sample briefs scored 100% on cases and 0% on statutes and rules
(input/README.md, "Oregon").

A scan of 1,602 Oregon appellate opinions (outreach/oregon-opinions, L28)
turned up four more families with the same problem, in one opinion out of
every seven or eight:

  OEC 403, OEC 803(18a)(b)      Oregon Evidence Code
  OAR 660-004-0040(7)           Oregon Administrative Rules
  Or Laws 2017, ch 529, § 26    session laws
  Or Const, Art I, § 9          the constitution, and in prose the far more
  Article I, section 9          common "Article I, section 9[, of the Oregon
                                Constitution]"
  US Const, Amend VI            the federal constitution in the same no-period
                                style (every criminal brief tables one)

Grouping follows the house conventions already used for federal material:

  ORS    by section, subsections dropped -- "ORS 164.205" for 164.205(2) --
         exactly as statute.py treats "§ 1229a(b)(4)(A)". Category Statutes.
  ORCP / ORAP / UTCR / OEC
         by the FULL cite including subsections, as rules.py does, because
         the printed tables list "ORCP 21 A(8)" and "OEC 803(18a)(b)" as the
         entry. Category Rules. (OEC is codified in ORS chapter 40 but is
         cited, tabled and argued as a rule of evidence; Word's Rules bucket
         is where an Oregon reader looks for it.)
  OAR    by rule number, subsections dropped -- "OAR 660-004-0040" for
         660-004-0040(7) -- as statute.py groups C.F.R. by section. Category
         Regulations.
  Or Laws
         by year, chapter and section, since each section of a session law
         is a distinct enactment; a chapter cited with no section is its own
         row. "Oregon Laws 1989, chapter 790" is canonicalised to the Style
         Manual form "Or Laws 1989, ch 790". Category Statutes.
  Or Const
         by article and section, subsections dropped; "Art VII (Amended)" is
         a different article from "Art VII" and keeps its tag. Both spellings
         fold into the one Style Manual row "Or Const, Art I, § 9". The bare
         prose form ("Article I, section 9" with no "of the Oregon
         Constitution") is claimed only when the document names the Oregon
         Constitution somewhere, because the same words could be the federal
         commerce clause in a brief that never mentions Oregon. Category
         Constitutional Provisions. The Bluebook spelling "Or. Const. art. I,
         § 9" is constitution.py's and stays there.
  US Const
         "US Const, Amend VI" and "US Const, Art I, § 8" as printed, one row
         per amendment or article-and-section. Category Constitutional
         Provisions. Bluebook "U.S. Const. amend. VI" stays constitution.py's.

OCR'd input puts stray spaces inside parentheses ("(1 )") and glues the
sub-rule letter to the number ("71B"); both are normalised. An OCR misread
such as "ORCP 718" for "71B" is input quality and is left alone.
"""

from __future__ import annotations

import re

from toa.authority import Authority

_SUBS = r"(?P<sub>(?:\s*\(\s*[0-9a-zA-Z]+\s*\))*)"

# ORS 164.205(2)   ORS 659A.030   ORS 19.270(1 )
_ORS_RE = re.compile(r"\bORS\s+(?P<sec>\d+[A-Z]?\.\d+)" + _SUBS)
# ORCP 21 A(8)   ORCP 71 B   ORCP 71B(1 )(a)   ORAP 5.05(2)(d)(ii)   UTCR 5.100
_RULE_RE = re.compile(
    r"\b(?P<set>ORCP|ORAP|UTCR)\s+(?P<num>\d+(?:\.\d+)?)"
    r"\s*(?P<letter>[A-Z])?(?![a-z])" + _SUBS
)
# OEC 403   OEC 404(4)   OEC 803(18a)(b)
_OEC_RE = re.compile(r"\bOEC\s+(?P<num>\d{3})(?![\d.])" + _SUBS)
# OAR 660-004-0040(7)   OAR 213-012-0010
_OAR_RE = re.compile(r"\bOAR\s+(?P<num>\d{3}-\d{3}-\d{4})" + _SUBS)
# Or Laws 2017, ch 529, § 26   Or Laws 2020, ch 14, §§ 1, 2   Oregon Laws 1989, chapter 790
_LAWS_RE = re.compile(
    r"\bOr(?:egon)?\s+Laws\s+(?P<year>\d{4}),\s*ch(?:apter)?\.?\s+(?P<ch>\d+)"
    r"(?:,?\s*(?P<secs>§§?|sections?)\s*(?P<sec>\d+[a-z]?(?:\s*[-–]\s*\d+[a-z]?)?"
    r"(?:,\s*\d+[a-z]?(?:\s*[-–]\s*\d+[a-z]?)?)*))?"
)
# Or Const, Art I, § 9   Or Const, Art VII (Amended), § 2   Or Const, Art XV, § 10(2)
_CONST_RE = re.compile(
    r"\bOr(?:egon)?\s+Const(?:itution)?,?\s+Art(?:icle)?\.?\s+(?P<art>[IVXL]+)"
    r"(?P<amended>\s*\(Amended\))?"
    r"(?:,?\s*(?:§|[Ss]ect?(?:ion)?\.?)\s*(?P<sec>\d+[a-z]?)" + _SUBS + r")?"
)
# US Const, Amend VI   US Const, Amend XIV   US Const, Art I, § 8 -- the Style
# Manual's no-period spelling of the federal constitution, which the Bluebook
# regex in constitution.py ("U.S. Const. amend. VI") never sees
_US_CONST_RE = re.compile(
    r"\bUS\s+Const,?\s+(?P<kind>Amend|Art)\.?\s+(?P<num>[IVXL]+)"
    r"(?:,?\s*(?:§|[Ss]ect?(?:ion)?\.?)\s*(?P<sec>\d+[a-z]?)" + _SUBS + r")?"
)
# Article I, section 9   Article I, section 11, of the Oregon Constitution
_CONST_PROSE_RE = re.compile(
    r"\bArticle\s+(?P<art>[IVXL]+)(?P<amended>\s*\(Amended\))?,\s+section\s+"
    r"(?P<sec>\d+[a-z]?)" + _SUBS +
    r"(?P<of>,?\s+of\s+the\s+Oregon\s+Constitution)?"
)
_NAMES_OREGON_CONST = re.compile(r"Oregon\s+Constitution|\bOr(?:egon)?\s+Const\b")


def _tidy_subs(sub: str) -> str:
    return re.sub(r"\(\s*([0-9a-zA-Z]+)\s*\)", r"(\1)", sub or "").replace(" ", "")


def _const_cite(art: str, amended: str | None, sec: str | None) -> str:
    tag = " (Amended)" if amended else ""
    return f"Or Const, Art {art}{tag}" + (f", § {sec}" if sec else "")


def find_oregon_citations(full_text: str) -> list:
    """Return Authority objects for every ORS / ORCP / ORAP / UTCR / OEC / OAR /
    Or Laws / Or Const citation. Mark anchors sit at the end of the matched
    cite; hits inside the printed TOA region are skipped by mark_document like
    every other detector's."""
    groups: dict[tuple, dict] = {}

    def add(label: str, long_cite: str, m) -> None:
        g = groups.setdefault((label, long_cite), {"long": long_cite, "occ": []})
        g["occ"].append((m.end() - 1, m.end()))

    for m in _ORS_RE.finditer(full_text):
        add("Statutes", f"ORS {m.group('sec')}", m)

    for m in _RULE_RE.finditer(full_text):
        rule = m.group("num") + (f" {m.group('letter')}" if m.group("letter") else "")
        add("Rules", f"{m.group('set')} {rule}{_tidy_subs(m.group('sub'))}", m)

    for m in _OEC_RE.finditer(full_text):
        add("Rules", f"OEC {m.group('num')}{_tidy_subs(m.group('sub'))}", m)

    for m in _OAR_RE.finditer(full_text):
        add("Regulations", f"OAR {m.group('num')}", m)

    for m in _LAWS_RE.finditer(full_text):
        cite = f"Or Laws {m.group('year')}, ch {m.group('ch')}"
        if m.group("sec"):
            sec = re.sub(r"\s*[-–]\s*", "-", m.group("sec"))
            sec = re.sub(r",\s*", ", ", sec)
            sign = "§§" if (m.group("secs").startswith("§§")
                            or m.group("secs").startswith("sections")
                            or "," in sec or "-" in sec) else "§"
            cite += f", {sign} {sec}"
        add("Statutes", cite, m)

    for m in _CONST_RE.finditer(full_text):
        add("Constitutional Provisions",
            _const_cite(m.group("art"), m.group("amended"), m.group("sec")), m)

    for m in _US_CONST_RE.finditer(full_text):
        cite = f"US Const, {m.group('kind')} {m.group('num')}"
        if m.group("sec"):
            cite += f", § {m.group('sec')}"
        add("Constitutional Provisions", cite, m)

    names_oregon = bool(_NAMES_OREGON_CONST.search(full_text))
    for m in _CONST_PROSE_RE.finditer(full_text):
        if not (m.group("of") or names_oregon):
            continue
        add("Constitutional Provisions",
            _const_cite(m.group("art"), m.group("amended"), m.group("sec")), m)

    return [Authority(long_cite=g["long"], short_cite=g["long"],
                      category_label=label, occurrences=sorted(g["occ"]))
            for (label, _key), g in groups.items()]
