# Test corpus

Twenty-three briefs, plus ten Oregon appellate opinions under `or-opinions/` that
serve a different purpose (see "Oregon opinions" below). Most are public filings or
publicly published samples, fetched from the sources below. PDFs and their `pdftotext -layout` extractions are tracked; the
`.docx` the tool actually marks is rebuilt from the `.txt` at run time via
`toa/build_demo_docx.py` and is gitignored — except the three authored Word files
(`kent-sample.docx`, `mjma-response.docx`, `mjma-response-notoa.docx`), which are
source documents with no text to rebuild from.

`mjma-response*.docx` is a publicly filed brief in its original Word form, with the
citations marked by hand. The tool is fully local — nothing in this pipeline uploads a document.

Regenerate a text extraction with:

```bash
pdftotext -layout input/<stem>.pdf input/<stem>.txt
```

`-layout` matters: plain `pdftotext` reflows differently and changes the numbers
pinned in `tests/test_toa.py`.

## Ground truth (`mjma-response`)

The strongest validation the tool has. *M-J-M-A- v. Wamsley*, petitioners' response
in opposition to dismissal — a **filed brief, authored in Word**, hand-marked with
Alt+Shift+I, whose TOA fields still carry the table **Word itself built** from that
marking. Every other document here is scored against a printed table scraped out of a
PDF; this one is scored against Word's own output.

| | Tool vs Word's table |
|---|---:|
| Cases | 63/63 |
| Statutes | 5/5 |
| Rules | 4/4 |
| Regulations | 1/1 |
| Treatises | 1/1 (via `--additional`) |
| **Total** | **74/74** |

`Wilkinson v. Dotson, 544 U.S.74 (2005)` was the one miss until L21: the brief
prints the citation with no space after `U.S.`, which eyecite cannot parse, and
`find_citations` now repairs that on a copy and maps the spans back. The tool
also surfaces ~10 body cites the human never tabled.

Two variants are tracked:

- **`mjma-response.docx`** — as filed, printed table intact.
- **`mjma-response-notoa.docx`** — the same brief with the table deleted by hand and
  the marks left in place. The only case exercising the **no-heading fallback**: the
  region comes back None, the fields land at the start of the document and the run
  warns. Rules drops 4 -> 3, because the deleted table carried a rule cite the body
  only ever gives in short form (`Rule 12(b)`).

Both carry 132 pre-existing complex-field TA marks, so both are run with
`--strip-existing-marks` (see `LEARNINGS.md` L9 — without it, Word for Windows tables
every authority twice). They are also the only inputs with citations in **footnotes**;
7 of 148 marks land there, which is what exposed the round-trip gap in L10.

`input/mjma-response-additional.txt` supplies the one treatise:

```
Other Authorities|Paul D. Halliday, Habeas Corpus: From England to Empire (2010)|Halliday
```

## Reference briefs (`test_end_to_end_sample_brief`)

These two are the tool's accuracy evidence, validated to 100% recall of their own
printed tables of authorities (see `out/clear-reply-validation.md`).

| Stem | Document | Source |
|---|---|---|
| `brief` | *M-J-M-A- v. Hermosillo*, No. 6:25-cv-02011-MTK (D. Or.) Dkt. 61 — plaintiffs' PI motion | Innovation Law Lab filing |
| `clear-reply` | *Clear Clinic v. Noem*, No. 6:25-cv-01906-AA (D. Or.) Dkt. 77 — plaintiffs' PI reply | Innovation Law Lab filing |

Both carry a `-additional.txt` manual-add sidecar for the freeform Other Authorities
(a book, a settlement agreement, a dictionary) that no citation parser detects.

## Generalization corpus (`test_end_to_end_generalization_baseline`)

