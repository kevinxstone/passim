"""Unit + integration tests for the TOA auto-marking package.

Run with `python -m pytest` from the repo root (pyproject.toml puts the root on
sys.path).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from docx import Document
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from eyecite import get_citations

from toa.additional import load_additional_authorities
from toa.authority import Authority, prefix_looks_truncated
from toa.classify import CATEGORY_NUMBERS, classify
from toa.constitution import find_constitutional_citations
from toa.docket import find_docket_citations, normalize_docket
from toa.extract import (
    commit_parts,
    compatibility_mode,
    extract_runs,
    find_run_at,
    find_toa_region,
)
from toa.fields import set_update_fields, ta_field, ta_field_complex, ta_field_simple
from toa.inject import (
    FALLBACK_HEADING,
    PLACEHOLDER,
    mark_document,
    strip_existing_ta_marks,
)
from toa.model import (
    _space_glued_reporters,
    build_authorities,
    extend_party_name,
    find_citations,
    format_long_cite,
    snap_to_toa_entry,
)
from toa.rules import find_rule_citations
from toa.statute import find_statute_supplements

ROOT = Path(__file__).resolve().parent.parent
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _ta_instrs(doc) -> list[str]:
    """Every TA field code in the document (body + footnotes + endnotes), in
    either encoding: a w:fldSimple's w:instr, or a complex field's code
    reassembled from its instrText runs begin to end (the case name is its
    own italic run, so a single instrText is only a fragment).

    Notes are included because marks stamped into a footnote are indexed by
    the body's TOA (LEARNINGS L4) and so must survive the round trip too --
    the M-J-M-A- brief carries 7 of its 148 marks there.
    """
    from toa.extract import note_parts
    roots = [doc.element.body] + [tree for _kind, _part, tree in note_parts(doc)]
    out = []
    for root in roots:
        for fs in root.iter(qn("w:fldSimple")):
            if " TA " in (fs.get(qn("w:instr")) or ""):
                out.append(fs.get(qn("w:instr")))
        stack = []
        for r in root.iter(qn("w:r")):
            fc = r.find(qn("w:fldChar"))
            kind = fc.get(qn("w:fldCharType")) if fc is not None else None
            if kind == "begin":
                stack.append([])
            if stack:
                it = r.find(qn("w:instrText"))
                if it is not None and it.text:
                    stack[-1].append(it.text)
            if kind == "end" and stack:
                parts = stack.pop()
                if stack:
                    stack[-1].extend(parts)
                elif " TA " in "".join(parts):
                    out.append("".join(parts))
    return out


def _body_texts(doc) -> list[str]:
    return [p.text for p in doc.paragraphs]


def _front_matter_doc():
    """A docx whose TOC lists the TOA (dot leaders + page), followed by the
    real TOA heading, its body lines, a section-break paragraph, and the
    body. Returns (doc, toc_lines)."""
    doc = Document()
    doc.add_paragraph("TABLE OF CONTENTS")
    toc = [
        "TABLE OF AUTHORITIES ........................ iii",
        "I. DEFENDANTS ARE WRONG ABOUT 8 U.S.C. § 1252(f) ........ 4",
        "INTRODUCTION ........................ 1",
    ]
    for line in toc:
        doc.add_paragraph(line)
    doc.add_paragraph("TABLE OF AUTHORITIES")
    doc.add_paragraph("Cases")
    doc.add_paragraph("Arizona v. United States, 567 U.S. 387 (2012) ....... 3")
    sect_p = doc.add_paragraph("Bennett v. Spear, 520 U.S. 154 (1997) ....... 5")
    sect_p._p.get_or_add_pPr().append(OxmlElement("w:sectPr"))
    doc.add_paragraph("INTRODUCTION")
    doc.add_paragraph("As held in Arizona v. United States, 567 U.S. 387 (2012), "
                      "and under 8 U.S.C. § 1252(f), the point stands. Id. at 400.")
    return doc, toc


def _add_footnotes_part(doc, footnote_text: str, ref_para):
    """Attach a footnotes.xml part (separator, continuation, one real footnote
    with `footnote_text`) and a reference to it at the end of `ref_para`."""
    xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:footnotes xmlns:w="{W_NS}">
  <w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>
  <w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>
  <w:footnote w:id="1">
    <w:p>
      <w:r><w:rPr><w:rStyle w:val="FootnoteReference"/></w:rPr><w:footnoteRef/></w:r>
      <w:r><w:t xml:space="preserve"> {footnote_text}</w:t></w:r>
    </w:p>
  </w:footnote>
</w:footnotes>"""
    part = Part(PackURI("/word/footnotes.xml"),
                "application/vnd.openxmlformats-officedocument."
                "wordprocessingml.footnotes+xml",
                xml.encode("utf-8"), doc.part.package)
    doc.part.relate_to(
        part,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes")
    r = OxmlElement("w:r")
    ref = OxmlElement("w:footnoteReference")
    ref.set(qn("w:id"), "1")
    r.append(ref)
    ref_para._p.append(r)
    return part


# --------------------------------------------------------------------------
# model / eyecite
# --------------------------------------------------------------------------
def test_identical_long_cite_across_full_id_short_cluster():
    """The #1 correctness rule: every occurrence of an authority (full + id +
    short) must carry the SAME \\l long-cite string so Word groups one TOA row."""
    text = (
        "The Court addressed this in Arizona v. United States, 567 U.S. 387, "
        "408 (2012). Id. at 410. Later, 567 U.S. at 415 clarified the point."
    )
    result = build_authorities(text)
    arizona = [a for a in result.authorities
               if "Arizona v. United States" in a.long_cite]
    assert len(arizona) == 1, "expected exactly one Arizona authority row"
    auth = arizona[0]
    assert len(auth.occurrences) >= 3
    assert len(auth.sources) == len(auth.occurrences)
    assert isinstance(auth.long_cite, str) and auth.long_cite


def test_case_long_cite_is_verbatim_full_span():
    """Case long_cite is the whitespace-normalized verbatim full_span text
    (carries court + year), NOT the reconstructed-from-metadata form."""
    text = (
        "As held in Alliance for the Wild Rockies v. Cottrell, 632 F.3d 1127 "
        "(9th Cir. 2011), the standard is clear. See id. at 1131."
    )
    result = build_authorities(text)
    rows = [a for a in result.authorities if "Cottrell" in a.long_cite]
    assert len(rows) == 1
    auth = rows[0]
    assert "632 F.3d 1127 (9th Cir. 2011)" in auth.long_cite
    anchor = next(
        (getattr(r, "citation", None) or occ[0])
        for r, occ in result.resolved.items()
        if "1127" in (getattr(r, "citation", None) or occ[0]).matched_text()
    )
    assert auth.long_cite != format_long_cite(anchor)
    assert "(9th Cir. 2011)" not in format_long_cite(anchor)
    assert len(auth.occurrences) >= 2


def test_classify_category_mapping():
    def kind(text):
        return classify(get_citations(text)[0])

    assert kind("Arizona v. United States, 567 U.S. 387 (2012)") == "Cases"
    assert kind("8 U.S.C. § 1357(a)(2)") == "Statutes"
    assert kind("8 C.F.R. § 287.8(c)(2)(i)") == "Regulations"
    # category numbers follow Word's standard slots
    assert CATEGORY_NUMBERS["Cases"] == 1
    assert CATEGORY_NUMBERS["Regulations"] == 6
    assert CATEGORY_NUMBERS["Constitutional Provisions"] == 7


def test_category_num_is_derived_from_label():
    a = Authority("Fed. R. Civ. P. 65(c)", "Fed. R. Civ. P. 65(c)", "Rules")
    assert a.category_num == 4
    a.category_label = "Cases"
    assert a.category_num == 1


def test_pincite_merge_collapses_bennett_to_lowest_page():
    """Bennett v. Spear cited at 520 U.S. 154 and again at 520 U.S. 178 (a
    pincite) collapses into ONE authority keyed on the lowest page (154)."""
    text = (
        "The zone-of-interests test governs. Bennett v. Spear, 520 U.S. 154, "
        "162 (1997). The Court elaborated in Bennett v. Spear, 520 U.S. 178 "
        "(1997), on the standard."
    )
    result = build_authorities(text)
    bennett = [a for a in result.authorities if "Bennett v. Spear" in a.long_cite]
    assert len(bennett) == 1, "the pincite pair must collapse to one row"
    assert "520 U.S. 154" in bennett[0].long_cite
    assert len(bennett[0].occurrences) >= 2
    assert any("178" in dropped for _kept, dropped in result.merges)

    # conservative: same volume+reporter, DIFFERENT party must NOT merge
    text2 = ("See Alpha v. Beta, 500 U.S. 100 (1990). But see Gamma v. Delta, "
             "500 U.S. 200 (1990).")
    us_cases = [a for a in build_authorities(text2).authorities
                if "500 U.S." in a.long_cite]
    assert len(us_cases) == 2, "different parties same reporter must not merge"


def test_audit_map_names_the_kept_row_after_merge():
    """An Id. that eyecite resolved to the DROPPED pincite row must map to the
    kept row, so the audit names the long cite actually stamped."""
    text = (
        "The test governs. Bennett v. Spear, 520 U.S. 154, 162 (1997). The "
        "Court elaborated in Bennett v. Spear, 520 U.S. 178 (1997), on the "
        "standard. Id. at 180."
    )
    result = build_authorities(text)
    occ_map = result.occurrence_map()
    ids = [c for c in result.cites if type(c).__name__ == "IdCitation"]
    assert ids, "eyecite should see the Id."
    parent = occ_map[id(ids[0])]
    assert "520 U.S. 154" in parent.long_cite
    assert parent in result.authorities


def test_dropped_prefixes_are_recovered_not_flagged():
    text = (
        "The standard appears in Ctr. for Food Safety v. Vilsack, 636 F.3d "
        "1166 (9th Cir. 2011), and in Valle del Sol Inc. v. Whiting, 732 F.3d "
        "1006 (9th Cir. 2013), and in United States ex rel. Accardi v. "
        "Shaughnessy, 347 U.S. 260 (1954). By contrast, Arizona v. United "
        "States, 567 U.S. 387 (2012), is captured cleanly."
    )
    result = build_authorities(text)

    def row(needle):
        return next(x for x in result.authorities if needle in x.long_cite)

    assert row("Food Safety").long_cite.startswith("Ctr. for Food Safety")
    assert row("Sol Inc.").long_cite.startswith("Valle del Sol Inc.")
    assert row("Accardi").long_cite.startswith("United States ex rel. Accardi")
    assert row("Arizona v. United States").long_cite.startswith(
        "Arizona v. United States")
    for needle in ("Food Safety", "Sol Inc.", "Accardi", "Arizona v. United"):
        assert not row(needle).truncated


def test_prefix_looks_truncated_heuristic():
    assert prefix_looks_truncated("the Wild Rockies v. Cottrell, 632 F.3d 1127")
    assert prefix_looks_truncated("for Food Safety v. Vilsack, 636 F.3d 1166")
    assert prefix_looks_truncated("Declaration of Emily Ryo, Clear Clinic v. Noem")
    assert not prefix_looks_truncated("Arizona v. United States, 567 U.S. 387")


def test_extend_party_name_recovers_and_does_not_overextend():
    text = "as noted in Alliance for the Wild Rockies v. Cottrell, 632 F.3d 1127"
    span_start = text.index("the Wild Rockies")
    assert text[extend_party_name(text, span_start):].startswith(
        "Alliance for the Wild Rockies")

    text2 = "See Arizona v. United States, 567 U.S. 387 (2012)."
    span2 = text2.index("Arizona")
    assert extend_party_name(text2, span2) == span2

    text3 = "discussed in Bennett v. Spear, 520 U.S. 154 (1997)"
    span3 = text3.index("Bennett")
    assert extend_party_name(text3, span3) == span3


def test_parallel_reporter_case_merges_to_one_row():
    text = (
        "The Court held in Morrissey v. Brewer, 408 U.S. 471, 481, 92 S. Ct. "
        "2593, 2600, 33 L. Ed. 2d 484 (1972), that due process applies. Later "
        "cited as Morrissey v. Brewer, 408 U.S. 471 (1972) again."
    )
    result = build_authorities(text)
    morrissey = [a for a in result.authorities if "Morrissey" in a.long_cite]
    assert len(morrissey) == 1, "parallel-reporter rows must collapse to one"
    assert "92 S. Ct. 2593" in morrissey[0].long_cite
    assert result.merges, "the parallel merge must be recorded"

    text2 = "See Alpha v. Beta, 408 U.S. 1 (1972). And Gamma v. Delta, 408 U.S. 9 (1972)."
    assert len([a for a in build_authorities(text2).authorities
                if "408 U.S." in a.long_cite]) == 2


# --------------------------------------------------------------------------
# detectors
# --------------------------------------------------------------------------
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
    auths, _excluded = find_docket_citations(DOCKET_STRING_CITE)
    expected = [
        "3:25-cv-02233-MC", "3:25-cv-2160-AB", "6:25-cv-02012-AA",
        "6:25-cv-02014-AA", "3:25-cv-01994-AB", "3:25-cv-01975-AN",
    ]
    for docket in expected:
        assert any(docket in a.long_cite for a in auths), f"missing {docket}"
    for a in auths:
        assert a.category_label == "Cases" and a.category_num == 1
        assert a.occurrences and all(len(s) == 2 for s in a.occurrences)
    abd = next(a for a in auths if "6:25-cv-02014-AA" in a.long_cite)
    assert abd.short_cite == "A-B-D-"
    assert len({a.long_cite for a in auths}) == 6


def test_declaration_docket_excluded_only_under_flag():
    text = (
        "Her declaration is filed at Clear Clinic, Inc, et al v. Noem, "
        "6:25-cv-01906-AA, Dkt. 78 (D. Or. 2025) and describes the pattern. "
        "See also A-B-D- et al. v. Wamsley, 6:25-cv-02014-AA, Dkt. 19 at 2-3 "
        "(D. Or. 2025)."
    )
    kept, excluded = find_docket_citations(text, exclude_declaration=False)
    kept_cites = " ".join(a.long_cite for a in kept)
    assert "6:25-cv-01906-AA" in kept_cites
    assert "6:25-cv-02014-AA" in kept_cites
    assert excluded == []

    kept2, excluded2 = find_docket_citations(text, exclude_declaration=True)
    kept2_cites = " ".join(a.long_cite for a in kept2)
    assert "6:25-cv-01906-AA" not in kept2_cites
    assert "6:25-cv-02014-AA" in kept2_cites
    assert any("6:25-cv-01906-AA" in c for c in excluded2)


def test_docket_capture_handles_no_prefix_and_et_al_periods():
    text = (
        "Courts agree. See J.Y.L.C. v. Bostock, No. 3:25-cv-02083-AB (D.Or. "
        "Nov. 12, 2025); Oregon v. Trump, No. 3:25-cv-01756-IM (D.Or. Nov. 7, "
        "2025); A-B-D- et. al v. Hermosillo et. al., 6:25-cv-02014-AA, ECF 25 "
        "(D.Or., Dec. 5, 2025)."
    )
    auths, _excl = find_docket_citations(text)
    cites = " ".join(a.long_cite for a in auths)
    assert "3:25-cv-02083-AB" in cites
    assert "3:25-cv-01756-IM" in cites
    assert "6:25-cv-02014-AA" in cites
    abd = next(a for a in auths if "6:25-cv-02014-AA" in a.long_cite)
    assert "Hermosillo" in abd.long_cite


def test_docket_leading_zero_variants_group_and_criminal_dockets_match():
    assert normalize_docket("No. 3:25-cv-01756-IM") == normalize_docket("3:25-cv-1756-IM")
    text = ("See Oregon v. Trump, No. 3:25-cv-01756-IM (D. Or. 2025). Later, "
            "Oregon v. Trump, No. 3:25-cv-1756-IM (D. Or. 2025). And United "
            "States v. Doe, 2:24-cr-00123-XYZ (D. Or. 2024).")
    auths, _ = find_docket_citations(text)
    oregon = [a for a in auths if "Oregon" in a.long_cite]
    assert len(oregon) == 1 and len(oregon[0].occurrences) == 2
    assert any("2:24-cr-00123-XYZ" in a.long_cite for a in auths)


def test_docket_row_merges_into_reporter_row_for_same_case():
    """A case cited by docket number in one place and by WL cite (with the
    docket, leading zero dropped) elsewhere is ONE authority; a same-caption
    case with a DIFFERENT docket stays separate."""
    text = (
        "See Oregon v. Trump, No. 3:25-cv-01756-IM, ECF 146 at 52 (D. Or. "
        "Nov. 7, 2025). Later: See Oregon v. Trump, No. 3:25-cv-1756-IM, "
        "2025 WL 3126773, at *4 (D. Or. Nov. 7, 2025). Distinct suit: "
        "Oregon v. Trump, No. 3:25-cv-09999-AB (D. Or. 2025)."
    )
    result = build_authorities(text)
    oregon = [a for a in result.authorities if "Oregon v. Trump" in a.long_cite]
    assert len(oregon) == 2
    merged = next(a for a in oregon if "WL 3126773" in a.long_cite)
    assert any(kept == merged.long_cite for kept, _d in result.merges)
    assert len(merged.occurrences) >= 2
    assert any("09999" in a.long_cite for a in oregon)


def test_letter_suffix_statute_is_distinct_from_base_section():
    text = "Removal proceedings under 8 U.S.C. § 1229a(b)(4)(A) differ from 8 U.S.C. § 1229(b)(1)."
    supps = find_statute_supplements(text)
    assert "8 U.S.C. § 1229a" in {a.long_cite for a in supps}
    assert all(a.category_label == "Statutes" for a in supps)
    lc = {a.long_cite for a in build_authorities(text).authorities}
    assert "8 U.S.C. § 1229a" in lc
    assert "8 U.S.C. § 1229" in lc


def test_constitution_detector():
    text = ("Due process. U.S. Const. amend V. And again U.S. Const. amend V. "
            "Also Or. Const. art. I, § 9 protects searches, as does "
            "N.Y. Const. art. I, § 12.")
    auths = find_constitutional_citations(text)
    cites = {a.short_cite for a in auths}
    assert any("amend. V" in c for c in cites)
    assert any("Or. Const. art. I" in c for c in cites)
    assert any("N.Y. Const. art. I" in c for c in cites)
    assert all(a.category_num == 7 for a in auths)
    amendV = [a for a in auths if "amend. V" in a.short_cite]
    assert len(amendV) == 1 and len(amendV[0].occurrences) == 2


def test_rules_detector_variants_and_distinct_grouping():
    text = ("Pursuant to Fed. R. Civ. P. 25(d), and posting bond under "
            "Fed. R. Civ. Proc. 65(c), and cite Fed. R. Civ. P. 25(d) again.")
    auths = find_rule_citations(text)
    assert len(auths) == 2, "25(d) and 65(c) are distinct authorities"
    assert any("25(d)" in a.long_cite for a in auths)
    assert any("65(c)" in a.long_cite for a in auths)
    assert all(a.category_num == 4 for a in auths)
    r25 = [a for a in auths if "25(d)" in a.long_cite]
    assert len(r25) == 1 and len(r25[0].occurrences) == 2


def test_additional_authorities_loader_found_and_not_found(tmp_path):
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


# --------------------------------------------------------------------------
# extraction
# --------------------------------------------------------------------------
def test_find_run_at_boundary():
    run_index = [
        {"start": 0, "end": 5, "run": "A", "text": "aaaaa"},
        {"start": 5, "end": 10, "run": "B", "text": "bbbbb"},
        {"start": 10, "end": 15, "run": "C", "text": "ccccc"},
    ]
    assert find_run_at(run_index, 0)["run"] == "A"
    assert find_run_at(run_index, 4)["run"] == "A"
    assert find_run_at(run_index, 5)["run"] == "B"
    assert find_run_at(run_index, 9)["run"] == "B"
    assert find_run_at(run_index, 10)["run"] == "C"
    assert find_run_at(run_index, 14)["run"] == "C"
    assert find_run_at(run_index, 15) is None
    assert find_run_at(run_index, -1) is None
    # a gap (paragraph separator) belongs to no run
    gapped = [{"start": 0, "end": 3, "run": "A", "text": "aaa"},
              {"start": 4, "end": 6, "run": "B", "text": "bb"}]
    assert find_run_at(gapped, 3) is None


def test_extract_runs_offsets_are_exact():
    doc = Document()
    p = doc.add_paragraph("alpha ")
    p.add_run("beta")
    doc.add_paragraph("gamma")
    full_text, run_index = extract_runs(doc)
    assert full_text == "alpha beta\ngamma"
    for e in run_index:
        assert full_text[e["start"]:e["end"]] == e["text"] == e["run"].text


def test_hyperlinked_citation_is_extracted_and_marked():
    """Runs nested in w:hyperlink (Westlaw/Lexis links) must reach eyecite and
    receive a TA mark like any other run."""
    doc = Document()
    p = doc.add_paragraph("See ")
    link = OxmlElement("w:hyperlink")
    r = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = "Arizona v. United States, 567 U.S. 387 (2012)"
    r.append(t)
    link.append(r)
    p._p.append(link)
    p.add_run(", which controls.")

    full_text, run_index = extract_runs(doc)
    assert "567 U.S. 387" in full_text
    result = build_authorities(full_text)
    audit = mark_document(doc, result.authorities, run_index, None, full_text)
    assert audit["marked"] + audit["marked_crossrun"] >= 1
    instrs = _ta_instrs(doc)
    assert any("Arizona" in i for i in instrs)
    # the mark landed inside the hyperlink, right after the cite
    assert link.find(qn("w:fldSimple")) is not None
    assert p.text.startswith("See Arizona v. United States, 567 U.S. 387 (2012)")


def test_deleted_tracked_changes_are_not_extracted():
    doc = Document()
    p = doc.add_paragraph("kept ")
    d = OxmlElement("w:del")
    r = OxmlElement("w:r")
    t = OxmlElement("w:delText")
    t.text = "gone"
    r.append(t)
    d.append(r)
    p._p.append(d)
    full_text, _ = extract_runs(doc)
    assert "gone" not in full_text


def test_table_cell_paragraphs_are_extracted_and_marked():
    doc = Document()
    doc.add_paragraph("Body paragraph.")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 1).text = "See Bennett v. Spear, 520 U.S. 154 (1997)."
    full_text, run_index = extract_runs(doc)
    assert "520 U.S. 154" in full_text
    result = build_authorities(full_text)
    audit = mark_document(doc, result.authorities, run_index, None, full_text)
    assert audit["marked"] == 1
    assert table.cell(0, 1)._tc.find(".//" + qn("w:fldSimple")) is not None


