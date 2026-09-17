"""How often does the reviewer make a claim that is not true?

A review is only worth sending to someone if its findings hold up. These tests
verify findings by a DIFFERENT method from the one that produced them: each
finding is checked by searching the raw text for the citation, rather than by
the key-matching the reviewer uses. When the two methods disagree, the finding
is wrong.

Two failure modes, and they are not equally bad:

  a FALSE MISSING says "you left this out of your table" when the row is
  sitting there. It sends someone to fix nothing, and it is the finding most
  likely to be believed, since it is the headline number.
  a FALSE UNCITED says "this row is never cited" when the brief does cite it.
  Acting on it would delete a row that belongs.

The ceilings below are what the corpus currently achieves. They are upper
bounds, not targets: a change that raises one is a regression even if every
other test passes.
"""
import re
import sys
import warnings
from pathlib import Path

import pytest
from docx import Document

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from toa.extract import extract_runs, find_toa_region     # noqa: E402
from toa.model import build_authorities                   # noqa: E402
from toa.review import citation_keys, review               # noqa: E402

# An independent reader of citation-shaped text. Deliberately NOT
# review.citation_keys: verifying a finding with the code that produced it
# proves nothing.
_REP = re.compile(r"\b(\d{1,4})\s+((?:[A-Z][A-Za-z0-9.'’&]*|\d(?:d|th|st|nd)\.?|&)"
                  r"(?:\s+(?:[A-Z][A-Za-z0-9.'’&]*|\d(?:d|th|st|nd)\.?|&)){0,3}?)"
                  r"\s+(\d{1,5})\b")
_WL = re.compile(r"\b(\d{4})\s+WL\s+(\d+)\b")
_LAW = re.compile(r"\b(\d+)\s+(U\.S\.C\.|C\.F\.R\.)\s*§*\s*(\d+[A-Za-z]?(?:\.\d+)?)", re.I)
# State statutes and rules. The checker was blind to these, so a whole class of
# false finding -- every ORS citation in an Oregon brief -- was invisible to
# the measurement while the number read zero (L27).
_CODE = re.compile(r"\b(ORS|ORCP|ORAP|UTCR|OEC|RCW|NRS|CRS)\s*(\d+(?:\.\d+)*)", re.I)


def _sigs(text: str) -> set:
    t = " ".join(text.replace("’", "'").split())
    out = set()
    for m in _REP.finditer(t):
        out.add(("c", m.group(1), re.sub(r"[^a-z0-9]", "", m.group(2).lower()),
                 m.group(3)))
    for m in _WL.finditer(t):
        out.add(("w", m.group(1), m.group(2)))
    for m in _LAW.finditer(t):
        out.add(("l", m.group(1), m.group(2).upper().replace(" ", ""),
                 m.group(3).lower()))
    for m in _CODE.finditer(t):
        out.add(("s", m.group(1).upper(), m.group(2)))
    return out


def _load(stem: str):
    p = ROOT / "input" / stem
    if (p.with_suffix(".docx")).exists():
        text, _ = extract_runs(Document(str(p.with_suffix(".docx"))))
    else:
        text = p.with_suffix(".txt").read_text()
    region = find_toa_region(text)
    rv = review(text, build_authorities(text, toa_region=region).authorities, region)
    return text, region, rv


def _false(stem):
    text, region, rv = _load(stem)
    if not rv.has_table:
        return None
    table = _sigs(text[region.start:region.end])
    body = _sigs(text[region.body_start:])
    return {
        "missing": len(rv.missing),
        "false_missing": [f.cite for f in rv.missing if _sigs(f.cite) & table],
        "uncited": len(rv.uncited),
        "false_uncited": [f.cite for f in rv.uncited if _sigs(f.cite) & body],
    }


# Word documents are what the tool is aimed at, and what a firm actually has.
WORD_DOCS = ["mjma-response", "kent-sample"]
# PDF text extractions: line breaks land inside citations, page furniture
# interleaves, and some citations simply do not survive. Held to a looser
# standard, deliberately and visibly.
PDF_DOCS = ["or-coa-knox", "clear-reply", "sg-urias", "dor-pcun-opp",
            "brief", "ca-kuciemba", "ca5-criminal",
            # ten Oregon Court of Appeals briefs (L28): the printed tables
            # carry OEC, OAR, Or Laws, Or Const and US Const rows, which the
            # checker could not key at all before the same change
            "or-coa-williams", "or-coa-baez", "or-coa-lyons", "or-coa-perrodin",
            "or-coa-tate", "or-coa-urban-renewal", "or-coa-barkers",
            "or-coa-1000friends", "or-coa-marsh", "or-coa-pena"]


