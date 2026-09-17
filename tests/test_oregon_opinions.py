"""Ten Oregon appellate opinions as a robustness fixture.

An opinion is not a brief: it has no table of authorities, so there is nothing
to score it against and these are not accuracy tests. What an opinion is good
for is the opposite check. It is denser with citations than any brief, it is
thick with things that LOOK like citations and are not -- record references,
docket numbers, "Cite as 373 Or 555 (2025)" running headers -- and it uses
every Oregon citation family in one document. So the fixture pins three
things: the tool does not crash or leave marks unmappable on dense Oregon
text, the no-table path behaves (fields at the top, review says so and
stops), and no record reference or docket number ever becomes an authority.

The ten were chosen from the 1,602-opinion corpus under outreach/
oregon-opinions (L28) for a spread of courts and case types, and for carrying
the five families the detector gained there: OEC, OAR, Or Laws, Or Const, US
Const. The counts are characterization values, not correct values; an opinion
has no printed table to say what correct is.
"""
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from toa.extract import find_toa_region                      # noqa: E402
from toa.model import build_authorities                      # noqa: E402
from toa.review import review                                # noqa: E402

OPINIONS = ROOT / "input" / "or-opinions"

# A record reference or a docket number tabled as an authority would be the
# worst kind of false positive: it looks plausible and it is never right.
_NEVER_AN_AUTHORITY = re.compile(
    r"^(?:A\d{6}|S\d{6}|SC\s*S\d{6}|(?:Tr|ER|App|Rec|SER|Ex)\s+\d+)$")

CORPUS = [
    # stem, court, case type, expected
    ("orsc-state-v-herring", "Or", "criminal",
     {"authorities": 33, "by_category": {"Cases": 24, "Rules": 8, "Statutes": 1},
      "marks": 178, "crossrun": 1, "families": {"OEC 403", "OEC 404(4)", "OEC 406(2)"}}),
    ("orsc-kkmh-properties-llc-v-shire", "Or", "civil",
     {"authorities": 52, "by_category": {"Cases": 15, "Statutes": 37},
      "marks": 295, "crossrun": 0,
      "families": {"Or Laws 1973, ch 559, § 23", "Or Laws 1979, ch 573, § 1a"}}),
    ("orcoa-state-v-reed", "Or App", "criminal",
     {"authorities": 49, "by_category": {"Cases": 29, "Statutes": 14, "Rules": 6},
      "marks": 206, "crossrun": 0, "families": {"OEC 118", "OEC 404(3)"}}),
    ("orcoa-state-v-crawford", "Or App", "criminal",
     {"authorities": 47, "by_category": {"Cases": 41, "Statutes": 3, "Constitutional Provisions": 3},
      "marks": 141, "crossrun": 0,
      "families": {"Or Const, Art I, § 9", "Or Const, Art I, § 12", "Or Const, Art VII (Amended), § 3"}}),
    ("orcoa-specialty-family-homes-v-dep", "Or App", "agency (DHS licensing)",
     {"authorities": 55, "by_category": {"Statutes": 19, "Cases": 29, "Regulations": 6, "Constitutional Provisions": 1},
      "marks": 178, "crossrun": 0, "families": {"OAR 411-450-0020", "Or Const, Art I, § 20"}}),
    ("orcoa-eastside-bend-llc-v-calavera", "Or App", "civil",
     {"authorities": 67, "by_category": {"Cases": 20, "Statutes": 45, "Rules": 2},
      "marks": 209, "crossrun": 1,
      "families": {"Or Laws 1963, ch 541", "Or Laws 1963, ch 541, § 1", "Or Laws 1981, ch 647, §§ 1, 28, 29"}}),
    ("orcoa-athena-v-pelican-brewing-co", "Or App", "civil (wage and hour)",
     {"authorities": 48, "by_category": {"Cases": 25, "Statutes": 17, "Rules": 3, "Regulations": 3},
      "marks": 224, "crossrun": 0,
      "families": {"OAR 839-020-0050", "Or Laws 1967, ch 596, §§ 4-5"}}),
    ("orcoa-dept-of-land-conservation-v", "Or App", "agency (land use)",
     {"authorities": 40, "by_category": {"Cases": 23, "Statutes": 12, "Regulations": 5},
      "marks": 125, "crossrun": 0, "families": {"OAR 660-004-0040", "OAR 660-015-0000"}}),
    ("orcoa-beamon-v-saif", "Or App", "workers' compensation",
     {"authorities": 13, "by_category": {"Cases": 10, "Statutes": 3},
      "marks": 45, "crossrun": 0, "families": set()}),
    ("orcoa-black-v-board-of-parole", "Or App", "post-conviction / parole",
     {"authorities": 108, "by_category": {"Cases": 37, "Statutes": 66, "Rules": 1, "Regulations": 4},
      "marks": 244, "crossrun": 0,
      "families": {"OAR 213-005-0002", "Or Laws 1989, ch 790", "Or Laws 1989, ch 790, § 28"}}),
]