def test_footnote_citations_are_extracted_marked_and_saved(tmp_path):
    doc = Document()
    p = doc.add_paragraph("The body cites nothing here.")
    _add_footnotes_part(
        doc, "See Melendres v. Arpaio, 695 F.3d 990 (9th Cir. 2012).", p)

    full_text, run_index = extract_runs(doc)
    assert "695 F.3d 990" in full_text
    assert any(e["part"] == "footnotes" for e in run_index)

    result = build_authorities(full_text)
    audit = mark_document(doc, result.authorities, run_index, None, full_text)
    assert audit["marked"] == 1
    commit_parts(doc)
    out = tmp_path / "fn.docx"
    doc.save(str(out))

    # the mark survived the round trip through the opaque footnotes part
    reopened = Document(str(out))
    fn_part = next(rel.target_part for rel in reopened.part.rels.values()
                   if rel.reltype.endswith("/footnotes"))
    assert b"Melendres" in fn_part.blob and b"fldSimple" in fn_part.blob


# --------------------------------------------------------------------------
# printed-TOA region
# --------------------------------------------------------------------------
def test_find_toa_region_returns_span():
    text = (
        "CAPTION STUFF\n"
        "TABLE OF CONTENTS\n"
        "INTRODUCTION .... 1\n"          # TOC line: has leaders -> not a heading
        "TABLE OF AUTHORITIES\n"
        "Arizona v. United States, 567 U.S. 387 ... 3\n"
        "INTRODUCTION\n"                 # body heading
        "In the District of Oregon ..."
    )
    region = find_toa_region(text)
    assert region is not None
    assert text[region.start:].lower().startswith("table of authorities")
    assert text[region.end:].startswith("INTRODUCTION\nIn the")
    assert region.body_start == region.end
    # the front matter to skip starts at the TOC heading
    assert text[region.front_start:].startswith("TABLE OF CONTENTS")
    assert find_toa_region("no headings at all here") is None


def test_toc_entry_is_not_taken_for_the_toa_heading():
    """A TOC line 'TABLE OF AUTHORITIES ..... iii' precedes the real heading;
    the region must start at the REAL heading (the last candidate)."""
    text = (
        "TABLE OF CONTENTS\n"
        "TABLE OF AUTHORITIES ............ iii\n"
        "I. ARGUMENT ............ 4\n"
        "                TABLE OF AUTHORITIES\n"
        "Cases\n"
        "Bennett v. Spear, 520 U.S. 154 (1997) ....... 5\n"
        "                I. INTRODUCTION\n"
        "Body text."
    )
    region = find_toa_region(text)
    assert text[region.start:].startswith("TABLE OF AUTHORITIES\nCases")
    assert text[region.end:].startswith("I. INTRODUCTION")
    assert region.front_start == 0


def test_toa_followed_by_toc_replaces_only_the_toa():
    text = (
        "TABLE OF AUTHORITIES\n"
        "Bennett v. Spear, 520 U.S. 154 (1997) ....... 5\n"
        "TABLE OF CONTENTS\n"
        "ARGUMENT ....... 4\n"
        "ARGUMENT\n"
        "Body."
    )
    region = find_toa_region(text)
    assert text[region.end:].startswith("TABLE OF CONTENTS")
    assert text[region.body_start:].startswith("ARGUMENT\nBody")


def test_front_matter_replacement_keeps_toc_and_section_break():
    """End-to-end on a docx: the TOC survives intact, the printed-TOA lines are
    removed, the section-break paragraph is emptied but kept, TOA fields sit
    right after the real heading, and no TA mark lands in the front matter."""
    doc, toc = _front_matter_doc()
    n_sect_before = len(doc.element.body.findall(".//" + qn("w:sectPr")))
    full_text, run_index = extract_runs(doc)
    result = build_authorities(full_text)
    region = find_toa_region(full_text)
    assert region is not None
    audit = mark_document(doc, result.authorities, run_index, region, full_text)

    texts = _body_texts(doc)
    for line in toc:
        assert line in texts, f"TOC line lost: {line!r}"
    assert "Cases" not in texts
    assert not any("....... 3" in t for t in texts)
    assert audit["toa_heading_found"] is True
    assert audit["toa_deleted_blocks"] == 2           # "Cases" + Arizona line
    assert audit["toa_section_breaks_kept"] == 1
    assert len(doc.element.body.findall(".//" + qn("w:sectPr"))) == n_sect_before

    # fields immediately after the REAL heading, one per present category
    i = texts.index("TABLE OF AUTHORITIES")
    assert texts[i + 1] == PLACEHOLDER and texts[i + 2] == PLACEHOLDER
    assert audit["toa_categories"] == ["Cases", "Statutes"]

    # § 1252 in the TOC line earned no mark; body cites did
    assert audit["skipped_toa"] >= 3
    marks = _ta_instrs(doc)
    assert len(marks) == audit["marked"] + audit["marked_crossrun"] == 3
    body_i = texts.index("INTRODUCTION")
    body_p = doc.paragraphs[body_i + 1]._p
    assert len(body_p.findall(qn("w:fldSimple"))) == 3