The two reference briefs are near-duplicates as *test inputs*: same court, same firm,
same practice area, same posture, both rebuilt from PDF, and between them an
all-federal reporter set (`U.S.`, `F.2d/3d/4th`, `F. Supp.`–`F. Supp. 3d`, `WL`) with
no state reporters, state codes, parallel cites, law reviews, legislative history,
sentencing guidelines or appellate rules. These nineteen widen that.

Their pinned numbers are **characterization values — current behaviour, not correct
behaviour**. Each documents real gaps against its own printed TOA.

| Stem | Document | Source | Why it's here |
|---|---|---|---|
| `sg-urias` | *Urias-Orellana v. Bondi*, No. 24-777 — U.S. Solicitor General merits brief (Oct. 9, 2025) | `justice.gov/osg/media/1416151/dl?inline` | SG house style omits the section symbol (`8 U.S.C. 1252(b)(4)(B)`), which eyecite keys on; `statute.find_bare_law_citations` now recovers them — **14/14 printed sections** (the table lists 34 *entries* because it itemises subsections; the tool groups by section, as it does for `§ 1229a`). The 6 session-law "Statutes" eyecite emits (`Pub. L. No. 104-208,`) are still misparses. Also `19 I. & N. Dec.` (BIA reporter), `Acosta, In re` (inverted party), a treaty (`1465 U.N.T.S. 85`), session laws, and `Cases—Continued:` page headers repeated through the printed TOA. |
| `ca-kuciemba` | *Kuciemba v. Victory Woodworks*, No. S274191 — Cal. Supreme Court answer brief on the merits (Aug. 22, 2022) | `supreme.courts.ca.gov` | The whole state-court dimension. California Style Manual puts the year *first* (`Arena v. Owens-Corning (1998) 63 Cal.App.4th 1178`), which is not the Bluebook shape eyecite expects. State reporters (`Cal.2d`–`Cal.5th`, `Cal.App.3d`–`Cal.App.5th`, `So.2d`, `Ark.`), state codes (`Labor Code § 3600`, a section *range*), state regs (`8 CCR section 3205(c)(7)`), a third rule spelling (`Fed. Rules Civ. Proc. 12(b)(6)`) — all now detected, **10/10** against its printed table — and brief-defined short names in parens (`(Bily)`, `(Brown)`). Also the only input that makes supra resolution print `Unknown overlap case` to stderr. |
| `ca5-criminal` | Appellant's criminal brief — official Fifth Circuit sample | `ca5.uscourts.gov/docs/default-source/sample-briefs/appellant-39-s-criminal-brief.pdf` | Widest category coverage of any single document: CASES / STATUTES / RULES / SENTENCING GUIDELINES / MISCELLANEOUS. Confirms `Fed. R. App. P.` and `Fed. R. Crim. P.` do work; `USSG §1B1.8` and kin are now detected (**3/3**, tabled under Other Authorities); the law-review + treatise Miscellaneous entries remain sidecar territory. Also `__U.S. __, 136 S.Ct. 1338` (blank pending reporter), `317 Mass. 469, 58 N.E.2d 754` (parallel state cite), in-entry subsequent history (`rev'd en banc on other grounds`), space-separated dot leaders, and ~50 `United States v. X` cases sharing a first party. |
| `kent-sample` | Sample appellate brief (*Kelly v. California*), Chicago-Kent College of Law | `guides.kentlaw.iit.edu/ld.php?content_id=65868850` | The only **authored** `.docx` — every other input is one run per paragraph by construction, so this is the only thing that exercises cross-run marking (60 of its 108 marks are cross-run; everything else scores 0). Its printed TOA is tab-delimited rather than dot-leadered, which is what drove the entry-boundary work in `model.snap_to_toa_entry`. Ships with tracked changes and comments, which the README says to clear first. Its one constitutional cite sits under CONSTITUTIONAL PROVISION INVOLVED, which the region finder now treats as body, so it is marked and Word builds the section (L16). |

### Oregon

The first target users file in Oregon, so the corpus carries Oregon weight deliberately — fifteen
documents beyond the two D. Or. reference briefs, covering both the federal district
court and the state appellate courts, plus the ten opinions under `or-opinions/`.

Oregon citation style **drops the periods** in reporter abbreviations: `316 Or 499,
853 P2d 798 (1993)`, `113 Or App 216`, and even `443 US 307, 99 S Ct 2781, 61 L Ed 2d
560 (1979)` for federal cites. eyecite handles all of that — both OJD samples hit 100%
case recall with parallel cites kept in a single row.

`ORS 19.010(1)` and `ORCP 21 A(8)` carry no section symbol and no title/section
split, so eyecite returns nothing for them; `toa/oregon.py` now recovers ORS
(Statutes) and ORCP / ORAP / UTCR (Rules) with a targeted detector, scoring 3/3 and
4/4 against the two OJD printed tables. ORS groups by section with subsections
dropped, as `statute.py` does for `§ 1229a`; the rules keep the full cite, as
`rules.py` does, because the printed tables list `ORCP 21 A(8)` as the entry.

A scan of 1,602 Oregon appellate opinions (`outreach/oregon-opinions/`, L28) then
showed five more families the detector could not see, each in one opinion out of
every seven or eight: **OEC** (`OEC 803(18a)(b)`, Rules, full cite kept like ORCP),
**OAR** (`OAR 660-004-0040(7)`, Regulations, grouped by rule number like C.F.R.),
**Or Laws** (`Or Laws 2017, ch 529, § 26`, Statutes, by year/chapter/section),
**Or Const** (`Or Const, Art I, § 9` and the far more common prose form `Article I,
section 9[, of the Oregon Constitution]`, both folded into the Style Manual row;
`Art VII (Amended)` kept distinct), and **US Const** in the same no-period style
(`US Const, Amend VI`). `toa/review.py` gained matching identities so a table row in
any of those forms can be found in the body. The ten Court of Appeals briefs below
were chosen to carry them.

| Stem | Document | Source | Why it's here |
|---|---|---|---|
| `or-sample-civil` | Sample acceptable appellant's opening brief, civil (Aug. 2015) | `courts.oregon.gov/courts/appellate/samples/` | Official OJD sample, so it is what Oregon practitioners are told to imitate. Oregon reporter style, `ORS 19.010(1)`, `ORS 30.265(1)`, `ORCP 21 A(8)` — all now detected. Its printed table nests under an `INDEX` heading rather than standing alone. |
| `or-sample-criminal` | Sample acceptable appellant's opening brief, criminal (Aug. 2015) | same | The criminal counterpart: 4 ORS sections (all detected), and a Miscellaneous entry citing Criminal Law Revision Commission commentary — legislative history, which nothing detects. |
| `or-coa-knox` | *Knox v. GenX Clothing*, No. A130874 — Oregon Court of Appeals opening brief | State of Oregon Digital Collection, `cdm17027.contentdm.oclc.org` collection `p17027coll8` | A real, **scanned-then-OCR'd** brief — the only one in the corpus. OCR noise between entries, `A/co` for `Alco`, a triple parallel cite (`188 Or 434, 214 P2d 993, 216 P2d 269`), `rev den` subsequent history, and three dot-leader styles in one table (solid, spaced, none). Its real lesson is the **wrapped entry**: party name on its own line, cite on the next, which is the standard Oregon appellate format and defeats backward snapping — 14 of its 17 rows come out as bare reporter cites with no case name. See the note below. |
| `dor-pcun-opp` | *PCUN v. Noem*, No. 6:25-cv-00699-AA (D. Or.) Dkt. 63 — plaintiffs' opposition to MTD | `innovationlawlab.org` | Same firm as the reference briefs but a different case and subject matter (First Amendment / RFRA rather than detention), so it tests the same house style against a different authority set. |
| `dor-pcun-mtd` | *PCUN v. Noem* Dkt. 51 — defendants' motion to dismiss | same | Written by the **U.S. Attorney's office for the District of Oregon** — the only government-authored brief in the corpus, and the only place a defence-side citation habit is exercised. Pairs with `dor-pcun-opp` as both sides of one case. |

#### Ten Oregon Court of Appeals briefs (L28)

All from the State of Oregon Law Library's Court of Appeals brief collection
(`cdm17027.contentdm.oclc.org`, collection `p17027coll8`; download by item id as
shown at the end of this file). All are text-based e-filed PDFs, 2018–2022, each with
a printed table under a `TABLE OF AUTHORITIES` heading. Every one reviews with **zero
false findings** and is pinned in both the generalization and the review-accuracy
tests. Six are criminal, because that is what the Oregon appellate docket is; the
other four were picked for OAR density.

| Stem | Item | Document | Why it's here |
|---|---|---|---|
| `or-coa-williams` | 124673 | *State v. Williams*, A168472 — OPDS opening brief (2022) | `OEC 103(1)`, `608`, `608(2)`, `609`; `Or Const, Art I, §§ 11, 12` from prose; `US Const, Amend V/VI/XIV`; two treatise rows (Proffatt, Blackstone) that stay sidecar territory. One unmappable mark: the `ORAP 5.05` cite in the certificate of compliance, split across a block boundary by pdftotext. |
| `or-coa-baez` | 124881 | *State v. Baez*, A167711 — OPDS opening brief (2021), 70 pp. | The longest brief in the corpus. Abbreviates `Or Const, Art VII (Amended), Sect 3`, which is why the detector reads `Sect`. Five OEC rules. Same unmappable certificate cite. |
| `or-coa-lyons` | 124899 | *State v. Lyons*, A167796 — DOJ answering brief (2021) | Respondent-side house style. `OEC 404(2)(b)`, `Or Laws 2019, ch 635, § 3`. The table lists `US Const, Amend VI` and `XIV` but the body only ever says "Sixth Amendment", so Constitutional Provisions earns no section (L16). |
| `or-coa-perrodin` | 124637 | *State v. Perrodin*, A169186 — DOJ answering brief (2021) | All five Word categories live in one 21-page brief: `OAR 213-012-0020` (sentencing guidelines) under Regulations, `Or Const, Art I, § 9` from prose. |
| `or-coa-tate` | 34108 | *State v. Tate*, A164912 — opening brief (2021) | Writes `Article I, section 9` in prose 31 times; six constitutional rows including `US Const, Amend IV/V/XIV`. |
| `or-coa-urban-renewal` | 124869 | *Urban Renewal Comm. of Oregon City v. …*, A167583 — opening brief (2022) | The only civil brief. Its table uses unicode-ellipsis leaders and lists a city charter (`Oregon City Charter §21(a)`) and a division-level `OAR Chapter 150, Div. 457`, neither of which anything parses; 13 missing / 14 page findings, none false. |
| `or-coa-barkers` | 36951 | *Barkers Five, LLC v. LCDC*, A167937 — answering brief (2019) | Land use. Five `OAR 660-027` rules and `Or Laws 2014, ch 92`. The body cites statutes as a range (`ORS 195.137 through 195.145`) and rules by division (`OAR c. 660, div. 027`) where the table itemises them, so six rows read as uncited — a reviewer limit, not a detector one. |
| `or-coa-1000friends` | 35982 | *1000 Friends of Oregon v. Jackson County*, A166360 — combined answering and cross-opening brief (2018) | Land use, 70 OAR occurrences. The table's `OAR 660-004-022(3)(c)` is the author's typo (a digit short) and its Statewide Planning Goals (`Goal 3`, `Goal 14`) are not citations. |
| `or-coa-marsh` | 33318 | *Marsh v. SAIF*, A164403 — opening brief (2019) | Workers' compensation. `OAR 436-060` and `438-006` rules; chapter-level rows (`OAR 436, Division 60`, `ORS Chapter 656`) that nothing parses. |
| `or-coa-pena` | 34363 | *Pena v. Travelers Insurance Co.*, A164924 — reply brief (2018) | The shortest real filing in the corpus (19 pp.) and the only reply brief. Four `OAR 436-030/035` rules. |

### Oregon opinions (`or-opinions/`, `tests/test_oregon_opinions.py`)

Ten published opinions of the Oregon Supreme Court and Court of Appeals, 2024–2026,
drawn from the 1,602-opinion corpus under `outreach/oregon-opinions/`. **An opinion is
not a brief**: it has no table of authorities, so there is no ground truth and these
are not accuracy tests. They are the opposite check. An opinion is denser with
citations than any brief (23 rows per opinion across the corpus), it is full of things
that look like citations and are not — record references, `A123456` docket numbers,
`Cite as 373 Or 555 (2025)` running headers — and it uses every Oregon family in one
document. The fixture pins that dense Oregon text marks without crashing or leaving
marks unmappable, that the no-table path behaves (fields at the top, review reports no
table and stops), and that no record reference or docket number becomes an authority.

Two Supreme Court opinions (one criminal, one civil), eight Court of Appeals: two
criminal, two civil, two agency (land use; DHS licensing), one workers' compensation,
one parole. Chosen for OEC, OAR, Or Laws and Or Const density; pinned counts are
characterization values. PDFs and `pdftotext -layout` extractions are tracked like
the rest of the corpus.

The one artifact an opinion has that a brief never will: the `Cite as 340 Or App 80
(2025)` running header on every page is the opinion's own citation, and eyecite
tables it as a case. It is left alone — no brief carries a "Cite as" header — and the
fixture records it rather than asserting it away.

#### Wrapped printed-TOA entries are the standard Oregon format

`model.snap_to_toa_entry` recovers a party name eyecite cut mid-way, but
`_is_name_only` refuses to snap backward across a line break, because on a
multi-page table that would pull in page numbers and running headers. On the two
OJD samples every entry fits one line, so this never bites. On a real Oregon
appellate brief every entry wraps:

```
Bella v. Aurora Air, Inc.,
      279 Or 13, 17-18, 566 P2d 489 (1977)          9, 14