@pytest.mark.parametrize("stem", WORD_DOCS)
def test_a_word_document_produces_no_false_findings_at_all(stem):
    """The standard for the format the tool is built for. Any regression here
    means someone is being sent to check something that is already correct."""
    r = _false(stem)
    if r is None:
        pytest.skip(f"{stem} has no printed table")
    assert r["false_missing"] == [], (
        f"{stem}: reported as missing, but present in the table: "
        f"{r['false_missing']}")
    assert r["false_uncited"] == [], (
        f"{stem}: reported as never cited, but cited in the body: "
        f"{r['false_uncited']}")


# Ceilings measured on the corpus. Upper bounds, never targets. Every one is
# zero since the second pass landed; they stay as named entries rather than a
# blanket assertion so a regression says which document broke.
PDF_CEILING = {
    "or-coa-knox": (0, 0), "clear-reply": (0, 0), "sg-urias": (0, 0),
    "dor-pcun-opp": (0, 0), "brief": (0, 0), "ca-kuciemba": (0, 0),
    "ca5-criminal": (0, 0),
    "or-coa-williams": (0, 0), "or-coa-baez": (0, 0), "or-coa-lyons": (0, 0),
    "or-coa-perrodin": (0, 0), "or-coa-tate": (0, 0), "or-coa-urban-renewal": (0, 0),
    "or-coa-barkers": (0, 0), "or-coa-1000friends": (0, 0), "or-coa-marsh": (0, 0),
    "or-coa-pena": (0, 0),
}


@pytest.mark.parametrize("stem", PDF_DOCS)
def test_pdf_text_stays_within_its_measured_false_finding_ceiling(stem):
    r = _false(stem)
    if r is None:
        pytest.skip(f"{stem} has no printed table")
    max_missing, max_uncited = PDF_CEILING[stem]
    assert len(r["false_missing"]) <= max_missing, (
        f"{stem}: false 'missing' rose to {len(r['false_missing'])} "
        f"(ceiling {max_missing}): {r['false_missing']}")
    assert len(r["false_uncited"]) <= max_uncited, (
        f"{stem}: false 'never cited' rose to {len(r['false_uncited'])} "
        f"(ceiling {max_uncited}): {r['false_uncited']}")


def test_the_corpus_wide_false_finding_rate_does_not_regress():
    """One number for the whole corpus, so a change that trades one document's
    accuracy for another's cannot slip through the per-document ceilings."""
    findings = false = 0
    for stem in WORD_DOCS + PDF_DOCS:
        r = _false(stem)
        if r is None:
            continue
        findings += r["missing"] + r["uncited"]
        false += len(r["false_missing"]) + len(r["false_uncited"])
    assert findings > 90, "corpus shrank; this measurement means little now"
    assert false == 0, (
        f"{false} of {findings} findings are contradicted by the document's "
        f"own text; the corpus was clean when this was set")


# ---- the second pass must not delete true findings --------------------------

def _with_and_without_second_pass(stem):
    import toa.review as R
    text, region, _ = _load(stem)
    authorities = build_authorities(text, toa_region=region).authorities
    real = R.second_pass
    R.second_pass = lambda res, *a, **k: res
    try:
        raw = R.review(text, authorities, region)
    finally:
        R.second_pass = real
    return text, region, raw, R.review(text, authorities, region)


# The guard's own reader. Deliberately written here rather than imported: if it
# were the production matcher, it would agree with the production matcher by
# construction and confirm nothing. Tolerant in the same two ways a scan
# demands -- digits split by spaces, and letters read as digits -- because the
# corpus contains scanned filings and the guard must be able to see what a
# human sees on the page.
_OCR_CLASS = {"0": "0O", "1": "1Il", "2": "2Z", "4": "4A", "5": "5S",
              "6": "6G", "8": "8B", "B": "B8", "I": "I1l", "O": "O0",
              "S": "S5", "A": "A4"}


def _loose(token: str) -> str:
    return r"\s?".join(
        f"[{_OCR_CLASS[c]}]" if c in _OCR_CLASS else re.escape(c) for c in token)


