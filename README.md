# Table of Authorities Auto-Marker

Automatically marks the citations in a Microsoft Word legal brief so Word can
generate a **Table of Authorities (TOA)** — replacing the manual paralegal task of
finding every citation occurrence (including short forms like *id.*, *supra*, and
short case names) and hand-marking each with Word's Mark Citation command
(Alt+Shift+I).

The tool reads a `.docx`, finds and groups every citation, injects Word's own
hidden `TA` field codes at each occurrence, and drops the `TOA` field(s) where the
brief's table belongs. You open the result in Word and press **F9** — Word builds
the table with page numbers, dot leaders, and automatic *passim*.

## How it works

1. **Extract the text** — every paragraph in the body, tables, footnotes and
   endnotes, including runs nested inside hyperlinks (Westlaw/Lexis links) and
   content controls, flattened into one offset-addressable string.
2. **Find + group citations** — [`eyecite`](https://github.com/freelawproject/eyecite)
   (Free Law Project) extracts full and short-form citations and resolves short
   forms back to their parent authority, with character offsets for every occurrence.
3. **Recover what eyecite can't parse** — targeted detectors add district-court
   **docket-number** cases, letter-suffixed **statute** sections (e.g. `§ 1229a`),
   **constitutional** provisions (`U.S. Const. amend. V`), and **rules**
   (`Fed. R. Civ. P. 25(d)`). Freeform authorities (books, dictionaries, settlements)
   are supplied via a manual-add sidecar (`--additional`).
4. **Mark for Word** — each occurrence gets a `w:fldSimple` `TA` field spliced into
   the run (the run's formatting is preserved); one `TOA` field per present category
   is inserted where the brief's existing printed TOA was. The printed table's
   paragraphs are removed, a paragraph carrying a section break is emptied but kept
   so front-matter page numbering survives, and a table of contents is never touched
   (nor do citations that appear in TOC lines get marked). If no `TABLE OF
   AUTHORITIES` heading is found the fields go at the top of the document under a new
   heading, and the console and audit say so loudly. An audit report lists every
   authority, occurrence, merge, and short-form resolution for human review.
5. **Finish in Word** — open the marked `.docx`, `Cmd/Ctrl+A`, `F9`. Page numbers
   only exist after Word paginates, so this one step stays in Word by design.

## Install

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt   # runtime + pytest
```

Or as a package (adds a `mark-toa` console script): `.venv/bin/python -m pip install -e .`

Requires real Microsoft Word (Mac or Windows) for the final F9 table build.
> Note: Word for Mac only indexes `TA` marks written as `w:fldSimple` (not complex
> `w:fldChar` fields) — see `LEARNINGS.md`.

## Usage

```bash
# Mark a brief and generate the audit report
.venv/bin/python mark_toa.py path/to/brief.docx

# Match a specific attorney's table: skip declaration-context docket cites
.venv/bin/python mark_toa.py path/to/brief.docx --exclude-declaration-dockets

# Add freeform authorities the parser can't detect (books, dictionaries, etc.)
.venv/bin/python mark_toa.py path/to/brief.docx --additional extra.txt

# Brief already part-marked by hand (Alt+Shift+I)? Clear those marks first,
# or Word for Windows indexes both sets and tables every authority twice.
.venv/bin/python mark_toa.py path/to/brief.docx --strip-existing-marks
```

Outputs `out/<brief>-marked.docx` (open in Word, then F9) and
`out/<brief>-audit.md` (the human-review report).

### Manual-add sidecar (`--additional`)

One authority per line, pipe-delimited: `CATEGORY | LONG_CITE | LOCATE_STRING`

```
Other Authorities|Ernst Fränkel, The Dual State (Oxford U. Press 1941)|Fränkel
```

The tool marks every body occurrence of `LOCATE_STRING`; anything it can't locate is
flagged in the audit for the operator.

## Input format

The tool marks an editable **`.docx`** (not PDF, not legacy `.doc`). Accept all
tracked changes first (deleted tracked text is ignored, but inserted tracked text and
comments are best resolved before marking). The demo inputs here were rebuilt from
public court-filing PDFs via `pdftotext`, which introduces reflow artifacts an
authored `.docx` won't have.

The printed Table of Authorities is located by a whole-line `TABLE OF AUTHORITIES`
heading followed by the first body heading (`INTRODUCTION`, `PRELIMINARY STATEMENT`,
`ARGUMENT`, `STATEMENT OF FACTS`, ...), so a table-of-contents entry such as
`TABLE OF AUTHORITIES ..... iii` is never mistaken for the heading.

## Accuracy is assist, not replace

A wrong or missing authority in a filing is a real problem, so the tool is built to
be **checked, not trusted blind**. Every run produces an audit report — verify it the
way you'd proofread a hand-built table. Validated on two real federal briefs at
**100% recall** of their tabled authorities (see `out/*-validation.md`).

## Layout

```
mark_toa.py            CLI entry point (run_pipeline is reusable from tests)
input/                 test corpus + provenance (input/README.md)
toa/                   library
  authority.py         the Authority row model shared by every detector
  classify.py          category labels + Word category numbers
  fields.py            Word TA/TOA field builders (fldSimple)
  extract.py           docx text extraction (body/tables/footnotes/hyperlinks),
                       offset->run mapping, printed-TOA region finder
  model.py             eyecite pipeline, same-case merging, detector assembly
  docket.py            docket-number case detector
  statute.py           letter-suffixed statute detector
  constitution.py      constitutional-provision detector
  rules.py             federal-rule detector
  additional.py        manual-add sidecar loader
  inject.py            TA/TOA insertion + printed-TOA replacement
  audit.py             human-review report
tests/                 pytest suite (unit, end-to-end on the two sample briefs,
                       and a characterization baseline on four wider-corpus docs)
spikes/                de-risk experiments (eyecite recall, minimal Word field)
```

## Tests

```bash
.venv/bin/python -m pytest
```

The end-to-end tests rebuild the two sample briefs from `input/*.txt` and pin the
authority / mark counts reported in `FEASIBILITY.md` and `out/*-validation.md`.

## License

MIT (see `LICENSE`). Dependencies are permissively licensed: `eyecite` (BSD-2),
`python-docx` (MIT).