def test_missing_heading_inserts_fields_at_start_and_flags():
    doc = Document()
    doc.add_paragraph("Body cites Bennett v. Spear, 520 U.S. 154 (1997).")
    full_text, run_index = extract_runs(doc)
    result = build_authorities(full_text)
    assert find_toa_region(full_text) is None
    audit = mark_document(doc, result.authorities, run_index, None, full_text)
    assert audit["toa_heading_found"] is False
    texts = _body_texts(doc)
    assert texts[0] == FALLBACK_HEADING
    assert texts[1] == PLACEHOLDER
    assert audit["toa_categories"] == ["Cases"]
    assert audit["marked"] == 1


def test_no_empty_category_headings_and_rules_emitted_when_present():
    """A category earns a TOA field by receiving at least one mark. An
    authority with no stamped occurrence must NOT produce a field: Word would
    render a heading over "No table of authorities entries found" -- which is
    what kent-sample's Constitutional Provisions section did (L16)."""
    doc = Document()
    doc.add_paragraph("TABLE OF AUTHORITIES")
    doc.add_paragraph("Old TOA body line")
    doc.add_paragraph("INTRODUCTION")
    doc.add_paragraph("Body cites Fed. R. Civ. P. 65(c) here.")
    full_text, run_index = extract_runs(doc)
    cite = "Fed. R. Civ. P. 65(c)"
    i = full_text.index(cite, full_text.index("INTRODUCTION"))
    rule_auth = Authority(cite, cite, "Rules", occurrences=[(i, i + len(cite))])
    ghost = Authority("8 C.F.R. § 287.8", "8 C.F.R. § 287.8", "Regulations",
                      occurrences=[])                # exists, but never cited in the body
    region = find_toa_region(full_text)
    audit = mark_document(doc, [rule_auth, ghost], run_index, region, full_text)
    assert audit["toa_categories"] == ["Rules"]      # earned by a real mark
    assert audit["empty_categories"] == ["Regulations"]   # reported, not emitted
    assert _body_texts(doc).count(PLACEHOLDER) == 1
    assert "Old TOA body line" not in _body_texts(doc)


# --------------------------------------------------------------------------
# marking
# --------------------------------------------------------------------------
def test_marking_leaves_visible_text_unchanged():
    """TA marks are hidden fields: every paragraph's visible text must be
    byte-identical before and after marking."""
    doc = Document()
    doc.add_paragraph("See Arizona v. United States, 567 U.S. 387 (2012); "
                      "Bennett v. Spear, 520 U.S. 154 (1997). Id. at 160. "
                      "Arizona, 567 U.S. at 400.")
    doc.add_paragraph("Tab\there and 8 U.S.C. § 1252(f) too.")
    originals = [(p._p, p.text) for p in doc.paragraphs]
    full_text, run_index = extract_runs(doc)
    result = build_authorities(full_text)
    audit = mark_document(doc, result.authorities, run_index, None, full_text)
    assert audit["marked"] + audit["marked_crossrun"] >= 5
    for p_elem, text_before in originals:
        assert "".join(r.text for r in p_elem.iter(qn("w:r"))) == text_before


def test_split_runs_keep_formatting():
    doc = Document()
    p = doc.add_paragraph()
    run = p.add_run("Arizona v. United States, 567 U.S. 387 (2012), controls.")
    run.italic = True
    run.font.name = "Times New Roman"
    full_text, run_index = extract_runs(doc)
    s = full_text.index("567 U.S. 387")
    auth = Authority("Arizona v. United States, 567 U.S. 387 (2012)", "Arizona",
                     "Cases", occurrences=[(s, s + len("567 U.S. 387"))])
    mark_document(doc, [auth], run_index, None, full_text)
    text_runs = [r for r in p._p.findall(qn("w:r")) if r.text]
    assert len(text_runs) == 2, "run split around the citation"
    for r in text_runs:
        rpr = r.find(qn("w:rPr"))
        assert rpr is not None and rpr.find(qn("w:i")) is not None
        assert rpr.find(qn("w:rFonts")).get(qn("w:ascii")) == "Times New Roman"
    # the hidden TA run itself carries only <w:vanish/>
    fs = p._p.find(qn("w:fldSimple"))
    assert fs.find(qn("w:r")).find(qn("w:rPr")).find(qn("w:vanish")) is not None


def test_crossrun_span_is_marked_at_end_run():
    doc = Document()
    doc.add_paragraph("The court relied on United Farm Workers v. Noem, 785 F. Supp.")
    doc.add_paragraph("3d 672 (E.D. Cal. 2025), for this proposition.")
    full_text, run_index = extract_runs(doc)
    start = full_text.index("785 F. Supp.")
    end = full_text.index("3d 672") + len("3d 672")
    assert "\n" in full_text[start:end]
    auth = Authority(
        "United Farm Workers v. Noem, 785 F. Supp. 3d 672 (E.D. Cal. 2025)",
        "United Farm Workers", "Cases", occurrences=[(start, end)])
    audit = mark_document(doc, [auth], run_index, None, full_text)
    assert audit["marked_crossrun"] == 1
    assert audit["skipped_unmappable"] == 0
    assert any("United Farm Workers" in m for m in _ta_instrs(doc))


# --------------------------------------------------------------------------
# field encoding (guards LEARNINGS L1 / L2 -- do not change lightly)
# --------------------------------------------------------------------------
def test_ta_field_simple_matches_canonical_encoding():
    fs = ta_field_simple("Long Cite, 200 U.S. 2 (2002)", "Short Cite", 1)
    assert fs.tag == qn("w:fldSimple")
    assert fs.get(qn("w:instr")) == \
        ' TA \\l "Long Cite, 200 U.S. 2 (2002)" \\s "Short Cite" \\c 1 '
    runs = fs.findall(qn("w:r"))
    assert len(runs) == 1
    assert runs[0].find(qn("w:rPr")).find(qn("w:vanish")) is not None
    assert runs[0].find(qn("w:t")).text in (None, "")
    # never the complex-field form for TA marks
    assert fs.find(".//" + qn("w:fldChar")) is None


def test_field_argument_escaping():
    fs = ta_field_simple('Say "Hi" \\ Co. v. X, 1 U.S. 1', 'Say "Hi"', 1)
    instr = fs.get(qn("w:instr"))
    assert '\\l "Say \\"Hi\\" \\\\ Co. v. X, 1 U.S. 1"' in instr
    assert '\\s "Say \\"Hi\\""' in instr


def test_update_fields_sits_before_compat_in_settings():
    doc = Document()
    set_update_fields(doc)
    set_update_fields(doc)  # idempotent: exactly one element
    settings = doc.settings.element
    tags = [c.tag.split("}")[-1] for c in settings]
    assert tags.count("updateFields") == 1
    assert "compat" in tags
    assert tags.index("updateFields") < tags.index("compat")
    assert settings.find(qn("w:updateFields")).get(qn("w:val")) == "true"


# --------------------------------------------------------------------------
# end-to-end regression on the sample briefs
# --------------------------------------------------------------------------
def _corpus_source(stem, kind, tmp_path):
    """Materialize an input/ corpus document as a .docx to mark.

    `kind` is "text" for the pdftotext-derived briefs (rebuilt from the tracked
    `input/<stem>.txt` so the .docx stays regenerable and out of git) or "docx"
    for an authored Word file that IS the tracked source. Authored files are
    copied so the test never touches the tracked file, whatever a future
    pipeline step might do to its input.
    """
    if kind == "docx":
        src = tmp_path / f"{stem}.docx"
        src.write_bytes((ROOT / "input" / f"{stem}.docx").read_bytes())
        return src

    from toa.build_demo_docx import build_docx_from_text

    src = tmp_path / f"{stem}.docx"
    build_docx_from_text(ROOT / "input" / f"{stem}.txt", src)
    return src


@pytest.mark.parametrize("stem, flags, expected", [
    ("brief",
     {"exclude_declaration_dockets": True,
      "additional": ROOT / "input" / "brief-additional.txt"},
     {"authorities": 57, "marks": 110, "skipped": 55,
      "categories": ["Cases", "Statutes", "Regulations", "Other Authorities"]}),
    ("clear-reply",
     {"additional": ROOT / "input" / "clear-reply-additional.txt"},
     {"authorities": 108, "marks": 151, "skipped": 99,
      "categories": ["Cases", "Constitutional Provisions", "Statutes",
                     "Regulations", "Rules", "Other Authorities"]}),
])
def test_end_to_end_sample_brief(tmp_path, stem, flags, expected):
    """The numbers in FEASIBILITY.md / out/*-validation.md, made executable.
    Builds the demo .docx from the tracked pdftotext text, runs the whole
    pipeline, and checks the marked docx round-trips with every mark."""
    from mark_toa import run_pipeline

    src = _corpus_source(stem, "text", tmp_path)
    summary = run_pipeline(src, tmp_path / "m.docx", tmp_path / "a.md", **flags)

    assert len(summary.result.authorities) == expected["authorities"]
    ma = summary.mark_audit
    assert ma["marked"] + ma["marked_crossrun"] == expected["marks"]
    assert ma["skipped_toa"] == expected["skipped"]
    assert ma["skipped_unmappable"] == expected.get("unmappable", 0)
    assert ma["toa_heading_found"] is expected.get("heading_found", True)
    assert ma["toa_categories"] == expected["categories"]

    reopened = Document(str(tmp_path / "m.docx"))
    assert len(_ta_instrs(reopened)) == expected["marks"]
    texts = _body_texts(reopened)
    assert texts.count(PLACEHOLDER) == len(expected["categories"])
    audit_md = (tmp_path / "a.md").read_text(encoding="utf-8")
    assert f"Distinct authorities: **{expected['authorities']}**" in audit_md
    assert "WARNING" not in audit_md


