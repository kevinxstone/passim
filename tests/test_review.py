"""Reviewing an existing table rather than building one.

The corpus case that matters is mjma-response: a filed brief whose hand-built
table really does omit authorities the body cites. Those omissions are the
reason this mode exists, so they are pinned here.
"""
import sys
from pathlib import Path

import pytest
from docx import Document

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from toa.extract import extract_runs, find_toa_region      # noqa: E402
from toa.model import build_authorities                    # noqa: E402
from toa.review import (PageEstimator, body_headings, citation_key,  # noqa: E402
                        parse_printed_entries, review)

BRIEF = ROOT / "input" / "mjma-response.docx"


# ---- the join key -----------------------------------------------------------

@pytest.mark.parametrize("a, b", [
    # a typographic apostrophe must not split an authority in two
    ("Alam v. Carter, 843 F. App’x 953 (9th Cir. 2021)", "843 F. App'x 953"),
    # the brief's own glued reporter, keyed the same either way (L21)
    ("Wilkinson v. Dotson, 544 U.S.74 (2005)", "Wilkinson v. Dotson, 544 U.S. 74"),
    # a table row names the section, the body cites a subsection
    ("8 U.S.C. § 1252(b)(9)", "8 U.S.C. §§ 1252"),
    ("Fed. R. Civ. P. 12(b)", "FRCP 12(b)"),
    ("Marvan v. Slaughter, 2025 WL 1940043 (D. Mont. 2025)", "2025 WL 1940043"),
])
def test_the_same_authority_spelled_two_ways_keys_the_same(a, b):
    assert citation_key(a) == citation_key(b) is not None


def test_different_authorities_never_share_a_key():
    keys = {citation_key(c) for c in [
        "488 F.3d 1061", "488 F.3d 1062", "489 F.3d 1061",
        "8 U.S.C. § 1252", "8 U.S.C. § 1357", "28 U.S.C. § 1252",
        "2025 WL 1940043", "2025 WL 1940044"]}
    assert len(keys) == 8


def test_prose_with_no_citation_has_no_key():
    for text in ("", "Paul D. Halliday, Habeas Corpus: From England to Empire",
                 "See the discussion above."):
        assert citation_key(text) is None


# ---- the page estimator -----------------------------------------------------

def test_page_estimate_interpolates_between_known_anchors():
    est = PageEstimator([(0, 1), (1000, 11), (2000, 21)])
    assert est.page_for(0) == 1
    assert est.page_for(500) == 6            # halfway between 1 and 11
    assert est.page_for(1500) == 16
    assert est.page_for(99999) == 21         # past the last anchor
    assert est.page_for(-5) == 1


def test_page_estimate_declines_to_guess_without_two_anchors():
    assert PageEstimator([]).page_for(100) is None
    assert PageEstimator([(0, 1)]).page_for(100) is None


# ---- the real brief ---------------------------------------------------------

@pytest.fixture(scope="module")
def mjma():
    full, _ = extract_runs(Document(str(BRIEF)))
    region = find_toa_region(full)
    authorities = build_authorities(full, toa_region=region).authorities
    return full, region, review(full, authorities, region)


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_the_printed_table_is_read_row_by_row(mjma):
    _, _, rv = mjma
    assert rv.has_table
    assert len(rv.entries) == 75
    first = rv.entries[0]
    assert first.text == "A. A. R. P. v. Trump, 605 U.S. 91 (2025)"
    assert first.pages == "11, 14" and first.page_numbers == [11, 14]
    assert first.category == "Cases"
    # a wrapped row is one entry, not two
    assert all("\n" not in e.text for e in rv.entries)


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_authorities_the_filed_table_omits_are_reported_with_a_location(mjma):
    _, _, rv = mjma
    missing = {f.cite for f in rv.missing}
    # every one of these is cited in the brief and absent from its table
    for cite in ["Gerstein v. Pugh", "County of Riverside v. McLaughlin",
                 "Cheng Fan Kwok v. INS", "Erlich v. Glasner",
                 "Wilson v. Webster", "Street v. Craven", "Pride v. Correa",
                 "Terenkian v. Republic of Iraq", "Dreier v. United States",
                 "8 U.S.C. § 1357"]:
        assert any(cite in m for m in missing), f"{cite} should be reported missing"

    riverside = next(f for f in rv.missing if "Riverside" in f.cite)
    assert riverside.times_cited == 7
    loc = riverside.locations[0]
    assert loc.heading and loc.page                 # somewhere to look
    assert "County of Riverside" in loc.snippet     # and the text to confirm it
    assert loc.page_label.startswith("~p. ")        # always flagged approximate


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_findings_do_not_swamp_the_reader_on_a_competent_table(mjma):
    """72 of 75 rows match. A reviewer opening this should see a short list of
    real problems, not one finding per row -- that was the first version's
    behaviour, from anchoring page estimates on the table's own rows."""
    _, _, rv = mjma
    assert rv.matched == 72
    assert len(rv.page_diffs) <= 3
    assert not rv.clean


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_a_row_cited_only_in_short_form_is_not_called_uncited(mjma):
    """The table lists "Fed. R. Civ. P. 12(b)" and the body says "Rule 12(b)"
    fourteen times. Key-matching sees no full-form citation and calls the row
    uncited; the second pass finds the rule in the text and withdraws it. That
    is the right answer -- the rule plainly IS cited."""
    _, _, rv = mjma
    assert [f.cite for f in rv.uncited] == []
    assert rv.withdrawn >= 1


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_a_treatise_row_is_set_aside_rather_than_called_a_defect(mjma):
    """A book has no reporter cite to key on. It belongs in 'could not check',
    never in 'never cited in the brief'."""
    _, _, rv = mjma
    assert [e.text for e in rv.unmatched_entries] == [
        "Paul D. Halliday, Habeas Corpus: From England to Empire (2010)"]
    assert not any("Halliday" in f.cite for f in rv.uncited)


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_locations_carry_a_heading_from_the_body_not_the_front_matter(mjma):
    full, region, rv = mjma
    heads = body_headings(full, region)
    assert heads and all(off >= region.body_start for off, _ in heads)
    for f in rv.missing:
        for loc in f.locations:
            assert loc.offset >= region.body_start