def _text_contains(keys, haystack: str) -> bool:
    for k in keys:
        if k[0] == "wl":
            pat = rf"{_loose(k[1])}\s*WL\s*{_loose(k[2])}"
        elif k[0] == "law":
            pat = rf"{_loose(k[1])}\s+{re.escape(k[2])}\s*§*\s*{re.escape(k[3])}"
        elif k[0] == "code":
            num = r"\.?\s*".join(_loose(x) for x in k[2].split("."))
            head = (re.escape(k[1]) if k[1].isupper()
                    else r"[\s.,’']*".join(re.escape(c) for c in k[1]))
            pat = rf"{head}[\s.,§]*{num}" + (rf"\s*{_loose(k[3])}" if k[3] else "")
        elif k[0] == "rule":
            pat = rf"(?:Rules?|R\.)[^.]{{0,24}}{re.escape(k[1])}"
        elif k[0] == "sess":                      # Or Laws 2017, ch 529, § 26
            pat = (rf"Or(?:egon)?\s+Laws\s+{_loose(k[1])},?\s*ch(?:apter)?\.?\s*{_loose(k[2])}"
                   + (rf"[^;.]{{0,6}}(?:§|sec)[^0-9]{{0,8}}{_loose(k[3])}\b" if k[3] else ""))
        elif k[0] == "const" and k[1] == "or":    # Or Const, Art I, § 9 / Article I, section 9
            amended = r"\s*\(Amended\)" if k[3] else ""
            pat = (rf"(?:Or(?:egon)?\s+Const(?:itution)?,?\s+Art(?:icle)?\.?|Article)\s+{k[2]}{amended}"
                   rf",?\s*(?:§|sect?(?:ion)?\.?)\s*{_loose(k[4])}\b")
        elif k[0] == "const":                     # US Const, Amend VI / U.S. Const. amend. VI
            pat = (rf"U\.?S\.?\s+Const\.?,?\s+{k[2]}\.?\s+{k[3]}\b"
                   + (rf",?\s*(?:§|sect?(?:ion)?\.?)\s*{_loose(k[4])}\b" if k[4] else ""))
        else:
            rep = r"[\s.,'’&]*".join(re.escape(c) for c in k[2])
            pat = rf"{_loose(k[1])}\s*{rep}[\s.,'’&]*\s*{_loose(k[3])}"
        if re.search(pat, haystack, re.IGNORECASE):
            return True
    return False


@pytest.mark.parametrize("stem", WORD_DOCS + PDF_DOCS)
def test_the_second_pass_only_withdraws_findings_the_text_contradicts(stem):
    """The pass exists to drop findings the document contradicts. A verifier
    that matches too loosely deletes TRUE findings instead, silently, which is
    worse than the false ones it was built to remove -- the first version
    rendered a rule as a bare "\\b4\\b" and would have deleted every rule
    finding against any stray "4".

    Each withdrawal is re-checked here against the raw text by a reader written
    for this test, so agreement is evidence rather than tautology.
    """
    text, region, raw, final = _with_and_without_second_pass(stem)
    if not raw.has_table:
        pytest.skip(f"{stem} has no printed table")
    table = " ".join(text[region.start:region.end].split())
    body = " ".join(text[region.body_start:].split())

    for kind, before, after, haystack in (
            ("missing", raw.missing, final.missing, table),
            ("uncited", raw.uncited, final.uncited, body)):
        dropped = {f.cite for f in before} - {f.cite for f in after}
        for cite in dropped:
            assert _text_contains(citation_keys(cite), haystack), (
                f"{stem}: the second pass withdrew a {kind} finding the text "
                f"does not actually contradict: {cite!r}")


def test_the_second_pass_keeps_the_findings_that_matter():
    """The twelve authorities the MJMA brief cites and never tables are the
    reason this mode exists. Verification must not quietly remove them."""
    _, _, raw, final = _with_and_without_second_pass("mjma-response")
    kept = {f.cite for f in final.missing}
    assert len(kept) == len(raw.missing) == 12
    for name in ("Gerstein v. Pugh", "County of Riverside", "Cheng Fan Kwok",
                 "Erlich v. Glasner", "Wilson v. Webster", "8 U.S.C. § 1357"):
        assert any(name in c for c in kept), f"{name} was lost"