# --------------------------------------------------------------------------
# generalization baseline on the wider corpus
# --------------------------------------------------------------------------
# The two briefs above are near-duplicates as test inputs: same court (D. Or.),
# same firm, same practice area, same posture, both rebuilt from PDF, and an
# all-federal reporter set between them. The documents below widen that -- a
# Solicitor General merits brief, a California Supreme Court answer brief, a
# Fifth Circuit sample criminal brief, five Oregon filings (state appellate
# samples, an OCR'd Court of Appeals brief, both sides of a D. Or. case), and
# an authored (not pdftotext-rebuilt) Word brief. See input/README.md for
# provenance and per-document rationale.
#
# IMPORTANT -- these are CHARACTERIZATION numbers: what the tool does today,
# not what it should do. Each case carries `gaps`: authorities its own printed
# TOA lists that the tool does not emit. Closing a gap will fail the matching
# assertion. That is the test working -- raise the number and drop the gap
# note; do not relax the assertion to make it pass.
@pytest.mark.parametrize("stem, kind, expected", [
    # SG house style omits the section symbol ("8 U.S.C. 1252(b)(4)(B)"), which
    # every statute detector keys on, so none of the ~34 printed statute /
    # regulation entries are found. The 6 Statutes it does emit are misparses:
    # truncated session laws ("Pub. L. No. 104-208,") plus a Federal Register
    # cite misfiled as a statute.
    ("sg-urias", "text",
     {"authorities": 78, "by_category": {"Statutes": 19, "Cases": 57, "Regulations": 2},
      "marks": 277, "crossrun": 0, "skipped": 92,
      "categories": ["Cases", "Statutes", "Regulations"],
      "gaps": "14/14 printed statute/reg SECTIONS via statute.find_bare_law_citations "
              "(the table itemises 34 subsection entries); no Treaty or "
              "Miscellaneous category; 6 session-law rows ('Pub. L. No. 104-208,') "
              "are eyecite misparses; I. & N. Dec. and 'Acosta, In re' names"}),

    # California Style Manual puts the year first -- "Arena v. Owens-Corning
    # (1998) 63 Cal.App.4th 1178" -- which is not the Bluebook shape eyecite
    # expects. State codes ("Labor Code § 3600") and state regs ("8 CCR
    # section 3205(c)(7)") have no detector, so Statutes comes back empty.
    ("ca-kuciemba", "text",
     {"authorities": 66,
      "by_category": {"Cases": 56, "Rules": 1, "Statutes": 8, "Regulations": 1},
      "marks": 115, "crossrun": 2, "skipped": 61,
      "categories": ["Cases", "Statutes", "Regulations"],
      "gaps": "10/10 printed statutes and regs via california.py; the one Rules "
              "cite ('Fed. Rules Civ. Proc. 12(b)(6)') is found but sits only in "
              "the printed table (the body says 'rule 12(b)(6)'), so under L16 it "
              "earns no section; supra resolution prints 'Unknown overlap case' "
              "to stderr"}),

    # Widest category coverage of any single document. Rules and § statutes do
    # work here; the sentencing-guidelines class ("USSG §1B1.8") and the
    # law-review / treatise Miscellaneous entries have no detector at all.
    ("ca5-criminal", "text",
     {"authorities": 61,
      "by_category": {"Statutes": 4, "Cases": 50, "Rules": 3, "Other Authorities": 4},
      "marks": 88, "crossrun": 0, "skipped": 65,
      "categories": ["Cases", "Statutes", "Rules", "Other Authorities"],
      "gaps": "3/3 USSG via guidelines.py (tabled under Other Authorities, plus one "
              "untabled §1B1.3); 0/3 Miscellaneous (law reviews, treatise); "
              "blank-reporter '__U.S. __, 136 S.Ct. 1338' and in-entry "
              "subsequent history not modelled"}),

    # The only authored .docx in the corpus and so the only input that
    # exercises cross-run marking -- the pdftotext-rebuilt briefs are one run
    # per paragraph by construction and score 0 cross-run every time.
    # --- Oregon ---------------------------------------------------------
    # Oregon style drops the periods in reporter abbreviations ("316 Or 499,
    # 853 P2d 798", "443 US 307, 99 S Ct 2781, 61 L Ed 2d 560") and cites
    # statutes as bare ORS numbers. eyecite handles the reporters fine -- both
    # samples hit 100% case recall, parallel cites kept in one row -- but ORS
    # and ORCP have no detector at all, so Statutes and Rules come back empty.
    ("or-sample-civil", "text",
     {"authorities": 15, "by_category": {"Cases": 9, "Statutes": 2, "Rules": 4},
      "marks": 26, "crossrun": 0, "skipped": 21,
      "categories": ["Cases", "Statutes", "Rules"],
      "gaps": "none against its printed table (3/3 via toa/oregon.py); the 3 "
              "ORAP rules are real cites from the certificate of compliance "
              "the author did not table"}),

    ("or-sample-criminal", "text",
     {"authorities": 16, "by_category": {"Cases": 8, "Statutes": 5, "Rules": 3},
      "marks": 38, "crossrun": 1, "skipped": 17,
      "categories": ["Cases", "Statutes", "Rules"],
      "gaps": "4/4 ORS via toa/oregon.py (ORS 164.215 and 3 ORAP rules are "
              "real untabled cites); 0/1 Miscellaneous (Criminal Law Revision "
              "Commission commentary -- sidecar territory)"}),

    # A real, scanned-then-OCR'd Oregon Court of Appeals brief: OCR noise
    # between entries, "A/co" for "Alco", a triple parallel cite (188 Or 434,
    # 214 P2d 993, 216 P2d 269), "rev den" subsequent history, and three
    # different dot-leader styles inside one table (solid, spaced, none).
    ("or-coa-knox", "text",
     {"authorities": 22, "by_category": {"Cases": 17, "Statutes": 1, "Rules": 4},
      "marks": 45, "crossrun": 1, "skipped": 22,
      "categories": ["Cases", "Statutes", "Rules"],
      "gaps": "every printed entry wraps (party name on its own line, cite on "
              "the next), which is the STANDARD Oregon appellate format -- the "
              "line-break half of model._is_name_only blocks backward "
              "snapping, so 14 of 17 rows come out as bare reporter cites with "
              "no case name at all (7 cases printed). 'rev den' subsequent "
              "history and the triple parallel cite each spawn extra rows"}),

    # --- Oregon Court of Appeals briefs from the State of Oregon Law Library's
    # brief collection (ContentDM p17027coll8), chosen for the five citation
    # families a scan of 1,602 Oregon opinions showed the detectors could not
    # see (L28): OEC, OAR, Or Laws, Or Const in both spellings, US Const in
    # the no-period style. Six criminal (three OPDS opening briefs, two DOJ
    # answering briefs, one Const-heavy opening), two land use, two workers'
    # compensation, one civil. All text-based PDFs; every printed table is
    # under a TABLE OF AUTHORITIES heading. "unmappable" is the ORAP 5.05 cite
    # in the certificate of compliance, which pdftotext splits across a
    # block boundary in three of them -- an extraction artifact, recorded so
    # it is visible rather than asserted away.
    ("or-coa-williams", "text",
     {"authorities": 61,
      "by_category": {"Cases": 38, "Statutes": 9, "Rules": 9, "Constitutional Provisions": 5},
      "marks": 158, "crossrun": 6, "skipped": 87, "unmappable": 1,
      "categories": ["Cases", "Constitutional Provisions", "Statutes", "Rules"],
      "gaps": "OEC 103(1)/608/608(2)/609 and Or Const, Art I, §§ 11, 12 all "
              "detected; US Const, Amend V/VI/XIV detected; the two treatise "
              "rows (Proffatt, Blackstone) are sidecar territory"}),

    ("or-coa-baez", "text",
     {"authorities": 82,
      "by_category": {"Cases": 59, "Statutes": 9, "Rules": 10, "Constitutional Provisions": 4},
      "marks": 170, "crossrun": 18, "skipped": 130, "unmappable": 1,
      "categories": ["Cases", "Constitutional Provisions", "Statutes", "Rules"],
      "gaps": "the brief abbreviates 'Sect 3' (Or Const, Art VII (Amended), "
              "Sect 3), now read; OEC 103/402/403/404(3)/404(4) detected; "
              "Proffatt and Blackstone treatises are sidecar territory"}),

    ("or-coa-lyons", "text",
     {"authorities": 34,
      "by_category": {"Cases": 19, "Statutes": 6, "Rules": 7, "Constitutional Provisions": 2},
      "marks": 65, "crossrun": 7, "skipped": 46,
      "categories": ["Cases", "Statutes", "Rules"],
      "gaps": "a DOJ answering brief; OEC 403/404(2)(b)/404(3) and Or Laws "
              "2019, ch 635, § 3 detected. US Const, Amend VI and XIV sit "
              "only in the printed table (the body says 'Sixth Amendment'), "
              "so under L16 Constitutional Provisions earns no section"}),

    ("or-coa-perrodin", "text",
     {"authorities": 30,
      "by_category": {"Cases": 16, "Statutes": 8, "Rules": 4, "Regulations": 1, "Constitutional Provisions": 1},
      "marks": 59, "crossrun": 4, "skipped": 36,
      "categories": ["Cases", "Constitutional Provisions", "Statutes", "Regulations", "Rules"],
      "gaps": "a DOJ answering brief with all five Word categories live; "
              "OAR 213-012-0020 (sentencing guidelines) under Regulations, "
              "Or Const, Art I, § 9 from the prose form"}),

    ("or-coa-tate", "text",
     {"authorities": 42,
      "by_category": {"Cases": 26, "Statutes": 8, "Rules": 2, "Constitutional Provisions": 6},
      "marks": 99, "crossrun": 5, "skipped": 74, "unmappable": 1,
      "categories": ["Cases", "Constitutional Provisions", "Statutes", "Rules"],
      "gaps": "Or Const, Art I, §§ 9, 12 and Art VII (Amended), § 3 plus US "
              "Const, Amend IV/V/XIV, all from a body that writes 'Article I, "
              "section 9' in prose 31 times"}),

    ("or-coa-urban-renewal", "text",
     {"authorities": 50,
      "by_category": {"Cases": 25, "Statutes": 19, "Rules": 4, "Constitutional Provisions": 2},
      "marks": 144, "crossrun": 3, "skipped": 37,
      "categories": ["Cases", "Constitutional Provisions", "Statutes", "Rules"],
      "gaps": "a civil opening brief whose printed table uses unicode "
              "ellipsis leaders and lists a city charter ('Oregon City Charter "
              "§21(a)') and a division-level OAR ('OAR Chapter 150, Div. 457'), "
              "neither of which anything detects; Or Const, Art IV, § 1 and "
              "Art XI, § 2 detected"}),

    ("or-coa-barkers", "text",
     {"authorities": 34,
      "by_category": {"Cases": 14, "Statutes": 12, "Rules": 2, "Regulations": 5, "Constitutional Provisions": 1},
      "marks": 57, "crossrun": 3, "skipped": 47,
      "categories": ["Cases", "Statutes", "Regulations", "Rules"],
      "gaps": "land use (LCDC answering brief): five OAR 660-027 rules and "
              "Or Laws 2014, ch 92 detected. The body cites statutes as a "
              "range ('ORS 195.137 through 195.145') and rules at division "
              "level ('OAR c. 660, div. 027'), which the table itemises -- so "
              "those rows read as uncited. Or Const, Art I, § 20 appears only "
              "in the table; no section under L16"}),

    ("or-coa-1000friends", "text",
     {"authorities": 40,
      "by_category": {"Statutes": 10, "Cases": 19, "Rules": 4, "Regulations": 7},
      "marks": 101, "crossrun": 4, "skipped": 55,
      "categories": ["Cases", "Statutes", "Regulations", "Rules"],
      "gaps": "land use, combined answering and cross-opening brief: seven "
              "OAR 660 rules detected. The table's 'OAR 660-004-022(3)(c)' is "
              "the author's typo (a digit short) and its Statewide Planning "
              "Goals ('Goal 3', 'Goal 14') are not citations anything parses"}),

    ("or-coa-marsh", "text",
     {"authorities": 56,
      "by_category": {"Cases": 31, "Statutes": 16, "Rules": 5, "Regulations": 4},
      "marks": 116, "crossrun": 6, "skipped": 71,
      "categories": ["Cases", "Statutes", "Regulations", "Rules"],
      "gaps": "workers' compensation opening brief: OAR 436-060 and 438-006 "
              "rules detected; 'OAR 436, Division 60' and 'ORS Chapter 656' "
              "are chapter-level rows nothing parses"}),

    ("or-coa-pena", "text",
     {"authorities": 20,
      "by_category": {"Cases": 6, "Statutes": 5, "Rules": 5, "Regulations": 4},
      "marks": 42, "crossrun": 3, "skipped": 27,
      "categories": ["Cases", "Statutes", "Regulations", "Rules"],
      "gaps": "a 19-page workers' compensation reply brief, the shortest "
              "real filing in the corpus: four OAR 436-030/035 rules detected"}),

    # Both sides of one D. Or. case (PCUN v. Noem, 6:25-cv-00699-AA). The
    # opposition is plaintiff-side; the motion to dismiss is written by the
    # U.S. Attorney's office -- the only government-authored brief in the
    # corpus, and the only place a defence-side citation habit is exercised.
    ("dor-pcun-opp", "text",
     {"authorities": 95,
      "by_category": {"Statutes": 7, "Regulations": 1, "Cases": 87},
      "marks": 164, "crossrun": 10, "skipped": 82,
      "categories": ["Cases", "Statutes", "Regulations"],
      "gaps": "no Rules or Other Authorities emitted"}),

    ("dor-pcun-mtd", "text",
     {"authorities": 78,
      "by_category": {"Statutes": 13, "Cases": 62, "Rules": 3},
      "marks": 145, "crossrun": 11, "skipped": 67,
      "categories": ["Cases", "Statutes", "Rules"],
      "gaps": "no Constitutional Provisions or Other Authorities emitted"}),

    # --- the real thing -------------------------------------------------
    # A filed brief, authored in Word, hand-marked with Alt+Shift+I and with a
    # Word-built table still cached in its TOA fields. That cached table is
    # ground truth from a human, so this is the only case in the corpus scored
    # against Word's own output rather than a printed table scraped from a PDF:
    # 74/74 = 100% (63/63 Cases, 5/5 Statutes, 4/4 Rules, 1/1 Regulations,
    # 1/1 Treatises via the sidecar).
    ("mjma-response", "docx",
     {"authorities": 86,
      "by_category": {"Statutes": 6, "Regulations": 1, "Cases": 74, "Rules": 4, "Other Authorities": 1},
      "marks": 153, "crossrun": 50, "skipped": 75,
      "categories": ["Cases", "Statutes", "Regulations", "Rules",
                     "Other Authorities"],
      "flags": {"strip_existing": True,
                "additional": ROOT / "input" / "mjma-response-additional.txt"},
      "gaps": "none against Word's own table: Wilkinson v. Dotson, which the "
              "BRIEF misspells '544 U.S.74', is reached by the glued-reporter "
              "repair (find_citations)"}),

    # The same brief with the printed table deleted by hand, marks left in
    # place. The only corpus case that exercises the no-heading fallback:
    # region is None, fields land at the start of the document and the run
    # warns. Rules drops 4 -> 3 because the deleted table carried a rule cite
    # the body only ever gives in short form ("Rule 12(b)").
    ("mjma-response-notoa", "docx",
     {"authorities": 85,
      "by_category": {"Statutes": 6, "Regulations": 1, "Cases": 74, "Rules": 3, "Other Authorities": 1},
      "marks": 154, "crossrun": 51, "skipped": 0,
      "categories": ["Cases", "Statutes", "Regulations", "Rules",
                     "Other Authorities"],
      "heading_found": False,
      "flags": {"strip_existing": True,
                "additional": ROOT / "input" / "mjma-response-additional.txt"},
      "gaps": "no printed heading to anchor to, so the operator must move the "
              "fields; short-form-only rule references are not resolved"}),

    ("kent-sample", "docx",
     {"authorities": 14, "by_category": {"Cases": 13, "Constitutional Provisions": 1},
      "marks": 109, "crossrun": 60, "skipped": 13,
      "categories": ["Cases", "Constitutional Provisions"],
      "flags": {"strip_existing": True},   # ships hand-marked (49 complex TA)
      "gaps": "Whittlesey is anchored on a name-only short form. "
              "The Const cite under CONSTITUTIONAL PROVISION INVOLVED is now "
              "body (L16 follow-up) and earns its section"}),
])
def test_end_to_end_generalization_baseline(tmp_path, stem, kind, expected):
    """Pin current behaviour on the wider corpus so changes are visible.

    Asserts the same invariants as the sample-brief regression (every mark
    round-trips, nothing unmappable, one placeholder per category) plus the
    per-category authority split, which is where the known gaps show up.
    """
    from mark_toa import run_pipeline

    src = _corpus_source(stem, kind, tmp_path)
    summary = run_pipeline(src, tmp_path / "m.docx", tmp_path / "a.md",
                           **expected.get("flags", {}))

    from collections import Counter
    by_category = dict(Counter(a.category_label
                               for a in summary.result.authorities))
    assert by_category == expected["by_category"], (
        f"{stem}: category split moved. Known gaps were: {expected['gaps']}")
    assert len(summary.result.authorities) == expected["authorities"]

    ma = summary.mark_audit
    assert ma["marked"] + ma["marked_crossrun"] == expected["marks"]
    assert ma["marked_crossrun"] == expected["crossrun"]
    assert ma["skipped_toa"] == expected["skipped"]
    assert ma["skipped_unmappable"] == expected.get("unmappable", 0)
    assert ma["toa_heading_found"] is expected.get("heading_found", True)
    assert ma["toa_categories"] == expected["categories"]

    # the marked docx round-trips: every mark survives the save/reopen, and
    # each emitted category gets exactly one live TOA field placeholder
    reopened = Document(str(tmp_path / "m.docx"))
    assert len(_ta_instrs(reopened)) == expected["marks"]
    assert _body_texts(reopened).count(PLACEHOLDER) == len(expected["categories"])
    audit_md = (tmp_path / "a.md").read_text(encoding="utf-8")
    assert f"Distinct authorities: **{expected['authorities']}**" in audit_md