def test_a_document_with_no_table_reports_that_and_stops():
    text = "INTRODUCTION\n\nSee Roe v. Wade, 410 U.S. 113 (1973).\n"
    rv = review(text, build_authorities(text).authorities, None)
    assert not rv.has_table and not rv.missing and rv.total_findings == 0


def test_review_never_warns_about_marks_being_rewritten(tmp_path):
    """Reviewing changes nothing, so the strip-and-remark note -- true and
    useful on the build side -- must not appear. It is alarming and false
    when the document is only being read."""
    from toa.preflight import inspect
    pf = inspect(BRIEF)
    assert pf.ta_marks > 0
    assert any("already carries" in w for w in pf.warnings)
    assert not any("already carries" in w for w in pf.review_warnings)
    # the ones that still matter survive the filter
    pf.warnings.append("Tracked changes are present (3 insertions, 0 deletions).")
    assert any("Tracked changes" in w for w in pf.review_warnings)


# ---- what the document is called -------------------------------------------

def test_a_filing_is_named_from_its_own_caption_not_its_filename():
    """"p17027coll8_15000.pdf" tells a reader nothing. The first page of a
    brief names the case and says what the filing is."""
    from toa.review import document_title
    head = ("IN THE COURT OF APPEALS OF THE STATE OF OREGON\n"
            "STATE OF OREGON,        Curry County Circuit Court No. 02CR1345\n"
            "      Plaintiff-Respondent,\n"
            "      v.\n"
            "                        Appellate Court No. A121044\n"
            "LARRY GENE KLAMROTH,\n"
            "      Defendant-Appellant.\n"
            "RESPONDENT'S BRIEF\n")
    title = document_title(head, "p17027coll8_15000.pdf")
    assert "Klamroth" in title and "State Of Oregon" in title
    assert "Brief" in title
    # the roles and docket numbers either side of the "v." are not party names
    for junk in ("Plaintiff-Respondent", "Appellate Court", "A121044", "02CR1345"):
        assert junk not in title


def test_a_title_split_across_lines_is_joined():
    from toa.review import document_title
    head = ("UNITED STATES DISTRICT COURT\n\n"
            "PLAINTIFFS’ OPPOSITION TO\n"
            "DEFENDANTS’ MOTION TO DISMISS AMENDED COMPLAINT\n")
    t = document_title(head, "x.pdf")
    assert t.endswith("Amended Complaint")
    assert not t.endswith("To")           # never a phrase cut in half


def test_a_bad_guess_falls_back_to_the_filename():
    """A wrong name reads worse than a filename, so anything that is not
    plainly a caption is refused."""
    from toa.review import document_title
    for head in ("", "Dear Sir,\n\nPlease find enclosed.\n",
                 "individually and on behalf of others similarly situated;\n"
                 "v.\nKRISTI NOEM, Secretary of the Department of\n"):
        assert document_title(head, "fallback.pdf") == "fallback.pdf"


@pytest.mark.skipif(not BRIEF.exists(), reason="corpus brief not present")
def test_the_real_brief_gets_a_readable_title():
    from toa.review import document_title
    full, _ = extract_runs(Document(str(BRIEF)))
    t = document_title(full, "mjma-response.docx")
    assert t != "mjma-response.docx"
    assert "Motion To Dismiss" in t


# ---- state statutes, and scanned documents ---------------------------------

@pytest.mark.parametrize("a, b", [
    ("ORS 475.005", "ORS 475.005(6)"),          # section vs subsection
    ("ORCP 71 B", "ORCP 71 B(1)(a)"),
    ("Lab. Code § 3602", "Lab. Code section 3602"),
])
def test_state_statutes_have_an_identity_at_all(a, b):
    """They had none. An ORS citation could never match a table row, so every
    one was reported missing from a table it was printed in -- in the
    jurisdiction this tool was built for."""
    from toa.review import citation_keys
    assert citation_keys(a) and citation_keys(a) & citation_keys(b)


