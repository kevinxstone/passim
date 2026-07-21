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

1. **Find + group citations** — [`eyecite`](https://github.com/freelawproject/eyecite)
   (Free Law Project) extracts full and short-form citations and resolves short
   forms back to their parent authority, with character offsets for every occurrence.
2. **Recover what eyecite can't parse** — targeted detectors add district-court
   **docket-number** cases, letter-suffixed **statute** sections (e.g. `§ 1229a`),
   **constitutional** provisions (`U.S. Const. amend. V`), and **rules**
   (`Fed. R. Civ. P. 25(d)`). Freeform authorities (books, dictionaries, settlements)
   are supplied via a manual-add sidecar (`--additional`).
3. **Mark for Word** — each occurrence gets a `w:fldSimple` `TA` field; one `TOA`
   field per present category is inserted where the brief's existing printed TOA was
   (its old body is removed). An audit report lists every authority, occurrence, and
   short-form resolution for human review.
4. **Finish in Word** — open the marked `.docx`, `Cmd/Ctrl+A`, `F9`. Page numbers
   only exist after Word paginates, so this one step stays in Word by design.

## Install

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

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
tracked changes and clear comments first — they break text extraction. The demo
inputs here were rebuilt from public court-filing PDFs via `pdftotext`, which
introduces reflow artifacts an authored `.docx` won't have.

## Accuracy is assist, not replace

A wrong or missing authority in a filing is a real problem, so the tool is built to
be **checked, not trusted blind**. Every run produces an audit report — verify it the
way you'd proofread a hand-built table. Validated on two real federal briefs at
**100% recall** of their tabled authorities (see `out/*-validation.md`).

## Layout

```
mark_toa.py            CLI entry point
toa/                   library
  fields.py            Word TA/TOA field builders (fldSimple)
  extract.py           docx text extraction + offset->run mapping
  model.py             authority grouping, dedup, verbatim long-cite
  classify.py          category classification
  docket.py            docket-number case detector
  statute.py           letter-suffixed statute detector
  constitution.py      constitutional-provision detector
  rules.py             federal-rule detector
  additional.py        manual-add sidecar loader
  inject.py            TA/TOA insertion + printed-TOA replacement
  audit.py             human-review report
tests/                 pytest suite
spikes/                de-risk experiments (eyecite recall, minimal Word field)
```

## Tests

```bash
.venv/bin/python -m pytest tests/ -q
```

## License

MIT (see `LICENSE`). Dependencies are permissively licensed: `eyecite` (BSD-2),
`python-docx` (MIT).