# --------------------------------------------------------------------------
# printed-TOA entry boundaries (model.snap_to_toa_entry)
# --------------------------------------------------------------------------
def _toa_doc(entries, leader="\t", pages="5"):
    """A minimal brief: printed TOA whose entries use `leader` + page refs,
    then a body heading so find_toa_region has an end."""
    body = "".join(f"{e}{leader}{pages}\n" for e in entries)
    return f"TABLE OF AUTHORITIES\nCases\n{body}INTRODUCTION\nBody text.\n"


@pytest.mark.parametrize("leader, pages", [
    ("\t", "5"),                       # tab + single page (Kent sample)
    ("....................", "20, 32"),  # solid dot leaders (CLEAR)
    (".. . . . . . . . .", "27, 28"),   # spaced dot leaders (CA5)
    ("\t", "passim"),                   # passim instead of a number
])
def test_toa_entry_boundary_stops_the_previous_entry_bleeding_in(leader, pages):
    """An entry must not absorb the row above it. Every printed-TOA style in
    input/ ends an entry the same way: leader + page reference + line break."""
    text = _toa_doc(["Mills v. Md., 486 U.S. 367 (1988)",
                     "Payne v. Tennessee, 501 U.S. 808 (1991)"],
                    leader=leader, pages=pages)
    region = find_toa_region(text)
    payne = [a for a in build_authorities(text, toa_region=region).authorities
             if "501 U.S. 808" in a.long_cite]
    assert len(payne) == 1
    assert payne[0].long_cite == "Payne v. Tennessee, 501 U.S. 808 (1991)"
    assert "486 U.S. 367" not in payne[0].long_cite


def test_toa_entry_boundary_recovers_a_party_name_across_v():
    """extend_party_name stops at " v. ", so eyecite starting the span at the
    second party used to truncate the row ("Alliance for Hippocratic Medicine"
    for FDA v. Alliance). Snapping back to the entry start recovers it."""
    text = _toa_doc(["Armstrong v. Manzo, 380 U.S. 545 (1965)",
                     "FDA v. Alliance for Hippocratic Medicine, "
                     "602 U.S. 367 (2024)"])
    region = find_toa_region(text)
    row = [a for a in build_authorities(text, toa_region=region).authorities
           if "602 U.S. 367" in a.long_cite]
    assert len(row) == 1
    assert row[0].long_cite.startswith("FDA v. Alliance")


def test_toa_entry_snap_does_not_cross_a_neighbouring_citation():
    """pdftotext joins two entries onto one line often enough that the backward
    snap needs a guard: crossing digits would swallow the whole entry ahead and
    merge two authorities into one (CLEAR's Escobar Molina / Exodus pair)."""
    text = ("TABLE OF AUTHORITIES\nCases\n"
            "Escobar Molina v. DHS, 2025 WL 3465518 (D.D.C. 2025) 5, 9, 32, 36 "
            "Exodus Refugee Immigration, Inc., 164 F. Supp. 3d 718 "
            "(S.D. Ind. 2016)\t7\n"
            "INTRODUCTION\nBody text.\n")
    region = find_toa_region(text)
    cites = {a.long_cite for a
             in build_authorities(text, toa_region=region).authorities}
    assert any("164 F. Supp. 3d 718" in c for c in cites)
    assert any("2025 WL 3465518" in c for c in cites)
    # the two must stay separate rows, not collapse into one
    assert not any("3465518" in c and "164 F. Supp. 3d 718" in c for c in cites)


def test_toa_entry_snap_is_a_noop_outside_the_printed_table():
    """Body prose is full of digits before a cite; the snap must not fire
    there. Same text, no region -> identical long cite."""
    text = ("INTRODUCTION\nAs 5 courts held by 2019, see Payne v. Tennessee, "
            "501 U.S. 808 (1991), the rule stands.\n")
    rows = [a.long_cite for a in build_authorities(text).authorities]
    assert "Payne v. Tennessee, 501 U.S. 808 (1991)" in rows
    assert snap_to_toa_entry(text, text.index("501 U.S."), None) is None


def test_first_toa_entry_snaps_to_the_heading_line():
    """The first entry has no preceding page reference to snap to; the heading
    line (plus any category line) is the boundary instead of nothing."""
    text = ("TABLE OF AUTHORITIES\nU.S. Supreme Court Cases\n"
            "Booth v. Md., 482 U.S. 496 (1987)\t5\n"
            "Payne v. Tennessee, 501 U.S. 808 (1991)\t7\n"
            "INTRODUCTION\nBody text.\n")
    region = find_toa_region(text)
    rows = [a.long_cite for a in build_authorities(text, toa_region=region).authorities]
    assert "Booth v. Md., 482 U.S. 496 (1987)" in rows
    assert not any("TABLE OF AUTHORITIES" in r for r in rows)


@pytest.mark.parametrize("heading", [
    "State Decisions", "Federal Court Opinions", "Legislative Materials",
    "Miscellaneous", "Cases                    Page(s)", "Other Authorities:",
])
def test_toa_category_headings_between_entries_are_not_part_of_a_name(heading):
    text = ("TABLE OF AUTHORITIES\nCases\n"
            "Mills v. Md., 486 U.S. 367 (1988)\t5\n"
            f"{heading}\n"
            "Payne v. Tennessee, 501 U.S. 808 (1991)\t7\n"
            "INTRODUCTION\nBody text.\n")
    region = find_toa_region(text)
    rows = [a.long_cite for a in build_authorities(text, toa_region=region).authorities]
    assert "Payne v. Tennessee, 501 U.S. 808 (1991)" in rows, rows


def test_toa_entry_tail_needs_a_real_leader():
    """An abbreviation period plus one leader dot is not a leader; three dots
    (solid or spaced) or a tab is."""
    from toa.model import _TOA_ENTRY_TAIL
    assert not _TOA_ENTRY_TAIL.search("Inc. . 12\n")
    assert _TOA_ENTRY_TAIL.search("Inc. . . 12\n")
    assert _TOA_ENTRY_TAIL.search("(1991) ... 12\n")
    assert _TOA_ENTRY_TAIL.search("(1991)\tpassim\n")
    assert not _TOA_ENTRY_TAIL.search("U.S. 5\n")


def test_name_looks_suspicious_heuristic():
    from toa.authority import name_looks_suspicious
    # bled-in date / page fragment, bare reporter, name-only short form
    assert name_looks_suspicious(
        "(D.D.C. Dec. 2, 2025) 5, 9, 32, 36 Exodus Refugee Immigration, Inc., "
        "164 F. Supp. 3d 718 (S.D. Ind. 2016)")
    assert name_looks_suspicious("310 F. Supp. 3d 1150, 1160 (D. Or. 2018)")
    assert name_looks_suspicious("Aleman Gonzalez, 596 U.S. 543, 553 n.4 (2022)")
    assert name_looks_suspicious("the Wild Rockies v. Cottrell, 632 F.3d 1127")
    # complete names in every accepted form are not flagged
    for ok in ("Arizona v. United States, 567 U.S. 387 (2012)",
               "State v Smith, 316 Or 499, 853 P2d 798 (1993)",
               "In re Primus, 436 U.S. 412 (1978)",
               "Z-Z-O-, In re, 26 I. & N. Dec. 586 (BIA 2015)",
               "Ex parte Young, 209 U.S. 123 (1908)",
               "Matter of Acosta, 19 I. & N. Dec. 211 (BIA 1985)",
               "Estate of Cowart v. Nicklos Drilling Co., 505 U.S. 469 (1992)"):
        assert not name_looks_suspicious(ok), ok


def test_short_cite_prefers_eyecite_plaintiff_else_first_party_of_long_cite():
    """eyecite's plaintiff is used when it is a substring of the long cite;
    a mangled one is replaced by the first party cut from the long cite."""
    text = ("See Int'l Union, United Auto., Aerospace & Agr. Implement Workers "
            "of Am. v. Brock, 477 U.S. 274 (1986).")
    brock = build_authorities(text).authorities[0]
    # in body prose eyecite (and extend_party_name, which stops at the
    # comma-bearing "Auto.,") start the name mid-way; that is flagged for
    # review, and the short cite is cut from whatever the long cite carries
    assert brock.truncated
    first_party = brock.long_cite.split(" v. ")[0]
    assert brock.short_cite == first_party
    assert "  " not in brock.short_cite  # no doubled spaces from eyecite metadata

    arizona = build_authorities(
        "See Arizona v. United States, 567 U.S. 387 (2012).").authorities[0]
    assert arizona.short_cite == "Arizona"


def test_docket_detector_accepts_a_precomputed_region():
    text = ("TABLE OF AUTHORITIES\nCases\n"
            "A-B-D- v. Wamsley, 6:25-cv-02014-AA (D. Or. 2025)\t5\n"
            "INTRODUCTION\nSee A-B-D- v. Wamsley, 6:25-cv-02014-AA, Dkt. 19 at 2 "
            "(D. Or. 2025).\n")
    region = find_toa_region(text)
    with_region, _ = find_docket_citations(text, toa_region=region)
    without, _ = find_docket_citations(text)
    assert [a.long_cite for a in with_region] == [a.long_cite for a in without]
    # the printed-TOA line is the canonical form (no "Dkt. 19")
    assert with_region[0].long_cite == "A-B-D- v. Wamsley, 6:25-cv-02014-AA (D. Or. 2025)"


def test_heading_paragraph_is_trimmed_of_printed_table_text():
    """A heading followed by a LINE break rather than a paragraph break keeps
    the printed table's first category label in the heading's own paragraph.
    _delete_between works block by block and cannot reach it, so Word's \\h
    heading used to land under a leftover "Cases" and the built table showed
    the category twice."""
    doc = Document()
    p = doc.add_paragraph()
    run = p.add_run()
    run.add_text("TABLE OF AUTHORITIES")
    run._r.append(OxmlElement("w:br"))
    run.add_text("Cases")                     # printed table's label, same run
    stray = p.add_run(" ......... 3")         # and a later run in the same para
    doc.add_paragraph("Arizona v. United States, 567 U.S. 387 (2012) ..... 3")
    doc.add_paragraph("INTRODUCTION")
    doc.add_paragraph("See Arizona v. United States, 567 U.S. 387 (2012). Id. at 400.")

    full_text, run_index = extract_runs(doc)
    region = find_toa_region(full_text)
    result = build_authorities(full_text, toa_region=region)
    audit = mark_document(doc, result.authorities, run_index, region, full_text)

    assert audit["toa_heading_trimmed"] is True
    heading = doc.paragraphs[0].text
    assert heading.strip() == "TABLE OF AUTHORITIES", heading
    assert "Cases" not in heading and "....." not in heading
    assert stray._r.getparent() is None, "later runs in the heading para must go"
    # the live TOA field still lands directly after the heading
    assert _body_texts(doc)[1] == PLACEHOLDER


def test_heading_paragraph_untouched_when_it_holds_only_the_heading():
    """The common authored-.docx shape: heading alone in its paragraph. The
    trim must be a no-op there, not eat the heading itself."""
    doc, _toc = _front_matter_doc()
    full_text, run_index = extract_runs(doc)
    region = find_toa_region(full_text)
    result = build_authorities(full_text, toa_region=region)
    audit = mark_document(doc, result.authorities, run_index, region, full_text)

    assert audit["toa_heading_trimmed"] is False
    assert any(p.text.strip() == "TABLE OF AUTHORITIES" for p in doc.paragraphs)


# --------------------------------------------------------------------------
# stripping TA marks the document already carries
# --------------------------------------------------------------------------
def _complex_ta_runs(long_cite, short_cite, category=1):
    """A TA mark in the hand-marked (Alt+Shift+I) encoding: begin / instrText
    / end. No 'separate' -- a TA field has no result."""
    out = []
    begin, end = OxmlElement("w:fldChar"), OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    end.set(qn("w:fldCharType"), "end")
    instr = OxmlElement("w:instrText")
    instr.text = f' TA \\l "{long_cite}" \\s "{short_cite}" \\c {category} '
    for child in (begin, instr, end):
        r = OxmlElement("w:r")
        r.append(child)
        out.append(r)
    return out