def test_state_statutes_do_not_collide():
    from toa.review import citation_keys
    keys = [citation_keys(c) for c in
            ("ORS 475.005", "ORS 475.992", "ORCP 71 B", "ORCP 71 C", "ORAP 5.45")]
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            assert not (a & b)


@pytest.mark.parametrize("a, b", [
    ("OAR 660-004-0040", "OAR 660-004-0040(7)"),                 # rule vs subsection
    ("Or Laws 2017, ch 529, § 26", "Oregon Laws 2017, chapter 529, section 26"),
    ("Or Laws 1989, ch 790", "Or Laws 1989, ch 790"),
    ("Or Const, Art I, § 9", "Article I, section 9, of the Oregon Constitution"),
    ("Or Const, Art I, § 9", "Article I, section 9"),             # bare prose form
    ("Or Const, Art VII (Amended), § 2", "Article VII (Amended), section 2"),
    ("Or Const, Art VII (Amended), § 3", "Or Const, Art VII (Amended), Sect 3"),
    ("US Const, Amend VI", "U.S. Const. amend. VI"),                 # both spellings
    ("US Const, Art I, § 8", "U.S. Const. art. I, § 8"),
])
def test_the_other_oregon_families_have_an_identity_too(a, b):
    """OAR, session laws and the constitution had none (L28): an "Or Const,
    Art I, § 9" table row could never match the "Article I, section 9" the
    body actually says, so it was always reported as never cited."""
    from toa.review import citation_keys, citation_key
    assert citation_keys(a) and citation_keys(a) & citation_keys(b)
    assert citation_key(a) is not None


def test_the_other_oregon_families_do_not_collide():
    from toa.review import citation_keys
    keys = [citation_keys(c) for c in
            ("OAR 660-004-0040", "OAR 660-004-0045", "Or Laws 2017, ch 529, § 26",
             "Or Laws 2017, ch 529, § 27", "Or Laws 2017, ch 530", "Or Const, Art I, § 9",
             "Or Const, Art I, § 11", "Or Const, Art VII, § 2", "Or Const, Art VII (Amended), § 2",
             "US Const, Amend VI", "US Const, Amend XIV", "US Const, Art I, § 8")]
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            assert not (a & b)


@pytest.mark.parametrize("cite, body", [
    ("Or Const, Art I, § 9", "protected by Article I, section 9, of the Oregon Constitution"),
    ("Or Const, Art I, § 9", "see Or Const, Art I, § 9 (text)"),
    ("Or Laws 2017, ch 529, § 26", "amended by Or Laws 2017, ch 529, § 26, effective"),
    ("OAR 660-004-0040", "under OAR 660-004-0040(7), the county"),
])
def test_the_second_pass_can_see_the_other_oregon_families_in_running_text(cite, body):
    from toa.review import citation_keys, _appears_in
    assert _appears_in(citation_keys(cite), body)


def test_the_second_pass_does_not_confuse_amended_article_vii_with_the_original():
    from toa.review import citation_keys, _appears_in
    assert not _appears_in(citation_keys("Or Const, Art VII, § 2"),
                           "see Or Const, Art VII (Amended), § 2")


@pytest.mark.parametrize("finding, scanned_table", [
    # OCR splits numbers
    ("State v. McDonnell, 313 Or 478, 837 P2d 941 (1992)",
     "State v. McDonnell,\n   313 Or 4 78, 837 P2d 94I (1992) ......... 13"),
    # and reads a subdivision letter as a digit
    ("ORCP 71 B", "ORCP 718 ................... 2, 8, 13"),
])
def test_the_second_pass_sees_through_ocr_damage(finding, scanned_table):
    """A scan is text the parser cannot match but a reader plainly can. The
    second pass is the tolerant layer -- it can only withdraw -- so this is
    where that belongs."""
    from toa.review import _appears_in, citation_keys
    assert _appears_in(citation_keys(finding), scanned_table)


def test_ocr_tolerance_does_not_match_a_different_authority():
    """Tolerance that withdraws true findings is worse than none."""
    from toa.review import _appears_in, citation_keys
    table = "State v. McDonnell,\n   313 Or 4 78, 837 P2d 94I (1992) ..... 13"
    for other in ("State v. Other, 999 Or 111, 222 P2d 333 (1990)",
                  "State v. Near, 313 Or 479, 837 P2d 942 (1992)",
                  "ORCP 71 C"):
        assert not _appears_in(citation_keys(other), table)


def test_a_row_whose_own_text_is_ocr_damaged_still_matches_the_body():
    """The damage is in the ROW here, not the body: a row printed
    "3 10 Or 34 7" keys as volume 10 and matches nothing, so it was reported
    as never cited while the body cites it perfectly."""
    from toa.review import _tolerant_keys, _appears_in
    row = "State v. Brown, 3 10 Or 34 7, 800 P2d 25 9 ( 1990)"
    body = "reviewed for errors of law. State v. Brown, 310 Or 347, 354-55, 800 P2d 259"
    assert _appears_in(_tolerant_keys(row), body)
