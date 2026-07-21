"""Unit tests for the TOA auto-marking package."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from eyecite import get_citations, resolve_citations

# make the repo root importable when pytest is run from anywhere
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from toa.classify import CATEGORY_NUMBERS, classify  # noqa: E402
from toa.docket import find_docket_citations  # noqa: E402
from toa.extract import find_run_at  # noqa: E402
from toa.inject import find_toa_region  # noqa: E402
from toa.model import (  # noqa: E402
    build_authorities,
    extend_party_name,
    format_long_cite,
)


def test_identical_long_cite_across_full_id_short_cluster():
    """The #1 correctness rule: every occurrence of an authority (full + id +
    short) must carry the SAME \\l long-cite string so Word groups one TOA row.

    An Authority stores exactly one `long_cite` and a list of occurrence spans,
    so all its occurrences share that string by construction; here we assert the
    cluster collapsed a full + id + short into one row with one long_cite.
    """
    text = (
        "The Court addressed this in Arizona v. United States, 567 U.S. 387, "
        "408 (2012). Id. at 410. Later, 567 U.S. at 415 clarified the point."
    )
    authorities, cites, resolved, merges, _excl = build_authorities(text)

    # find the Arizona cluster
    arizona = [a for a in authorities if "Arizona v. United States" in a.long_cite]
    assert len(arizona) == 1, "expected exactly one Arizona authority row"
    auth = arizona[0]

    # full + id + short => at least 3 occurrences resolved into this ONE row,
    # all sharing the single long_cite stored on the Authority
    assert len(auth.occurrences) >= 3
    assert isinstance(auth.long_cite, str) and auth.long_cite


def test_case_long_cite_is_verbatim_full_span():
    """Case long_cite is the whitespace-normalized verbatim full_span text
    (carries court + year), NOT the reconstructed-from-metadata form; and every
    occurrence of the authority shares that identical \\l string."""
    text = (
        "As held in Alliance for the Wild Rockies v. Cottrell, 632 F.3d 1127 "
        "(9th Cir. 2011), the standard is clear. See id. at 1131."
    )
    authorities, cites, resolved, merges, _excl = build_authorities(text)

    rows = [a for a in authorities if "Cottrell" in a.long_cite]
    assert len(rows) == 1
    auth = rows[0]

    # the verbatim source text includes the court + full year parenthetical
    assert "632 F.3d 1127 (9th Cir. 2011)" in auth.long_cite
    # eyecite's own reconstruction drops the court -> the two differ
    anchor = next(
        (getattr(r, "citation", None) or occ[0])
        for r, occ in resolved.items()
        if "1127" in (getattr(r, "citation", None) or occ[0]).matched_text()
    )
    assert auth.long_cite != format_long_cite(anchor)
    assert "(9th Cir. 2011)" not in format_long_cite(anchor)

    # full + id resolved into one row => one shared long_cite
    assert len(auth.occurrences) >= 2


def test_classify_category_mapping():
    def kind(text):
        c = get_citations(text)[0]
        return classify(c)

    # case
    assert kind("Arizona v. United States, 567 U.S. 387 (2012)") == \
        ("Cases", CATEGORY_NUMBERS["Cases"])
    # statute
    assert kind("8 U.S.C. § 1357(a)(2)") == \
        ("Statutes", CATEGORY_NUMBERS["Statutes"])
    # regulation
    assert kind("8 C.F.R. § 287.8(c)(2)(i)") == \
        ("Regulations", CATEGORY_NUMBERS["Regulations"])

    # category numbers follow Word's standard slots
    assert CATEGORY_NUMBERS["Cases"] == 1
    assert CATEGORY_NUMBERS["Regulations"] == 6
    assert CATEGORY_NUMBERS["Constitutional Provisions"] == 7


def test_find_toa_region_returns_span():
    text = (
        "CAPTION STUFF\n"
        "TABLE OF CONTENTS\n"
        "INTRODUCTION .... 1\n"          # first INTRODUCTION = TOC line
        "TABLE OF AUTHORITIES\n"
        "Arizona v. United States, 567 U.S. 387 ... 3\n"
        "INTRODUCTION\n"                 # second INTRODUCTION = body heading
        "In the District of Oregon ..."
    )
    region = find_toa_region(text)
    assert region is not None
    start, end = region
    # region starts at the TOA heading, ends at the body INTRODUCTION
    assert text[start:].lower().startswith("table of authorities")
    assert text.lower().find("introduction", start) == end
    # the TOC INTRODUCTION (before the heading) is NOT the end anchor
    assert end > start

    assert find_toa_region("no headings at all here") is None


def test_find_run_at_boundary():
    # three runs laid end-to-end: [0,5) [5,10) [10,15)
    run_index = [
        {"start": 0, "end": 5, "para": None, "run": "A", "text": "aaaaa"},
        {"start": 5, "end": 10, "para": None, "run": "B", "text": "bbbbb"},
        {"start": 10, "end": 15, "para": None, "run": "C", "text": "ccccc"},
    ]
    # start is inclusive
    assert find_run_at(run_index, 0)["run"] == "A"
    assert find_run_at(run_index, 4)["run"] == "A"
    # end is exclusive -> offset 5 belongs to the NEXT run, not "A"
    assert find_run_at(run_index, 5)["run"] == "B"
    assert find_run_at(run_index, 9)["run"] == "B"
    assert find_run_at(run_index, 10)["run"] == "C"
    assert find_run_at(run_index, 14)["run"] == "C"
    # past the end -> None
    assert find_run_at(run_index, 15) is None
    assert find_run_at(run_index, -1) is None


DOCKET_STRING_CITE = (
    "Courts in this district have found probable cause lacking. See Pichardo "
    "Medina v. Hermosillo, 3:25-cv-02233-MC, Dkt. 15 at 3 (D. Or. 2025); "
    "M-E-G-G- v. Hermosillo, 3:25-cv-2160-AB, Dkt 9 at 2-4 (D. Or. 2025); "
    "M-L-G-G-, et al. v. Wamsley, 6:25-cv-02012-AA, Dkt. 31 at 2-4 (D. Or. 2025); "
    "A-B-D- et al. v. Wamsley, 6:25-cv-02014-AA, Dkt. 19 at 2-3 (D. Or. 2025); "
    "L-A-R-A- v. Wamsley, 3:25-cv-01994-AB, Dkt. 1 at 10-12 (D. Or. 2025); "
    "L.A.E. v. Wamsley, 3:25-cv-01975-AN, Dkt. 18 at 2 (D. Or. 2025)."
)


def test_docket_detector_captures_all_six():
    """The six companion cases cited only by docket number (invisible to
    eyecite) are detected, grouped by docket, and categorized as Cases."""
    auths, _excluded = find_docket_citations(DOCKET_STRING_CITE)
    dockets = {a.long_cite.split("(")[0] for a in auths}
    # each expected docket number appears in some long_cite
    expected = [
        "3:25-cv-02233-MC", "3:25-cv-2160-AB", "6:25-cv-02012-AA",
        "6:25-cv-02014-AA", "3:25-cv-01994-AB", "3:25-cv-01975-AN",
    ]
    for docket in expected:
        assert any(docket in lc for lc in dockets), f"missing {docket}"
    # all are Cases, category 1, and carry a mark anchor span
    for a in auths:
        assert a.category_label == "Cases" and a.category_num == 1
        assert a.occurrences and all(len(s) == 2 for s in a.occurrences)
    # short cite is the first party, no "et al."
    abd = next(a for a in auths if "6:25-cv-02014-AA" in a.long_cite)
    assert abd.short_cite == "A-B-D-"
    # grouped by docket: exactly six distinct dockets here
    assert len({a.long_cite for a in auths}) == 6


def test_pincite_merge_collapses_bennett_to_lowest_page():
    """Bennett v. Spear cited at 520 U.S. 154 and again at 520 U.S. 178 (a
    pincite) collapses into ONE authority keyed on the lowest page (154)."""
    text = (
        "The zone-of-interests test governs. Bennett v. Spear, 520 U.S. 154, "
        "162 (1997). The Court elaborated in Bennett v. Spear, 520 U.S. 178 "
        "(1997), on the standard."
    )
    authorities, cites, resolved, merges, _excl = build_authorities(text)
    bennett = [a for a in authorities if "Bennett v. Spear" in a.long_cite]
    assert len(bennett) == 1, "the pincite pair must collapse to one row"
    assert "520 U.S. 154" in bennett[0].long_cite
    assert "520 U.S. 178" not in bennett[0].long_cite.split("154")[0]
    # occurrences from both cites folded in
    assert len(bennett[0].occurrences) >= 2
    # merge recorded, dropping page 178 (labels are strings)
    assert any("178" in dropped for _kept, dropped in merges)

    # conservative: same volume+reporter, DIFFERENT party must NOT merge
    text2 = (
        "See Alpha v. Beta, 500 U.S. 100 (1990). But see Gamma v. Delta, "
        "500 U.S. 200 (1990)."
    )
    a2, _c, _r, _m, _e = build_authorities(text2)
    us_cases = [a for a in a2 if "500 U.S." in a.long_cite]
    assert len(us_cases) == 2, "different parties same reporter must not merge"


def test_dropped_prefixes_are_recovered_not_flagged():
    """Party prefixes eyecite drops at lowercase connectors are recovered by
    backward-extension, so the long_cite is complete and NOT flagged. A
    correctly-captured cite (Arizona v. United States) is likewise unflagged."""
    text = (
        "The standard appears in Ctr. for Food Safety v. Vilsack, 636 F.3d "
        "1166 (9th Cir. 2011), and in Valle del Sol Inc. v. Whiting, 732 F.3d "
        "1006 (9th Cir. 2013), and in United States ex rel. Accardi v. "
        "Shaughnessy, 347 U.S. 260 (1954). By contrast, Arizona v. United "
        "States, 567 U.S. 387 (2012), is captured cleanly."
    )
    authorities, cites, resolved, merges, _excl = build_authorities(text)

    def row(needle):
        return next(x for x in authorities if needle in x.long_cite)

    # full names recovered
    assert row("Food Safety").long_cite.startswith("Ctr. for Food Safety")
    assert row("Sol Inc.").long_cite.startswith("Valle del Sol Inc.")
    assert row("Accardi").long_cite.startswith("United States ex rel. Accardi")
    assert row("Arizona v. United States").long_cite.startswith(
        "Arizona v. United States")

    # none of them flagged as truncated any more
    for needle in ("Food Safety", "Sol Inc.", "Accardi", "Arizona v. United"):
        assert not row(needle).truncated


def test_extend_party_name_recovers_and_does_not_overextend():
    """extend_party_name walks left over dropped connectors to recover the full
    party name, but stops at citation signals like 'See '."""
    # eyecite would start full_span at "the Wild Rockies"; recover the prefix
    text = "as noted in Alliance for the Wild Rockies v. Cottrell, 632 F.3d 1127"
    span_start = text.index("the Wild Rockies")
    new_start = extend_party_name(text, span_start)
    assert text[new_start:].startswith("Alliance for the Wild Rockies")

    # a name introduced by "See " must NOT pull "See" into the party
    text2 = "See Arizona v. United States, 567 U.S. 387 (2012)."
    span2 = text2.index("Arizona")
    new2 = extend_party_name(text2, span2)
    assert new2 == span2  # unchanged -> not over-extended
    assert not text2[new2:].startswith("See")

    # already-complete name preceded by a lowercase non-connector: no change
    text3 = "discussed in Bennett v. Spear, 520 U.S. 154 (1997)"
    span3 = text3.index("Bennett")
    assert extend_party_name(text3, span3) == span3


def test_crossrun_span_is_marked_at_end_run():
    """A citation whose span straddles two runs/paragraphs (reflow blank-line
    split) is marked at the END run rather than skipped."""
    from types import SimpleNamespace

    from docx import Document
    from toa.extract import extract_runs
    from toa.inject import mark_document

    doc = Document()
    doc.add_paragraph("The court relied on United Farm Workers v. Noem, 785 F. Supp.")
    doc.add_paragraph("3d 672 (E.D. Cal. 2025), for this proposition.")
    full_text, run_index = extract_runs(doc)

    # a synthetic authority whose span starts in para 1 and ends in para 2
    start = full_text.index("785 F. Supp.")
    end = full_text.index("3d 672") + len("3d 672")
    assert "\n" in full_text[start:end]  # genuinely cross-run
    auth = SimpleNamespace(
        long_cite="United Farm Workers v. Noem, 785 F. Supp. 3d 672 (E.D. Cal. 2025)",
        short_cite="United Farm Workers",
        category_num=1,
        category_label="Cases",
        occurrences=[(start, end)],
    )

    audit = mark_document(doc, [auth], run_index, None, full_text)
    assert audit["marked_crossrun"] == 1
    assert audit["skipped_unmappable"] == 0

    import re
    xml = doc.part.element.xml
    marks = re.findall(r'w:instr="([^"]*TA[^"]*)"', xml)
    assert any("United Farm Workers" in m for m in marks)


def test_declaration_docket_excluded_only_under_flag():
    """A docket cited only via 'Declaration/filed at' is dropped under the flag
    but retained without it; a companion (string-cite) docket is always kept."""
    text = (
        "Her declaration is filed at Clear Clinic, Inc, et al v. Noem, "
        "6:25-cv-01906-AA, Dkt. 78 (D. Or. 2025) and describes the pattern. "
        "See also A-B-D- et al. v. Wamsley, 6:25-cv-02014-AA, Dkt. 19 at 2-3 "
        "(D. Or. 2025)."
    )
    # without the flag: both dockets present
    kept, excluded = find_docket_citations(text, exclude_declaration=False)
    kept_cites = " ".join(a.long_cite for a in kept)
    assert "6:25-cv-01906-AA" in kept_cites   # Clear Clinic retained
    assert "6:25-cv-02014-AA" in kept_cites   # companion retained
    assert excluded == []

    # with the flag: Clear Clinic dropped, companion retained
    kept2, excluded2 = find_docket_citations(text, exclude_declaration=True)
    kept2_cites = " ".join(a.long_cite for a in kept2)
    assert "6:25-cv-01906-AA" not in kept2_cites
    assert "6:25-cv-02014-AA" in kept2_cites
    assert any("6:25-cv-01906-AA" in c for c in excluded2)


def test_docket_capture_handles_no_prefix_and_et_al_periods():
    """Fix 1: docket capture must handle a 'No.' prefix, 'et. al'/'et. al.'
    (period after 'et'), and 1-3 letter judge suffixes (e.g. -IM)."""
    text = (
        "Courts agree. See J.Y.L.C. v. Bostock, No. 3:25-cv-02083-AB (D.Or. "
        "Nov. 12, 2025); Oregon v. Trump, No. 3:25-cv-01756-IM (D.Or. Nov. 7, "
        "2025); A-B-D- et. al v. Hermosillo et. al., 6:25-cv-02014-AA, ECF 25 "
        "(D.Or., Dec. 5, 2025)."
    )
    auths, _excl = find_docket_citations(text)
    cites = " ".join(a.long_cite for a in auths)
    assert "3:25-cv-02083-AB" in cites   # No. prefix
    assert "3:25-cv-01756-IM" in cites   # No. prefix + -IM suffix
    assert "6:25-cv-02014-AA" in cites   # et. al periods + ECF middle
    abd = next(a for a in auths if "6:25-cv-02014-AA" in a.long_cite)
    assert "Hermosillo" in abd.long_cite


def test_parallel_reporter_case_merges_to_one_row():
    """Fix 2: a case with parallel reporters (U.S. / S. Ct. / L. Ed. 2d) merges
    into ONE authority; a different-party same-volume case does NOT merge."""
    text = (
        "The Court held in Morrissey v. Brewer, 408 U.S. 471, 481, 92 S. Ct. "
        "2593, 2600, 33 L. Ed. 2d 484 (1972), that due process applies. Later "
        "cited as Morrissey v. Brewer, 408 U.S. 471 (1972) again."
    )
    authorities, _c, _r, merges, _e = build_authorities(text)
    morrissey = [a for a in authorities if "Morrissey" in a.long_cite]
    assert len(morrissey) == 1, "parallel-reporter rows must collapse to one"
    assert "92 S. Ct. 2593" in morrissey[0].long_cite  # kept the fullest form
    assert merges, "the parallel merge must be recorded"

    # different party sharing a volume must stay separate
    text2 = "See Alpha v. Beta, 408 U.S. 1 (1972). And Gamma v. Delta, 408 U.S. 9 (1972)."
    a2, _c2, _r2, _m2, _e2 = build_authorities(text2)
    assert len([a for a in a2 if "408 U.S." in a.long_cite]) == 2


def test_letter_suffix_statute_is_distinct_from_base_section():
    """Fix 4: 8 U.S.C. § 1229a (eyecite returns UnknownCitation) is recovered as
    its OWN authority, distinct from § 1229."""
    from toa.statute import find_statute_supplements

    text = "Removal proceedings under 8 U.S.C. § 1229a(b)(4)(A) differ from 8 U.S.C. § 1229(b)(1)."
    supps = find_statute_supplements(text)
    supp_cites = {a.long_cite for a in supps}
    assert "8 U.S.C. § 1229a" in supp_cites
    assert all(a.category_label == "Statutes" for a in supps)

    # end-to-end: both sections present as distinct authorities
    authorities, _c, _r, _m, _e = build_authorities(text)
    lc = {a.long_cite for a in authorities}
    assert "8 U.S.C. § 1229a" in lc
    assert "8 U.S.C. § 1229" in lc


def test_no_empty_category_headings_and_rules_emitted_when_present():
    """Fix 3: inject emits a category section only when authorities exist for it
    (no empty Constitutional/Rules headings when none parse), but DOES emit a
    Rules section when a Rules authority is present."""
    from docx import Document
    from toa.extract import extract_runs
    from toa.inject import mark_document
    from toa.model import Authority

    doc = Document()
    doc.add_paragraph("Table of Authorities")
    doc.add_paragraph("Old TOA body line")
    doc.add_paragraph("INTRODUCTION")
    doc.add_paragraph("Body cites Fed. R. Civ. P. 65(c) here.")
    full_text, run_index = extract_runs(doc)
    rule_auth = Authority("Fed. R. Civ. P. 65(c)", "Fed. R. Civ. P. 65(c)",
                          "Rules", 4, occurrences=[])
    audit = mark_document(doc, [rule_auth], run_index, None, full_text)
    assert "Rules" in audit["toa_categories"]
    assert "Constitutional Provisions" not in audit["toa_categories"]


def test_constitution_detector():
    """Fix A: constitutional citations eyecite misses are recovered (\\c 7),
    tolerating 'amend V' (no dot after amend) and grouping by provision."""
    from toa.constitution import find_constitutional_citations

    text = ("Due process. U.S. Const. amend V. And again U.S. Const. amend V. "
            "Also Or. Const. art. I, § 9 protects searches.")
    auths = find_constitutional_citations(text)
    cites = {a.short_cite for a in auths}
    assert any("amend. V" in c for c in cites)
    assert any("art. I" in c for c in cites)
    assert all(a.category_num == 7 for a in auths)
    # the two 'amend V' occurrences group into ONE authority
    amendV = [a for a in auths if "amend. V" in a.short_cite]
    assert len(amendV) == 1 and len(amendV[0].occurrences) == 2


def test_rules_detector_variants_and_distinct_grouping():
    """Fix B: both 'P.' and 'Proc.' abbreviations parse; distinct rule numbers
    are distinct authorities (\\c 4)."""
    from toa.rules import find_rule_citations

    text = ("Pursuant to Fed. R. Civ. P. 25(d), and posting bond under "
            "Fed. R. Civ. Proc. 65(c), and cite Fed. R. Civ. P. 25(d) again.")
    auths = find_rule_citations(text)
    cites = sorted(a.long_cite for a in auths)
    assert len(auths) == 2, "25(d) and 65(c) are distinct authorities"
    assert any("25(d)" in c for c in cites)
    assert any("65(c)" in c for c in cites)
    assert all(a.category_num == 4 for a in auths)
    # the two 25(d) references (P. variant) group into one authority
    r25 = [a for a in auths if "25(d)" in a.long_cite]
    assert len(r25) == 1 and len(r25[0].occurrences) == 2


def test_additional_authorities_loader_found_and_not_found(tmp_path):
    """Fix C: sidecar authorities are added; LOCATE_STRING found -> marks, not
    found -> 0 marks but still added and reported."""
    from toa.additional import load_additional_authorities

    body = "The court cited Ernst Fränkel, The Dual State, at length here."
    sidecar = tmp_path / "add.txt"
    sidecar.write_text(
        "Other Authorities|Ernst Fränkel, The Dual State (1941)|Fränkel\n"
        "# a comment line\n"
        "Other Authorities|Some Missing Treatise (2020)|NotInBody\n",
        encoding="utf-8")
    added, not_found = load_additional_authorities(str(sidecar), body)
    assert len(added) == 2
    frankel = next(a for a in added if "Fränkel" in a.long_cite)
    assert len(frankel.occurrences) >= 1 and frankel.category_num == 3
    missing = next(a for a in added if "Missing" in a.long_cite)
    assert missing.occurrences == []
    assert not_found == ["Some Missing Treatise (2020)"]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