def _doc_with_existing_marks():
    doc = Document()
    p = doc.add_paragraph("As held in Arizona v. United States, 567 U.S. 387 (2012).")
    for r in _complex_ta_runs("Arizona v. United States, 567 U.S. 387 (2012)", "Arizona"):
        p._p.append(r)                       # hand-placed complex TA
    p._p.append(ta_field_simple("Bennett v. Spear, 520 U.S. 154 (1997)", "Bennett", 1))
    # a TOC field, which must survive untouched
    toc = doc.add_paragraph()
    begin, end = OxmlElement("w:fldChar"), OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin"); end.set(qn("w:fldCharType"), "end")
    instr = OxmlElement("w:instrText"); instr.text = ' TOC \\o "1-3" \\h '
    for child in (begin, instr, end):
        r = OxmlElement("w:r"); r.append(child); toc._p.append(r)
    return doc


def _count_ta(doc):
    xml = doc.element.body
    cx = len([t for t in xml.iter(qn("w:instrText")) if " TA " in (t.text or "")])
    sp = len([f for f in xml.iter(qn("w:fldSimple"))
              if " TA " in (f.get(qn("w:instr")) or "")])
    return cx, sp


def test_strip_removes_both_ta_encodings_and_spares_other_fields():
    """A hand-marked brief arrives full of COMPLEX TA fields. Marking it again
    stacks our fldSimple marks on top; on Windows both encodings index and
    every authority is tabled twice."""
    doc = _doc_with_existing_marks()
    assert _count_ta(doc) == (1, 1)

    removed = strip_existing_ta_marks(doc)

    assert removed == 2
    assert _count_ta(doc) == (0, 0)
    # the TOC field is not ours to touch
    assert any(" TOC " in (t.text or "") for t in doc.element.body.iter(qn("w:instrText")))
    # and the visible sentence is untouched
    assert "Arizona v. United States" in doc.paragraphs[0].text


def test_strip_is_off_by_default_and_marks_stack_without_it(tmp_path):
    """Guard the default: stripping is opt-in, so an unflagged run must leave
    the pre-existing marks exactly where they were."""
    from mark_toa import run_pipeline
    doc = _doc_with_existing_marks()          # hand marks: Arizona (complex), Bennett (fldSimple)
    src = tmp_path / "pre-marked.docx"
    doc.save(str(src))

    def hand_marks(path):
        return sum("Bennett v. Spear" in c for c in _ta_instrs(Document(str(path))))

    s = run_pipeline(src, tmp_path / "a.docx", tmp_path / "a.md")
    assert s.mark_audit["stripped_existing_ta"] == 0
    assert hand_marks(tmp_path / "a.docx") == 1, "the hand-placed mark must survive an unflagged run"

    s2 = run_pipeline(src, tmp_path / "b.docx", tmp_path / "b.md", strip_existing=True)
    assert s2.mark_audit["stripped_existing_ta"] == 2
    assert hand_marks(tmp_path / "b.docx") == 0
    assert len(_ta_instrs(Document(str(tmp_path / "b.docx")))) > 0, "only our marks should remain"


# --------------------------------------------------------------------------
# operator utilities
# --------------------------------------------------------------------------
def test_make_clean_copy_strips_marks_and_table_but_keeps_the_heading(tmp_path):
    """The re-testing helper must leave a brief in the shape a firm would send
    one: no marks, no printed table, heading still there so the tool can find
    the region rather than falling back to the top of the document."""
    from make_clean_copy import make_clean_copy

    doc, _toc = _front_matter_doc()
    p = doc.paragraphs[-1]
    p._p.append(ta_field_simple("Arizona v. United States, 567 U.S. 387 (2012)",
                                "Arizona", 1))
    src = tmp_path / "marked.docx"
    doc.save(str(src))

    stats = make_clean_copy(src, tmp_path / "clean.docx")
    assert stats["ta_removed"] == 1
    assert stats["toa_found"] is True
    assert stats["toa_deleted_blocks"] > 0

    clean = Document(str(tmp_path / "clean.docx"))
    assert _ta_instrs(clean) == [], "no marks may survive"
    texts = [t.strip() for t in _body_texts(clean)]
    assert "TABLE OF AUTHORITIES" in texts, "the heading must stay"
    assert not any("Arizona v. United States, 567 U.S. 387 (2012) ....." in t
                   for t in texts), "the printed table must go"
    # and the cleaned copy still runs end to end, finding the heading
    from mark_toa import run_pipeline
    s = run_pipeline(tmp_path / "clean.docx", tmp_path / "m.docx",
                     tmp_path / "a.md")
    assert s.mark_audit["toa_heading_found"] is True


def test_check_docx_recommends_strip_when_marks_are_present(tmp_path, capsys):
    """check_docx exists so the operator never has to remember the flags."""
    import check_docx

    doc = _doc_with_existing_marks()
    f = tmp_path / "pre-marked.docx"
    doc.save(str(f))
    assert check_docx.main(str(f)) == 0
    out = capsys.readouterr().out
    assert "--strip-existing-marks" in out

    clean = Document()
    clean.add_paragraph("TABLE OF AUTHORITIES")
    clean.add_paragraph("INTRODUCTION")
    g = tmp_path / "clean.docx"
    clean.save(str(g))
    assert check_docx.main(str(g)) == 0
    assert "--strip-existing-marks" not in capsys.readouterr().out


def test_verify_marked_catches_hidden_and_simple_ta_marks(tmp_path, capsys):
    """verify_marked is the automatable half of the Word check. The two ways a
    mark can be silently wrong (L14, L15): written as w:fldSimple, or written
    as a complex field whose code runs are hidden text."""
    import verify_marked
    from toa.fields import _vanish_rpr

    doc = Document()
    doc.add_paragraph("TABLE OF AUTHORITIES")
    doc.add_paragraph("INTRODUCTION")                 # the cite must sit in the BODY
    p = doc.add_paragraph("As held in Arizona v. United States, 567 U.S. 387 (2012).")
    for r in _complex_ta_runs("Arizona v. United States, 567 U.S. 387 (2012)", "Arizona"):
        r.insert(0, _vanish_rpr())                   # our OLD, non-indexing form
        p._p.append(r)
    p._p.append(ta_field_simple("Bennett v. Spear, 520 U.S. 154 (1997)", "Bennett", 1))
    bad = tmp_path / "bad.docx"
    doc.save(str(bad))
    assert verify_marked.main([str(bad)]) == 1
    out = capsys.readouterr().out
    assert "no TA mark written as w:fldSimple" in out
    assert "no TA field-code run is hidden text" in out

    # strip those and re-mark with the default encoding -> clean
    from mark_toa import run_pipeline
    run_pipeline(bad, tmp_path / "good.docx", tmp_path / "g.md", strip_existing=True)
    assert verify_marked.main([str(tmp_path / "good.docx")]) == 0


def test_verify_marked_flags_a_stale_word_lock_file(tmp_path, capsys):
    """A leftover ~$name owner file makes Word hang on open with no error, so
    it presents as a corrupt document. It cost half an hour once; the checkers
    now name it."""
    import verify_marked
    from mark_toa import run_pipeline

    doc, _toc = _front_matter_doc()
    src = tmp_path / "in.docx"
    doc.save(str(src))
    out = tmp_path / "marked-brief.docx"
    run_pipeline(src, out, tmp_path / "a.md")

    assert verify_marked.main([str(out)]) == 0          # clean
    (tmp_path / "~$rked-brief.docx").write_bytes(b"x")  # Word's owner file
    assert verify_marked.main([str(out)]) == 1
    assert "lock file" in capsys.readouterr().out


# --------------------------------------------------------------------------
# TA mark encoding follows the document's compatibility mode (L14)
# --------------------------------------------------------------------------
def test_complex_ta_field_matches_words_own_shape():
    """Word's Mark Citation output: begin / code runs / end, the case name in
    its own italic run so the built entry shows it in italics (L20), and no
    rPr anywhere else -- a <w:vanish/> on a code run makes Word skip the mark
    (L15). Statutes get one plain code run: no italics."""
    from toa.fields import field_code
    runs = ta_field_complex("Arizona v. United States, 567 U.S. 387 (2012)", "Arizona", 1)
    assert len(runs) == 5
    assert runs[0].find(qn("w:fldChar")).get(qn("w:fldCharType")) == "begin"
    assert runs[-1].find(qn("w:fldChar")).get(qn("w:fldCharType")) == "end"
    assert field_code(runs) == ' TA \\l "Arizona v. United States, 567 U.S. 387 (2012)" \\s "Arizona" \\c 1 '
    italic = [r for r in runs if r.find(qn("w:rPr")) is not None]
    assert len(italic) == 1
    assert italic[0].find(qn("w:instrText")).text == "Arizona v. United States"
    assert italic[0].find(qn("w:rPr")).find(qn("w:i")) is not None
    assert not any(r.find(qn("w:rPr")) is not None and r.find(qn("w:rPr")).find(qn("w:vanish")) is not None
                   for r in runs)
    statute = ta_field_complex("8 U.S.C. § 1252", "8 U.S.C. § 1252", 2)
    assert len(statute) == 3 and all(r.find(qn("w:rPr")) is None for r in statute)


def test_ta_field_dispatches_on_encoding():
    simple = ta_field("A v. B, 1 U.S. 1 (2000)", "A", 1, "simple")
    assert len(simple) == 1 and simple[0].tag == qn("w:fldSimple")
    cx = ta_field("A v. B, 1 U.S. 1 (2000)", "A", 1, "complex")
    assert len(cx) == 5 and all(r.tag == qn("w:r") for r in cx)   # name is its own italic run
    assert len(ta_field("8 U.S.C. § 1252", "8 U.S.C. § 1252", 2, "complex")) == 3
    with pytest.raises(ValueError):
        ta_field("A v. B, 1 U.S. 1 (2000)", "A", 1, "ruby")


def test_compatibility_mode_reads_settings_and_auto_is_always_complex():
    from mark_toa import choose_ta_encoding
    doc = Document()                                   # python-docx template
    assert compatibility_mode(doc) == 14
    assert choose_ta_encoding(doc) == "complex"        # L15: one encoding everywhere
    assert choose_ta_encoding(doc, "simple") == "simple"   # experiment override
    for cs in doc.settings.element.iter(qn("w:compatSetting")):
        if cs.get(qn("w:name")) == "compatibilityMode":
            cs.set(qn("w:val"), "15")
    assert compatibility_mode(doc) == 15
    assert choose_ta_encoding(doc) == "complex"
    for stem in ("kent-sample", "mjma-response", "mjma-response-notoa"):
        assert compatibility_mode(Document(str(ROOT / "input" / f"{stem}.docx"))) == 15


def test_complex_encoding_marks_round_trip_and_balance(tmp_path):
    """Marks written as complex fields must survive save/reopen with balanced
    begin/end pairs -- an unbalanced pair is exactly what hangs Word."""
    from mark_toa import run_pipeline
    doc, _toc = _front_matter_doc()
    src = tmp_path / "in.docx"; doc.save(str(src))
    s = run_pipeline(src, tmp_path / "m.docx", tmp_path / "a.md", ta_encoding="complex")
    assert s.mark_audit["ta_encoding"] == "complex"
    re = Document(str(tmp_path / "m.docx"))
    assert len(_ta_instrs(re)) == s.mark_audit["marked"] + s.mark_audit["marked_crossrun"] > 0
    kinds = [fc.get(qn("w:fldCharType")) for fc in re.element.body.iter(qn("w:fldChar"))]
    assert kinds.count("begin") == kinds.count("end")
    depth = 0
    for k in kinds:
        depth += {"begin": 1, "end": -1}.get(k, 0); assert depth >= 0
    assert not list(x for x in re.element.body.iter(qn("w:fldSimple")) if " TA " in (x.get(qn("w:instr")) or ""))
    for it in re.element.body.iter(qn("w:instrText")):
        rpr = it.getparent().find(qn("w:rPr"))
        assert rpr is None or rpr.find(qn("w:vanish")) is None, "TA code run must not be hidden (L15)"


# --------------------------------------------------------------------------
# follow-ups from the Word-verification session
# --------------------------------------------------------------------------
def test_appellate_front_matter_sections_are_body():
    """CONSTITUTIONAL PROVISION INVOLVED / QUESTION PRESENTED / STATEMENT OF
    JURISDICTION / STANDARD OF REVIEW sit between the printed table and the
    argument but are body text with page numbers of their own. A cite there
    must be marked and its category must earn a TOA field (L16)."""
    doc = Document()
    doc.add_paragraph("TABLE OF AUTHORITIES")
    doc.add_paragraph("U.S. Const. amend. XIV, § 1 ........ 1")
    doc.add_paragraph("CONSTITUTIONAL PROVISION INVOLVED")
    doc.add_paragraph("No State shall deprive any person of liberty without due "
                      "process of law. U.S. Const. amend. XIV, § 1.")
    doc.add_paragraph("STATEMENT OF THE CASE")
    doc.add_paragraph("Body text.")
    full_text, run_index = extract_runs(doc)
    region = find_toa_region(full_text)
    assert region.body_start == full_text.index("CONSTITUTIONAL PROVISION INVOLVED")
    assert region.end == region.body_start          # the printed table stops there
    result = build_authorities(full_text, toa_region=region)
    audit = mark_document(doc, result.authorities, run_index, region, full_text)
    assert audit["skipped_toa"] == 1                 # the printed-table copy
    assert "Constitutional Provisions" in audit["toa_categories"]
    assert audit["empty_categories"] == []


def test_body_heading_regex_still_ignores_table_labels():
    """The new alternatives must not swallow ordinary category labels or the
    TOA heading itself."""
    from toa.extract import _BODY_HEADING_RE as R
    for line in ("TABLE OF AUTHORITIES", "Cases", "Statutes", "Other Authorities",
                 "Constitutional Provisions", "Rules"):
        assert not R.fullmatch(line), line
    for line in ("QUESTIONS PRESENTED", "Question Presented",
                 "CONSTITUTIONAL PROVISIONS INVOLVED", "STATEMENT OF JURISDICTION",
                 "STANDARD OF REVIEW", "II. STATEMENT OF THE ISSUES"):
        assert R.fullmatch(line), line