def _run(stem):
    from mark_toa import run_pipeline
    from toa.build_demo_docx import build_docx_from_text
    d = Path(tempfile.mkdtemp())
    build_docx_from_text(OPINIONS / f"{stem}.txt", d / "in.docx")
    return run_pipeline(d / "in.docx", d / "m.docx", d / "a.md")


@pytest.mark.parametrize("stem, court, kind, expected", CORPUS,
                         ids=[c[0] for c in CORPUS])
def test_dense_oregon_text_marks_cleanly_and_lands_the_fields_at_the_top(stem, court, kind, expected):
    s = _run(stem)
    by_category = dict(Counter(a.category_label for a in s.result.authorities))
    assert by_category == expected["by_category"], f"{stem} ({court}, {kind})"
    assert len(s.result.authorities) == expected["authorities"]
    ma = s.mark_audit
    assert ma["marked"] + ma["marked_crossrun"] == expected["marks"]
    assert ma["marked_crossrun"] == expected["crossrun"]
    assert ma["skipped_unmappable"] == 0
    # no printed table: nothing to skip, and the no-heading fallback fires
    assert ma["skipped_toa"] == 0
    assert ma["toa_heading_found"] is False
    assert set(ma["toa_categories"]) == set(expected["by_category"])
    # the families the corpus scan found are what this opinion was chosen for
    longs = {a.long_cite for a in s.result.authorities}
    assert expected["families"] <= longs, expected["families"] - longs


@pytest.mark.parametrize("stem", [c[0] for c in CORPUS])
def test_no_record_reference_or_docket_number_is_ever_an_authority(stem):
    text = (OPINIONS / f"{stem}.txt").read_text()
    auths = build_authorities(text, toa_region=find_toa_region(text)).authorities
    bad = [a.long_cite for a in auths if _NEVER_AN_AUTHORITY.match(a.long_cite)]
    assert bad == []
    # The "Cite as 373 Or 555 (2025)" running header on every page is the
    # opinion's OWN citation, and eyecite tables it as a case. It is the one
    # artifact an opinion has that a brief never will, so it is left alone
    # rather than special-cased -- and pinned here so that a change which
    # starts or stops tabling it is visible.
    own = re.search(r"Cite as (\d+ Or(?: App)? \d+)", text)
    assert own, "every published Oregon opinion carries a Cite as header"
    assert sum(own.group(1) in a.long_cite for a in auths) == 1, own.group(1)


@pytest.mark.parametrize("stem", [c[0] for c in CORPUS])
def test_review_of_an_opinion_says_there_is_no_table_and_stops(stem):
    text = (OPINIONS / f"{stem}.txt").read_text()
    region = find_toa_region(text)
    rv = review(text, build_authorities(text, toa_region=region).authorities, region)
    assert not rv.has_table
    assert rv.total_findings == 0