```

This was the largest name-fidelity gap in the tool, and it was Oregon-shaped.
**Closed in L25.** Two causes, neither of them the one the note above assumed:
this table aligns its page column with spaces rather than dot leaders, so no
entry boundary was found at all and every row snapped back to the heading; and
the name-recovery guard refused to cross any line break, which is the normal
shape of an Oregon entry. Four-or-more spaces now count as a leader inside the
printed-TOA region, and a wrapped name may cross up to two line breaks provided
no digit intervenes -- the digit test is what actually keeps a neighbouring
entry out (see `LEARNINGS.md` L8 for why the guard exists, and L25 for what
replaced it). Named cases on `or-coa-knox` went from 3 of 22 to 11, matched
rows from 7 to 17, and its false findings from 10 to none.

The two brief collections in the Oregon Digital Collection hold **4,450** Supreme Court
and **41,824** Court of Appeals briefs, all public PDFs, if more Oregon material is
wanted later. Query them through the ContentDM API:

```bash
# list collections
curl 'https://cdm17027.contentdm.oclc.org/digital/bl/dmwebservices/index.php?q=dmGetCollectionList/json'
# download one item (p17027coll7 = Supreme Court, p17027coll8 = Court of Appeals)
curl -L -o brief.pdf 'https://cdm17027.contentdm.oclc.org/digital/api/collection/p17027coll8/id/<dmrecord>/download'
```

Beware: many entries are full combined records (brief + excerpt of record +
appendices) running 400-900 pages, and pre-2000 items are scans without a usable text
layer. Check `pdfinfo` page count and `pdftotext | wc -c` before adopting one.

`kent-sample.docx` is tracked (see the `!input/kent-sample.docx` exception in
`.gitignore`) because it is a source document, not a rebuild.