def test_strip_removes_a_ta_field_whose_runs_span_parents():
    """A hand mark on a hyperlinked cite has its begin run outside the
    w:hyperlink and the rest inside. The per-parent walk could only miss it;
    the document-order walk removes it and leaves the hyperlink's text."""
    doc = Document()
    p = doc.add_paragraph("See ")
    begin, instr, end = _complex_ta_runs("Arizona v. United States, 567 U.S. 387 (2012)", "Arizona")
    p._p.append(begin)                               # begin: direct child of w:p
    link = OxmlElement("w:hyperlink")
    link.set(qn("w:anchor"), "x")
    link.append(instr); link.append(end)             # rest: inside the hyperlink
    t = OxmlElement("w:r"); tt = OxmlElement("w:t"); tt.text = "Arizona, 567 U.S. 387"
    t.append(tt); link.append(t)
    p._p.append(link)
    # and a NON-TA field that also spans parents must survive
    b2, i2, e2 = _complex_ta_runs("x", "y")
    i2.find(qn("w:instrText")).text = " PAGEREF _Toc1 \\h "
    p._p.append(b2); link2 = OxmlElement("w:hyperlink"); link2.append(i2); link2.append(e2); p._p.append(link2)

    removed = strip_existing_ta_marks(doc)

    assert removed == 1
    assert _count_ta(doc) == (0, 0)
    assert "Arizona, 567 U.S. 387" in p.text, "visible hyperlink text must survive"
    assert any(" PAGEREF " in (it.text or "") for it in p._p.iter(qn("w:instrText")))
    kinds = [fc.get(qn("w:fldCharType")) for fc in p._p.iter(qn("w:fldChar"))]
    assert kinds == ["begin", "end"], "only the PAGEREF's pair remains"


def test_strip_still_removes_a_ta_field_after_a_spanning_one():
    """The old walk left its depth counter negative after an unmatched end and
    then skipped every later TA field in that parent."""
    doc = Document()
    p = doc.add_paragraph("")
    # an end run whose begin lives elsewhere (simulate: the begin is in a prior paragraph)
    prev = doc.add_paragraph("")
    b0, i0, e0 = _complex_ta_runs("x", "y"); i0.find(qn("w:instrText")).text = " TOC \\o "
    prev._p.append(b0); prev._p.append(i0); p._p.append(e0)
    doc.element.body.remove(prev._p); doc.element.body.insert(0, prev._p)
    for r in _complex_ta_runs("Bennett v. Spear, 520 U.S. 154 (1997)", "Bennett"):
        p._p.append(r)                                # a TA field AFTER the stray end
    assert strip_existing_ta_marks(doc) == 1
    assert _count_ta(doc) == (0, 0)


def test_oregon_detector_groups_like_the_federal_detectors():
    from toa.oregon import find_oregon_citations
    text = ("Under ORS 164.205(2) and again ORS 164.205, see ORS 19.270(1 ) and "
            "ORS 659A.030(1)(b). The court applied ORCP 21 A(8), ORCP 71 B and "
            "ORCP 71B(1 )(a); see ORAP 5.05(2)(d)(ii) and UTCR 5.100. "
            "ORS alone is not a cite, nor is ORSTATE 1.")
    rows = {(a.category_label, a.long_cite): len(a.occurrences)
            for a in find_oregon_citations(text)}
    assert rows == {
        ("Statutes", "ORS 164.205"): 2,        # subsections dropped, like § 1229a
        ("Statutes", "ORS 19.270"): 1,          # OCR "(1 )" tolerated
        ("Statutes", "ORS 659A.030"): 1,        # letter inside the chapter
        ("Rules", "ORCP 21 A(8)"): 1,           # full cite kept, like Fed. R. Civ. P.
        ("Rules", "ORCP 71 B"): 1,
        ("Rules", "ORCP 71 B(1)(a)"): 1,        # "71B" and "(1 )" normalised
        ("Rules", "ORAP 5.05(2)(d)(ii)"): 1,
        ("Rules", "UTCR 5.100"): 1,
    }
    # anchors sit at the END of the cite so the mark lands after it
    a = next(x for x in find_oregon_citations(text) if x.long_cite == "ORS 19.270")
    s, e = a.occurrences[0]
    assert text[e - 1] == ")" and text[s:e] == ")"


def test_oregon_evidence_code_admin_rules_session_laws_and_constitution():
    """The four families a scan of 1,602 Oregon appellate opinions found in
    one opinion out of every seven or eight (L28), none of which eyecite or
    the first Oregon detector could see."""
    from toa.oregon import find_oregon_citations
    text = ("Under OEC 403 and OEC 404(4), then OEC 803(18a)(b) and OEC 803(18a). "
            "See OAR 660-004-0040(7), OAR 660-004-0040 and OAR 213-012-0010. "
            "Repealed by Or Laws 1971, ch 743, § 432; see Or Laws 2020, ch 14, §§ 1, 2 "
            "and Oregon Laws 1989, chapter 790; Or Laws 2017, ch 529, § 26, codified "
            "as ORS 1.1. Or Const, Art I, § 9. See Or Const, Art VII (Amended), § 2 and "
            "Or Const, Art XV, § 10(2), (3). Article I, section 11, of the Oregon "
            "Constitution; Article I, section 9, protects; Article I, section 12, "
            "rights. US Const, Amend VI and US Const, Amend XIV; US Const, Art I, § 8. "
            "Or Const, Art VII (Amended), Sect 3. OECD 2019 is not a cite; nor is OAR 1.")
    rows = {(a.category_label, a.long_cite): len(a.occurrences)
            for a in find_oregon_citations(text)}
    assert rows == {
        ("Statutes", "ORS 1.1"): 1,
        # evidence code keeps the full cite, like ORCP: the tables list it so
        ("Rules", "OEC 403"): 1,
        ("Rules", "OEC 404(4)"): 1,
        ("Rules", "OEC 803(18a)(b)"): 1,
        ("Rules", "OEC 803(18a)"): 1,
        # administrative rules group by rule number, like C.F.R. by section
        ("Regulations", "OAR 660-004-0040"): 2,
        ("Regulations", "OAR 213-012-0010"): 1,
        # session laws by year, chapter and section; long form canonicalised
        ("Statutes", "Or Laws 1971, ch 743, § 432"): 1,
        ("Statutes", "Or Laws 2020, ch 14, §§ 1, 2"): 1,
        ("Statutes", "Or Laws 1989, ch 790"): 1,
        ("Statutes", "Or Laws 2017, ch 529, § 26"): 1,
        # the constitution: both spellings fold into the Style Manual row,
        # subsections dropped, "(Amended)" kept because it is a different article
        ("Constitutional Provisions", "Or Const, Art I, § 9"): 2,
        ("Constitutional Provisions", "Or Const, Art VII (Amended), § 2"): 1,
        ("Constitutional Provisions", "Or Const, Art XV, § 10"): 1,
        ("Constitutional Provisions", "Or Const, Art I, § 11"): 1,
        ("Constitutional Provisions", "Or Const, Art I, § 12"): 1,
        # "Sect" is how one OPDS brief abbreviates it; the federal constitution
        # in the same no-period style, one row per amendment
        ("Constitutional Provisions", "Or Const, Art VII (Amended), § 3"): 1,
        ("Constitutional Provisions", "US Const, Amend VI"): 1,
        ("Constitutional Provisions", "US Const, Amend XIV"): 1,
        ("Constitutional Provisions", "US Const, Art I, § 8"): 1,
    }


def test_bare_article_and_section_is_only_oregons_when_the_brief_says_so():
    """"Article I, section 8" is Oregon's free-speech clause in an Oregon brief
    and the commerce clause in a federal one. The prose form is claimed only
    when the document names the Oregon Constitution somewhere."""
    from toa.oregon import find_oregon_citations
    federal = "Article I, section 8, gives Congress the power. See Article I, section 10."
    assert find_oregon_citations(federal) == []
    oregon = federal + " The Oregon Constitution is different."
    assert {a.long_cite for a in find_oregon_citations(oregon)} == {
        "Or Const, Art I, § 8", "Or Const, Art I, § 10"}
    # ", of the Oregon Constitution" on the cite itself is always enough
    explicit = "Article I, section 11, of the Oregon Constitution applies."
    assert [a.long_cite for a in find_oregon_citations(explicit)] == ["Or Const, Art I, § 11"]


def test_oregon_citations_reach_the_pipeline():
    """The two OJD samples scored 0/6 on statutes and rules; they must now
    produce Statutes and Rules sections that reach the marked document."""
    from mark_toa import run_pipeline
    from toa.build_demo_docx import build_docx_from_text
    src = ROOT / "input" / "or-sample-civil.txt"
    import tempfile, pathlib
    d = pathlib.Path(tempfile.mkdtemp())
    build_docx_from_text(src, d / "in.docx")
    s = run_pipeline(d / "in.docx", d / "m.docx", d / "a.md")
    labels = {a.category_label for a in s.result.authorities}
    assert {"Statutes", "Rules"} <= labels
    assert "Statutes" in s.mark_audit["toa_categories"]
    assert "Rules" in s.mark_audit["toa_categories"]
    longs = {a.long_cite for a in s.result.authorities}
    assert {"ORS 19.010", "ORS 30.265", "ORCP 21 A(8)"} <= longs


# --------------------------------------------------------------------------
# symbol-less U.S.C., California codes, sentencing guidelines
# --------------------------------------------------------------------------
def test_bare_usc_and_cfr_detector_groups_by_section():
    from toa.statute import find_bare_law_citations
    text = ("Under 8 U.S.C. 1252(b)(4)(B) and 8 U.S.C. 1252(a)(2), see 8 U.S.C. "
            "1101 et seq., 8 U.S.C. 1229a(a), 28 U.S.C. 2254(d), 8 C.F.R. "
            "1003.1(b) and 8 C.F.R. 1003.1(d)(3). 8 U.S.C. § 1357 has a symbol.")
    rows = {(a.category_label, a.long_cite): len(a.occurrences)
            for a in find_bare_law_citations(text)}
    assert rows == {
        ("Statutes", "8 U.S.C. 1252"): 2,       # subsections dropped
        ("Statutes", "8 U.S.C. 1101"): 1,       # et seq. tolerated
        ("Statutes", "8 U.S.C. 1229a"): 1,      # letter suffix kept
        ("Statutes", "28 U.S.C. 2254"): 1,
        ("Regulations", "8 C.F.R. 1003.1"): 2,  # decimal section kept
    }


def test_bare_usc_folds_into_the_eyecite_row_for_the_same_section():
    """One brief citing both '8 U.S.C. § 1357' and '8 U.S.C. 1357(a)' must table
    ONE authority carrying every occurrence, not two rows."""
    text = ("Congress said so. 8 U.S.C. § 1357(a)(2). Later the bare form appears: "
            "8 U.S.C. 1357(a)(2) again, and 8 U.S.C. 1357.")
    rows = [a for a in build_authorities(text).authorities if "1357" in a.long_cite]
    assert len(rows) == 1
    assert rows[0].long_cite == "8 U.S.C. § 1357"          # eyecite's form wins
    assert len(rows[0].occurrences) == 3


def test_california_codes_canonicalise_and_group():
    from toa.california import find_california_citations
    text = ("Labor Code § 3600; Lab. Code § 3600; Lab. Code §3600; Labor Code "
            "§ 3601(a); Labor Code §§ 3212.86-3212.88; Civ. Code § 1714; "
            "Code Civ. Proc. § 998; 8 CCR section 3205(c)(7); "
            "Cal. Code Regs., tit. 8, § 3205.")
    rows = {(a.category_label, a.long_cite): len(a.occurrences)
            for a in find_california_citations(text)}
    assert rows == {
        ("Statutes", "Lab. Code § 3600"): 3,               # three spellings, one row
        ("Statutes", "Lab. Code § 3601"): 1,               # (a) dropped
        ("Statutes", "Lab. Code §§ 3212.86-3212.88"): 1,   # range kept verbatim
        ("Statutes", "Civ. Code § 1714"): 1,
        ("Statutes", "Code Civ. Proc. § 998"): 1,
        ("Regulations", "8 CCR § 3205"): 2,                # both reg spellings, one row
    }


def test_federal_rules_accept_the_california_spelling():
    """'Fed. Rules Civ. Proc.' is the California Style Manual spelling. It
    must be found, and it must group with the Bluebook spelling of the same
    rule; the first spelling seen names the row (rules.py convention)."""
    rows = {a.long_cite: len(a.occurrences) for a in find_rule_citations(
        "Fed. Rules Civ. Proc. 12(b)(6); Fed. R. Civ. P. 12(b)(6); Fed. R. App. P. 4.")}
    assert rows == {"Fed. Rules Civ. Proc. 12(b)(6)": 2, "Fed. R. App. P. 4": 1}
    rows = {a.long_cite for a in find_rule_citations(
        "Fed. R. Civ. P. 12(b)(6) then Fed. Rules Civ. Proc. 12(b)(6).")}
    assert rows == {"Fed. R. Civ. P. 12(b)(6)"}


def test_sentencing_guidelines_group_by_section():
    from toa.guidelines import find_guideline_citations
    text = "See USSG §2D1.1(b)(5) and USSG §2D1.1; USSG 6A1.3 and USSG §6A1.3; U.S.S.G. § 1B1.8(a)."
    rows = {a.long_cite: len(a.occurrences) for a in find_guideline_citations(text)}
    assert rows == {"USSG §2D1.1": 2, "USSG §6A1.3": 2, "USSG §1B1.8": 1}
    assert {a.category_label for a in find_guideline_citations(text)} == {"Other Authorities"}


