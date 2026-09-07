# Test corpus

Six documents. All are public filings or publicly published samples, fetched from
the sources below. PDFs and their `pdftotext -layout` extractions are tracked; the
`.docx` the tool actually marks is rebuilt from the `.txt` at run time via
`toa/build_demo_docx.py` and is gitignored — except `kent-sample.docx`, which is an
authored Word file with no text source.

Regenerate a text extraction with:

```bash
pdftotext -layout input/<stem>.pdf input/<stem>.txt
```

`-layout` matters: plain `pdftotext` reflows differently and changes the numbers
pinned in `tests/test_toa.py`.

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
sentencing guidelines or appellate rules. These four widen that.

Their pinned numbers are **characterization values — current behaviour, not correct
behaviour**. Each documents real gaps against its own printed TOA.

| Stem | Document | Source | Why it's here |
|---|---|---|---|
| `sg-urias` | *Urias-Orellana v. Bondi*, No. 24-777 — U.S. Solicitor General merits brief (Oct. 9, 2025) | `justice.gov/osg/media/1416151/dl?inline` | SG house style omits the section symbol (`8 U.S.C. 1252(b)(4)(B)`), which every statute detector keys on: **0 of ~34 printed statute/regulation entries found**, and the 6 Statutes it does emit are misparses. Also `19 I. & N. Dec.` (BIA reporter), `Acosta, In re` (inverted party), a treaty (`1465 U.N.T.S. 85`), session laws, and `Cases—Continued:` page headers repeated through the printed TOA. |
| `ca-kuciemba` | *Kuciemba v. Victory Woodworks*, No. S274191 — Cal. Supreme Court answer brief on the merits (Aug. 22, 2022) | `supreme.courts.ca.gov` | The whole state-court dimension. California Style Manual puts the year *first* (`Arena v. Owens-Corning (1998) 63 Cal.App.4th 1178`), which is not the Bluebook shape eyecite expects. State reporters (`Cal.2d`–`Cal.5th`, `Cal.App.3d`–`Cal.App.5th`, `So.2d`, `Ark.`), state codes (`Labor Code § 3600`, a section *range*), state regs (`8 CCR section 3205(c)(7)`), a third rule spelling (`Fed. Rules Civ. Proc. 12(b)(6)`), and brief-defined short names in parens (`(Bily)`, `(Brown)`). Also the only input that makes supra resolution print `Unknown overlap case` to stderr. |
| `ca5-criminal` | Appellant's criminal brief — official Fifth Circuit sample | `ca5.uscourts.gov/docs/default-source/sample-briefs/appellant-39-s-criminal-brief.pdf` | Widest category coverage of any single document: CASES / STATUTES / RULES / SENTENCING GUIDELINES / MISCELLANEOUS. Confirms `Fed. R. App. P.` and `Fed. R. Crim. P.` do work; shows `USSG §1B1.8` and the law-review + treatise Miscellaneous entries have no detector. Also `__U.S. __, 136 S.Ct. 1338` (blank pending reporter), `317 Mass. 469, 58 N.E.2d 754` (parallel state cite), in-entry subsequent history (`rev'd en banc on other grounds`), space-separated dot leaders, and ~50 `United States v. X` cases sharing a first party. |
| `kent-sample` | Sample appellate brief (*Kelly v. California*), Chicago-Kent College of Law | `guides.kentlaw.iit.edu/ld.php?content_id=65868850` | The only **authored** `.docx` — every other input is one run per paragraph by construction, so this is the only thing that exercises cross-run marking (60 of its 108 marks are cross-run; everything else scores 0). Its printed TOA is tab-delimited rather than dot-leadered, and entries abut one another, so eyecite's span walks into the row above and mangles 5 cite names. Ships with tracked changes and comments, which the README says to clear first. |

`kent-sample.docx` is tracked (see the `!input/kent-sample.docx` exception in
`.gitignore`) because it is a source document, not a rebuild.