def test_new_detectors_reach_the_pipeline_on_their_corpus_documents():
    """The three documents that motivated these detectors must now produce
    the categories they were missing."""
    from mark_toa import run_pipeline
    from toa.build_demo_docx import build_docx_from_text
    import tempfile, pathlib
    d = pathlib.Path(tempfile.mkdtemp())
    def run(stem):
        build_docx_from_text(ROOT / "input" / f"{stem}.txt", d / "in.docx")
        return run_pipeline(d / "in.docx", d / "m.docx", d / "a.md")
    sg = run("sg-urias")
    assert "8 U.S.C. 1252" in {a.long_cite for a in sg.result.authorities}
    assert "Regulations" in sg.mark_audit["toa_categories"]
    ca = run("ca-kuciemba")
    longs = {a.long_cite for a in ca.result.authorities}
    assert {"Lab. Code § 3600", "Civ. Code § 1714", "8 CCR § 3205",
            "Fed. Rules Civ. Proc. 12(b)(6)"} <= longs
    assert {"Statutes", "Regulations"} <= set(ca.mark_audit["toa_categories"])
    # the rule is found, but the body only ever says "rule 12(b)(6)": every
    # occurrence is in the printed table, so under L16 it earns no section
    assert ca.mark_audit["empty_categories"] == ["Rules"]
    c5 = run("ca5-criminal")
    assert {"USSG §1B1.8", "USSG §2D1.1", "USSG §6A1.3"} <= {a.long_cite for a in c5.result.authorities}
    assert "Other Authorities" in c5.mark_audit["toa_categories"]


def test_law_key_never_matches_a_range():
    """A bare '8 U.S.C. 1221' must not fold into the range row '§§ 1221-1332'.
    The first cut of the guard let the regex backtrack to section '122' so the
    tail read '1-1332' -- a range -- and matched anyway. The \\b is the fix."""
    from toa.model import _law_key
    assert _law_key("8 U.S.C. §§ 1221-1332") is None
    assert _law_key("8 U.S.C. §§ 1221–1332") is None          # en dash too
    assert _law_key("8 U.S.C. § 1252") == ("8", "u.s.c.", "1252")
    assert _law_key("8 U.S.C. 1252(b)(4)(B)") == ("8", "u.s.c.", "1252")
    assert _law_key("8 C.F.R. 1003.1(b)") == ("8", "c.f.r.", "1003.1")
    assert _law_key("28 U.S.C. § 2254(d)") == ("28", "u.s.c.", "2254")
    assert _law_key("Lab. Code § 3600") is None


def test_heading_split_across_runs_survives_the_trim():
    """Word splits headings into several runs ("TABLE OF " + "AUTHORITIES")
    at spelling and formatting boundaries. The trim used to keep only the run
    holding the heading's START and strip every later run, so the M-J-M-A-
    brief's heading shipped as "TABLE OF" (L19). The cut is by offset now."""
    doc = Document()
    p = doc.add_paragraph()
    p.add_run("TABLE OF ")
    p.add_run("AUTHORITIES")
    doc.add_paragraph("Arizona v. United States, 567 U.S. 387 (2012) ..... 3")
    doc.add_paragraph("INTRODUCTION")
    doc.add_paragraph("See Arizona v. United States, 567 U.S. 387 (2012).")
    full_text, run_index = extract_runs(doc)
    region = find_toa_region(full_text)
    result = build_authorities(full_text, toa_region=region)
    audit = mark_document(doc, result.authorities, run_index, region, full_text)
    assert doc.paragraphs[0].text == "TABLE OF AUTHORITIES"
    assert audit["toa_heading_trimmed"] is False           # nothing to cut
    assert _body_texts(doc)[1] == PLACEHOLDER


def test_heading_split_across_runs_with_trailing_table_text():
    """Both at once: a multi-run heading AND a stray category label after a
    line break in a third run. Keep the whole heading, cut the label."""
    doc = Document()
    p = doc.add_paragraph()
    p.add_run("TABLE OF ")
    r = p.add_run("AUTHORITIES")
    r._r.append(OxmlElement("w:br"))
    r.add_text("Cases")                                    # straddles the line end
    p.add_run(" ........ 3")                               # wholly past it
    doc.add_paragraph("Arizona v. United States, 567 U.S. 387 (2012) ..... 3")
    doc.add_paragraph("INTRODUCTION")
    doc.add_paragraph("See Arizona v. United States, 567 U.S. 387 (2012).")
    full_text, run_index = extract_runs(doc)
    region = find_toa_region(full_text)
    result = build_authorities(full_text, toa_region=region)
    audit = mark_document(doc, result.authorities, run_index, region, full_text)
    assert doc.paragraphs[0].text.strip() == "TABLE OF AUTHORITIES"
    assert audit["toa_heading_trimmed"] is True


# --------------------------------------------------------------------------
# entries read like a hand-built table (L20)
# --------------------------------------------------------------------------
def test_long_cite_is_trimmed_to_the_citation_proper():
    """A table entry stops after the court/year parenthetical and carries no
    pincite: what the hand-built original M-J-M-A- table shows, against our
    three-line "A. A. R. P. v. Trump, 605 U.S. 91, 96-98 (2025) (applying
    the voluntary cessation doctrine ...)"."""
    text = ("The Court held otherwise. See A. A. R. P. v. Trump, 605 U.S. 91, 96-98 "
            "(2025) (applying the doctrine). That rule is old. See Morrissey v. "
            "Brewer, 408 U.S. 471, 481, 92 S. Ct. 2593 (1972). The district court "
            "agreed. See Escobar Molina v. DHS, 2025 WL 3465518, at *31 (D.D.C. "
            "Dec. 2, 2025) (cleaned up). So did the Ninth Circuit. See Dreier v. "
            "United States, 106 F.3d 844, 847 (9th Cir. 1996) (quotation marks "
            "omitted).")
    longs = {a.long_cite for a in build_authorities(text).authorities}
    assert "A. A. R. P. v. Trump, 605 U.S. 91 (2025)" in longs
    assert "Morrissey v. Brewer, 408 U.S. 471, 92 S. Ct. 2593 (1972)" in longs   # parallel kept
    assert "Escobar Molina v. DHS, 2025 WL 3465518 (D.D.C. Dec. 2, 2025)" in longs
    assert "Dreier v. United States, 106 F.3d 844 (9th Cir. 1996)" in longs
    assert not any("(applying" in l or "quotation marks" in l or "cleaned up" in l for l in longs)


def test_toa_field_paragraphs_use_the_toa_heading_style():
    doc, _toc = _front_matter_doc()
    full_text, run_index = extract_runs(doc)
    region = find_toa_region(full_text)
    result = build_authorities(full_text, toa_region=region)
    mark_document(doc, result.authorities, run_index, region, full_text)
    # assert what we WROTE: python-docx's template has no TOAHeading style, so
    # resolving it here would report the Normal fallback (Word does the same,
    # harmlessly, in a document without the style)
    for p in doc.paragraphs:
        if PLACEHOLDER in p.text:
            ps = p._p.find(qn("w:pPr")).find(qn("w:pStyle"))
            assert ps is not None and ps.get(qn("w:val")) == "TOAHeading"


def test_ta_instrs_reassembles_words_own_split_marks():
    """Word splits a hand mark's code across several runs; the helper (and
    verify_marked) must read the whole code, not the first fragment."""
    doc = Document(str(ROOT / "input" / "mjma-response.docx"))
    codes = _ta_instrs(doc)
    # one code per FIELD (begin..end), the same count strip_existing_ta_marks
    # removes -- not per instrText fragment, of which there are more
    assert len(codes) == strip_existing_ta_marks(Document(str(ROOT / "input" / "mjma-response.docx"))) == 129
    assert all(code.lstrip().startswith("TA ") for code in codes)
    assert sum('\\l "' in c and '\\s "' in c for c in codes) >= 70, "codes must be whole, not fragments"


def test_parallel_cite_row_drops_the_pincite_the_merge_never_saw():
    """The parallel merge keeps the fullest row, whose anchor is the second
    reporter; only the first reporter's metadata knew about ", 481". The
    positional fallback removes it; ", 92 S. Ct." is not a pincite."""
    text = "That rule is old. See Morrissey v. Brewer, 408 U.S. 471, 481, 92 S. Ct. 2593 (1972)."
    rows = [a.long_cite for a in build_authorities(text).authorities if "Morrissey" in a.long_cite]
    assert rows == ["Morrissey v. Brewer, 408 U.S. 471, 92 S. Ct. 2593 (1972)"]
    text = "See Bufkin v. Collins, 604 U.S. 369, 372-73 (2025)."
    assert [a.long_cite for a in build_authorities(text).authorities] == ["Bufkin v. Collins, 604 U.S. 369 (2025)"]


def test_blank_paragraphs_around_the_printed_table_are_kept():
    """The author's spacing -- blank paragraphs between the heading and the
    table and between the table and the body -- survives replacement; only
    the table itself goes, and the live fields land after the leading
    blanks, where the author's table began (L20)."""
    doc = Document()
    doc.add_paragraph("TABLE OF AUTHORITIES")
    doc.add_paragraph("")                                    # leading blank
    doc.add_paragraph("")
    doc.add_paragraph("Cases")
    doc.add_paragraph("Arizona v. United States, 567 U.S. 387 (2012) ..... 3")
    doc.add_paragraph("")                                    # interior blank: goes
    doc.add_paragraph("Bennett v. Spear, 520 U.S. 154 (1997) ..... 5")
    doc.add_paragraph("")                                    # trailing blank
    doc.add_paragraph("INTRODUCTION")
    doc.add_paragraph("See Arizona v. United States, 567 U.S. 387 (2012); Bennett v. Spear, 520 U.S. 154 (1997).")
    full_text, run_index = extract_runs(doc)
    region = find_toa_region(full_text)
    result = build_authorities(full_text, toa_region=region)
    audit = mark_document(doc, result.authorities, run_index, region, full_text)
    texts = [p.text for p in doc.paragraphs]
    assert audit["toa_spacing_kept"] == (2, 1)
    assert texts[:3] == ["TABLE OF AUTHORITIES", "", ""]
    assert texts[3] == PLACEHOLDER                           # after the leading blanks
    assert texts[texts.index("INTRODUCTION") - 1] == ""      # trailing blank kept
    assert "Cases" not in texts and not any("....." in t for t in texts)
    assert audit["toa_deleted_blocks"] == 4                  # Cases, 2 entries, interior blank


# ---- the three fixes from the MJMA original-vs-built comparison ----

def test_party_name_walk_stops_at_the_end_of_the_previous_sentence():
    """'...laws of the United States. Gerstein v. Pugh' shipped as
    'United States. Gerstein v. Pugh' -- the walk took 'States.' for a name
    word. A long abbreviation ('Assocs.') is still a name word."""
    text = ("it is against the laws of the United States. Gerstein v. Pugh, "
            "420 U.S. 103, 111-113 (1975) (finding unlawful).")
    auths = build_authorities(text).authorities
    assert [a.long_cite for a in auths] == ["Gerstein v. Pugh, 420 U.S. 103 (1975)"]
    assert auths[0].short_cite == "Gerstein"
    text2 = "See Bldg. Assocs. Trust v. Doe, 100 F.3d 1 (9th Cir. 1990)."
    (a,) = build_authorities(text2).authorities
    assert a.long_cite.startswith("Bldg. Assocs. Trust v. Doe")


def test_reporter_glued_to_its_page_is_found_and_spans_index_the_original():
    """'544 U.S.74' (the MJMA brief's typo) is invisible to eyecite; found on
    a spaced copy, every span must still point into the ORIGINAL text."""
    text = ("Thuraissigiam, 591 U.S. 103, 118-119 (2020); Wilkinson v. Dotson, "
            "544 U.S.74, 79-80 (2005); Skinner v. Switzer, 562 U.S. 521 (2020).")
    cites = find_citations(text)
    glued = [c for c in cites if c.matched_text() == "544 U.S. 74"]
    assert len(glued) == 1
    assert text[slice(*glued[0].span())] == "544 U.S.74"
    assert text[slice(*glued[0].full_span())].startswith("Wilkinson v. Dotson")
    # the citation after the repair still indexes its own text
    skinner = [c for c in cites if c.matched_text() == "562 U.S. 521"][0]
    assert text[slice(*skinner.span())] == "562 U.S. 521"
    auths = build_authorities(text).authorities
    assert "Wilkinson v. Dotson, 544 U.S. 74 (2005)" in [a.long_cite for a in auths]
    # nothing else is touched: "F.3d", "Cal.4th", "9th Cir. 2001" are not glue
    for clean in ("488 F.3d 1061", "12 Cal.4th 100", "(9th Cir. 2001)", "8 U.S.C. § 1252"):
        assert find_citations(clean) == find_citations(clean) and \
            _space_glued_reporters(clean)[0] == clean


def test_single_section_under_a_double_section_sign_prints_one_sign():
    text = ("Respondents argue that 8 U.S.C. §§ 1252(a)(5), (b)(9), and (g) restrict "
            "review. Also 28 U.S.C. §§ 2201-2202 and 8 U.S.C. § 1252(b)(9).")
    cites = [c for c in find_citations(text) if "U.S.C." in c.matched_text()]
    longs = [format_long_cite(c) for c in cites]
    assert "8 U.S.C. § 1252" in longs and "8 U.S.C. §§ 1252" not in longs
    assert "28 U.S.C. §§ 2201-2202" in longs
    auths = build_authorities(text).authorities
    assert [a.long_cite for a in auths if "1252" in a.long_cite] == ["8 U.S.C. § 1252"]
