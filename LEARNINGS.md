# TOA POC — Learnings

## L1. Word for Mac indexes TA marks ONLY as `w:fldSimple`, not complex fields (verified 2026-07-20)

> **CORRECTED 2026-09-07 — see L15.** The conclusion below was wrong. The complex
> form in this spike failed to index because its field-code runs carried
> `<w:vanish/>`, not because it was complex. Word's own complex form (no rPr on
> the code runs) indexes fine, and is now the tool's only encoding. `fldSimple`
> also hangs Word on any document authored in Word (L14). Kept as written for
> the history of how the wrong rule was reached.

**The load-bearing discovery of the B1 spike.**

A Table-of-Authorities entry (`TA`) mark can be encoded two ways in OOXML:

- **Complex field:** `w:fldChar` begin → `w:instrText` → `w:fldChar` end (three runs).
- **Simple field:** a single `w:fldSimple` element with the field code in its `w:instr` attribute.

**Word for Mac does NOT pick up the complex-field form** for TA marks — the `TOA`
field evaluates to *"No table of authorities entries found."* The **`w:fldSimple`
form IS indexed correctly** (renders the category heading, entry, dot leader, and
page number).

Proven by `spikes/diagnostic.py`, which put three TA marks in one doc:
`AAA` (complex, `\c 1`), `BBB` (fldSimple), `CCC` (complex, `\c "1"`). After
updating the TOA in Word for Mac, **only `BBB Simple v. Test` appeared.**

The `TOA` field itself works fine as a **complex** field — only the `TA` marks
must be `fldSimple`.

### Canonical TA encoding (use this)

```xml
<w:fldSimple w:instr=' TA \l "Long Cite, 200 U.S. 2 (2002)" \s "Short Cite" \c 1 '>
  <w:r><w:rPr><w:vanish/></w:rPr><w:t></w:t></w:r>
</w:fldSimple>
```

Builder: `spikes/minimal_field.py :: ta_field_simple()`.

### Mac vs Windows flag (per operator request 2026-07-20)

- **Mac path (implemented now):** `fldSimple` TA marks. Confirmed indexed.
- **Windows path (deferred):** Windows Word is generally more permissive and likely
  indexes both forms, but this is unverified. `fldSimple` is the safer cross-platform
  default, so the Mac path should also work on Windows; keep a `--platform mac|windows`
  flag in the real tool (B4) so the encoding can diverge if Windows testing ever shows
  a difference. Default: `mac`/`fldSimple`.

## L2. `w:updateFields` has a required schema position

Inserting `<w:updateFields w:val="true"/>` at the top of `settings.xml` (before
`zoom`) is schema-invalid and causes a Word repair prompt. It must sit just before
`compat` (after `savePreviewPicture`). Handled by `set_update_fields()` via the
`_AFTER_UPDATE_FIELDS` ordered-insert set.

## L3. On-open field update may skip the TOA on Mac

Word for Mac's "update fields on open" prompt does not reliably update `TOA`/index
fields. The table must be updated explicitly: click the field → `fn+F9`, or
right-click → Update Field. For the demo, keep a visible cached placeholder in the
TOA field result so it can be found and clicked.

## L5. End-to-end CONFIRMED on the real brief (2026-07-20)

> **Re-confirmed 2026-09-08, independently by the operator,** after the encoding
> reversal (L15) and ~1,500 lines of change: 80 tests, `verify_marked` clean on
> all four outputs, and `verify_in_word` on the M-J-M-A- Word brief building all
> five tables — 84 entries. The numbers below are the July baseline on the
> python-docx rebuild; the authoritative current check is L15.

`mark_toa.py input/brief.docx` -> Word built a full, correct Table of Authorities:
Cases alphabetized with page numbers + dot leaders, `passim` auto-applied to Escobar
Molina + Ramirez Ovando, multi-page refs collapsed per authority. 93 marks, 50
authorities (47 Cases / 2 Statutes / 1 Reg), 47 occurrences correctly skipped inside
the printed-TOA region.

### Refinement backlog (mostly reflow artifacts; improve on an authored .docx)

1. **Name artifacts from PDF reflow** — "City  Los Angeles" (dropped "of"),
   "Am. Beverage Ass'" (truncated "Ass'n"), "League  Wilderness Defs." These come from
   `eyecite` plaintiff/defendant metadata on reflowed text; an authored .docx should be
   cleaner. If not, add a long_cite cleanup pass. (P3, cosmetic — grouping is correct.)
2. **Pincite parsed as a duplicate authority** — *Bennett v. Spear* 520 U.S. 154 vs 178
   (178 is a pincite of the 154 case). Add same-case pincite merge in model.py
   (merge FullCaseCitations sharing volume+reporter+party where the second page is a
   pincite). (P2, genuine tool refinement — creates a duplicate TOA row.)
3. **~16 `Id.` unresolved** — reflow loses body/footnote interleaving so some `Id.`
   antecedents can't be found; they route to manual review in the audit. Better on an
   authored .docx that preserves footnote structure + real ordering. (P2.)
4. **Category coverage** — currently Cases/Statutes/Regulations emitted; add
   Constitutional/Rules/Other only when present. "Other Authorities" (books,
   settlements) aren't reporter citations so eyecite won't find them -> manual add step.

## L4. Footnotes must be built by hand

A blank `python-docx` document has no footnotes part. Adding a footnote requires
creating `word/footnotes.xml` (with the mandatory `separator` id=-1 and
`continuationSeparator` id=0 footnotes), registering its content-type override, and
wiring the relationship + a `w:footnoteReference` in the body. See
`add_footnote_with_ta()`. TA marks inside footnotes are indexed by the body TOA.

## L6. A table of contents that lists the TOA will fool a substring heading match (2026-09-06)

The CLEAR reply brief's TOC carries the line `TABLE OF AUTHORITIES ..... iii` forty
lines before the real heading. Matching the heading by `"table of authorities" in
paragraph.text` picked the TOC entry, and the printed-TOA replacement then deleted
every TOC line plus the real heading and dropped the live TOA fields under the TOC
entry. The MJMA brief was unaffected only because its TOC has no TOA line.

Rules now in `extract.find_toa_region`:

- headings match as **whole lines** (no dot leaders / page numbers);
- when several candidates precede a body heading, the **last** one is the heading;
- the region carries a separate **front-matter skip span** (from a preceding TOC
  heading to the first body heading) so statute cites inside TOC lines
  (`Defendants are wrong about 8 U.S.C. § 1252(f) ..... 4`) never earn a TA mark on
  page ii, while only the printed TOA itself is replaced;
- a paragraph holding `w:sectPr` inside the replaced range is emptied, not removed,
  so the front-matter section (roman-numeral pages) survives.

## L7. `Paragraph.runs` hides hyperlinked citations

python-docx's `Paragraph.runs` only returns direct `w:r` children. Runs inside
`w:hyperlink` (what Westlaw / Lexis add-ins wrap every cite in), `w:ins`, `w:sdt`
and `w:smartTag` are invisible, so those citations never reached eyecite. Extraction
now walks every `w:r` under each paragraph (attributing text-box runs to their own
inner paragraph, skipping `w:del` and `mc:Fallback`), and also walks the footnotes
and endnotes parts, which python-docx exposes only as opaque blobs
(`extract.note_parts` / `commit_parts`).

## L8. eyecite anchors a cluster on the printed-TOA row, not the body cite (2026-09-06)

`resolve_citations` anchors a resolved cluster on its FIRST full citation. In a brief
that carries a printed Table of Authorities the first occurrence is the *table row*,
so `case_long_cite` reads the table, not the body — and inside a table, entries abut
one another with nothing between them but dot leaders and a page number. `full_span()`
therefore lands in the wrong row **in both directions**:

- **too far left** — the bleed. Payne came out as `Md., 486 U.S. 367 (1988) 5 Payne v.
  Tennessee. 501 U.S. 808 (1991)`; CLEAR's Exodus row absorbed Escobar Molina's court
  and date plus a dot-leader page list.
- **too far right** — the truncations. eyecite starts the span at the *second* party
  and `extend_party_name` stops at `" v. "`, so `FDA v. Alliance for Hippocratic
  Medicine` tabled as `Alliance for Hippocratic Medicine`.

Both are one root cause, fixed by `model.snap_to_toa_entry`.

### What actually delimits a printed-TOA entry

`(dot leaders | tab) + page reference + line break` — the same shape in all six briefs
in `input/` (solid `......`, spaced `.. . . . .`, or a tab; `5`, `26-29`, `5, 9, 32, 36`,
or `passim`). **All three parts are required.** Matching a bare digit run instead cut
every California entry in half (California style puts the year first: `Arena v.
Owens-Corning Fiberglas Corp. (1998) 63 Cal.App.4th 1178`), and also broke
`-- F. Supp. 3d --, 2025 WL 3465518` and CA5's in-entry subsequent history.

### Snapping forward is safe; snapping backward needs a guard

Forward (dropping a bled-in previous entry) is unconditional. Backward (recovering a
party name) is guarded by `_is_name_only`: **no digits and no line break** between the
entry start and the span start.

- Digits — pdftotext joins two entries onto one line often enough that crossing them
  swallows the entry ahead. Without the guard, Exodus absorbed the whole Escobar
  Molina entry and the `_merge_case_pincites` substring rule then collapsed the two
  authorities into one row: a silent **recall** loss, much worse than a cosmetic one.
- Line breaks — a multi-page printed table interleaves page numbers, running headers
  and repeated category headings between entries, and those went straight into the
  long cite (`iii TABLE OF AUTHORITIES CASES PAGE Burns v. United States, ...`).

Accepted cost: `U.S. v. $100,348.00 in U.S. Currency` stays truncated (the
dollar-amount party trips the digit guard), and wrapped party names are not recovered
backward. Both are strictly better than the alternative.

**Test the boundary logic against the region, not a brief:** the `_toa_doc` helper in
`tests/test_toa.py` builds a two-entry table so each leader style is a parametrized
case, which is how the California year-first regression was caught.

## L9. Complex-field TA marks DO build a table — L1 is Mac-specific (2026-09-06)

A filed brief (`input/mjma-response.docx`) arrived hand-marked with
Alt+Shift+I: **132 complex-field TA marks, zero fldSimple**. Its TOA fields still
carry a fully-built cached result — 75 entries across Cases / Statutes / Rules /
Treatises / Regulations, with dot leaders and page numbers.

So the complex form **is** indexed by whatever Word built that brief. L1 anticipated
this ("Windows Word is generally more permissive and likely indexes both forms, but
this is unverified") — it is no longer unverified. L1's Mac finding stands, proven by
`spikes/diagnostic.py`; what does not generalise is the unqualified claim that complex
TA marks never work. Keep emitting `fldSimple`: it is the form that works on both.

### The consequence: double-marking is a real hazard, not a theoretical one

Marking an already-hand-marked brief stacks our marks on top of the author's. On Mac
only ours index and the table looks right; **on Windows both index and every authority
is tabled twice.** This is not an edge case — a brief arrives part-marked whenever a
paralegal started the job by hand, which is exactly the customer we are selling to.

`--strip-existing-marks` removes both encodings before stamping. It must run BEFORE
`extract_runs`, since removing elements moves every offset `run_index` is built from.
Only TA fields go; TOC, PAGEREF and HYPERLINK are left alone, and a nesting counter
stops a PAGEREF inside a TOC being mistaken for the end of an enclosing field.
Verified on the M-J-M-A- brief: 129 removed, 148 of ours stamped, TOC/PAGEREF/HYPERLINK
counts unchanged.

## L10. Marks in footnotes were never round-trip tested

`_ta_instrs` in the test suite walked only `doc.element.body`, so the "every mark
survives save/reopen" assertion silently skipped footnotes. Nothing caught it because
every earlier corpus document is a `pdftotext` rebuild, which flattens footnotes into
body text. The M-J-M-A- brief is the first authored input with real footnote citations —
7 of its 148 marks live there — and it made the helper under-count. Fixed to walk the
notes parts as well, which strengthens the assertion for every document.

## L11. LibreOffice cannot stand in for the Word check (verified 26.8, 2026-09-07)

Tempting, because it is scriptable and headless. It does not work.

`soffice --headless --convert-to pdf out/brief-marked.docx` produces a PDF with
`>>> click + fn+F9 to build <<<` where the table belongs. Converting to flat ODF
instead shows why: LibreOffice preserves the field codes verbatim — 106 `TA \l` and
4 `TOA \h` survive the round trip — but emits **no index element of any kind**
(`text:alphabetical-index` 0, `bibliography` 0). It is carrying them as opaque
unknown fields. There is no Table of Authorities index type in LibreOffice, so there
is nothing to update; explicitly updating fields would not help.

So the verification splits, and only one half automates:

- **structural** — encoding, category coverage, `\l` uniqueness, `updateFields`:
  fully checkable, now in `verify_marked.py` and covered by a test;
- **"does Word build the table?"** — needs real Word, `Cmd+A` then `fn+F9`.

Re-run the manual half only when `toa/fields.py` or the injection path changes;
`verify_marked.py` covers the rest on every run.

## L12. Word for Mac IS scriptable — the F9 step can be automated (2026-09-07)

Word 16.112 exposes a `table of authorities` class and an `update` command over
AppleScript, so the build step does not need a human keystroke:

```applescript
tell application "Microsoft Word"
    set display alerts to alerts none
    set d to open file name inPath
    repeat with t in (get tables of authorities of d)
        update t
    end repeat
    return content of (text object of (item 1 of (get tables of authorities of d)))
end tell
```

The built table can be read straight back, so the check is fully automatic.
`verify_in_word.py` wraps this. Verified: `brief` builds 57 entries across 4
categories (with `passim` on Escobar Molina and Ramirez Ovando, matching L5),
`clear-reply` builds 90 across all 6 in the right order.

### Three sharp edges, all found the hard way

1. **Word sandboxes script-initiated opens.** The first time a script asks for a
   file Word has not seen, Word puts up a modal *Grant File Access* sheet and
   blocks **indefinitely**. It looks exactly like a slow field update. Do not
   respond by raising the timeout — an 1800s timeout turned a permission prompt
   into a thirty-minute hang that had to be force-quit. `verify_in_word.py`
   times out at 75s and says what to click.
2. **`osascript` applies its own AppleEvent limit** (~2 minutes) regardless of
   the subprocess timeout, surfacing as error -1712. The AppleScript needs its
   own `with timeout`.
3. **No `close` for documents, and `quit` is refused while one is dirty.** So
   the script leaves documents open and sets `saved` to true. Nothing is
   written back to disk. A graceful quit DOES work once every open document
   has been marked saved and alerts are off:
   `repeat with od in (get every document) ... set saved of od to true ... quit saving no`
   — which is how to get a regenerated file opened fresh without a force-quit.
   `verify_in_word.py --quit` does exactly this. Use it: a session of repeated
   F9 checks that never closed anything ended in a reboot for a memory leak.

`System Events` window inspection needs Accessibility permission, which is a
separate grant — avoid depending on it.

4. **Never score an already-open document.** The first version reused an open
   document by name to dodge the sandbox sheet. Word then updated the copy it
   had read earlier, not the file on disk: a regenerated `kent-sample-marked.docx`
   with one TOA field was reported as two, one of them empty. The script now
   refuses an open document and says to close it. The sandbox grant is per
   path and survives a close, so the fresh open shows no sheet.

## L13. Deleting a run can orphan a comment range, and Word HANGS on the result

The heading trim (L-see `_trim_heading_paragraph`) originally removed every run
after the heading outright. On `kent-sample` that deleted the run carrying
`<w:commentReference w:id="1"/>`, leaving its `commentRangeStart`/`End` pointing
at nothing. The file stayed a valid zip with well-formed XML and balanced
`fldChar` markers — every structural check passed — but **Word hung trying to
open it**, which is worse than a repair prompt because there is no error to read.

A `w:r` is not only text. It can anchor a `w:commentReference`,
`w:footnoteReference`, `w:endnoteReference` or a bookmark. Strip its text
children and remove the run only if nothing but `w:rPr` remains.

Two things this cost, worth remembering:

- **"zip OK + XML parses + fields balanced" is not "Word can open it."** The
  cheap structural checks all passed. `verify_marked.py` would have passed it
  too. Only opening it in Word surfaced the problem — which is the argument for
  keeping a real-Word step at all.
- Word leaves `~$*.docx` lock files behind when force-quit; they are now
  gitignored, and worth clearing before blaming the next failure on the tool.


## L14. `w:fldSimple` TA marks hang Word on documents authored in Word (2026-09-07)

A single `w:fldSimple` TA mark — byte-identical to one that works in a
python-docx-built document — hangs Word for Mac 16.112 on open when the document
was authored in Word (both `kent-sample` and the M-J-M-A- Word brief). Not a repair
prompt: a hang, with the file a valid zip, well-formed XML, balanced fields.

Established by bisection (14 control files opened by hand): strip-only,
round-trip-only, footnotes-rewrite-only and TOA-fields-only all open; one
`fldSimple` mark hangs; the same mark as a complex field opens.

**Not compatibilityMode.** It correlated perfectly (14 = python-docx template, 15 =
authored in Word 2013+, across the corpus and both L1 spike docs) and was tested
directly: forcing 14 on the authored document still hangs; forcing 15 on the
python-docx one still opens. Mode is a proxy for authorship only.

Root cause is still unknown and now **moot**: the tool no longer writes
`fldSimple` (L15). Three single-variable variants (rsids / paraIds / proofErr
stripped) and a kitchen-sink variant are staged if anyone wants to finish the
bisection. Lesson kept from the false lead: a correlation across every document
you own is still not a cause — force the variable before building on it.

## L15. Word does not index a TA field whose code runs are hidden — that was L1 all along (2026-09-07)

The decisive test: Word rebuilt the original M-J-M-A- brief's table from its own
132 hand-made complex TA marks — 74 entries — on this Mac. So complex marks DO
index here. Ours did not. Byte comparison, one structural difference:

```xml
Word's own:  <w:r><w:fldChar w:fldCharType="begin"/></w:r>                 <- no rPr
Ours:        <w:r><w:rPr><w:vanish/></w:rPr><w:fldChar w:fldCharType="begin"/></w:r>
```

We marked every field-code run as hidden text. Word never does — field codes are
hidden by Word itself — and Word silently skips a TA field whose code runs carry
`<w:vanish/>`. The L1 spike's complex form used the same `_run` helper and so
carried `vanish`; its `fldSimple` form only "worked" because the vanish sat on the
inner *result* run, not on the field. Two months of "only fldSimple indexes" came
from one redundant `<w:vanish/>`.

**Complex-without-vanish is the single encoding for everything.** F9 on the real
brief (authored, mode 15): all 5 tables, 84 entries. F9 on `brief` (python-docx,
mode 14): all 4 tables, 57 entries — identical to what `fldSimple` gave. TOA
fields themselves keep their hidden runs; they build regardless.

Consequences:
- `ta_field_complex` writes bare runs; `--ta-encoding simple` is experiment-only.
- `verify_marked.py` fails on any `fldSimple` TA (L14) or any hidden TA code run.
- L9's "complex indexes somewhere, probably Windows" was too cautious: it indexes
  on this Mac. The original's Regulations table alone did not rebuild from the
  hand marks; that one hand mark is presumably malformed and is not our concern.
- Word's sandbox grant survives a manual open: once a file has been opened by
  hand, `verify_in_word.py` can F9 it unattended with no sheet.


## L16. A category earns a TOA field only by receiving a mark (2026-09-07)

`kent-sample` cites `U.S. Const. amend. XIV, § 1` twice — once in the printed
table and once under CONSTITUTIONAL PROVISION INVOLVED, three characters before the
first body heading. Both fall inside the front-matter skip span, so neither was
marked; but the category had an authority, so a `\c 7` TOA field was emitted
anyway, and Word rendered a heading over **"No table of authorities entries
found."** In a filed brief that is the single worst thing the tool could produce,
and every automated check passed it: the marks were valid, the field was valid,
only their intersection was empty.

`_insert_toa_fields` now emits a field only for categories that received at least
one stamped mark, and reports the rest in `audit["empty_categories"]`; the CLI says
so. A pre-existing test asserted the old behaviour by building an `Authority` with
`occurrences=[]` and expecting a field — a shortcut that encoded the bug.

**Done 2026-09-08.** `_BODY_HEADING_RE` now knows the appellate front-matter
sections that are really body — CONSTITUTIONAL (AND STATUTORY) PROVISION(S)
INVOLVED / AT ISSUE, QUESTION(S) PRESENTED, STATEMENT OF (THE) ISSUE(S), ISSUE(S)
PRESENTED, STATEMENT OF JURISDICTION, JURISDICTIONAL STATEMENT, STANDARD OF REVIEW.
`kent-sample`'s cite is marked and Word builds its Constitutional Provisions table
(14 entries). No other corpus document's region moved. Same commit: the strip
walks runs in document order with a proper field stack instead of per parent, so
a hand mark on a hyperlinked cite (begin outside the `w:hyperlink`, end inside)
is removed rather than missed, and a stray end no longer poisons the counter.


## L17. Oregon statutes and rules need a detector; Oregon reporters do not (2026-09-08)

eyecite copes with Oregon's no-period reporter style unaided — `316 Or 499, 853 P2d
798`, `443 US 307, 99 S Ct 2781` — both OJD samples were already at 100% case recall
with parallel cites kept in one row. What it cannot see is `ORS 164.205(2)` or
`ORCP 21 A(8)`: no section symbol, no title/section split, nothing a reporter-driven
parser can anchor on, so both samples scored 0 on statutes and rules.

`toa/oregon.py` recovers ORS (Statutes) and ORCP / ORAP / UTCR (Rules): **3/3 and 4/4
against the printed tables.** Two conventions, both copied from the federal
detectors rather than invented: ORS groups by section with subsections dropped
(`ORS 164.205` for `164.205(2)`), as `statute.py` does for `§ 1229a`; the rules keep
the full cite (`ORCP 21 A(8)`), as `rules.py` does, because that is what the printed
tables list. OCR'd input glues the sub-rule letter to the number (`71B`) and puts
spaces inside parentheses (`(1 )`); both are normalised. An OCR misread such as
`ORCP 718` for `71B` is left alone — input quality, not detection.

The extras it surfaces are real: three ORAP rules from each sample's certificate of
compliance and `ORS 164.215` in the criminal brief, none tabled by the author.


## L18. Three more citation families eyecite cannot see, three more detectors (2026-09-08)

The pattern from L17 held three more times: eyecite is reporter-driven, so anything
without a reporter or a section symbol needs a targeted regex, and the printed
tables say exactly what to match.

| Family | Example | Detector | Printed-table recall |
|---|---|---|---|
| Symbol-less U.S.C. / C.F.R. (SG house style) | `8 U.S.C. 1252(b)(4)(B)`, `8 U.S.C. 1101 et seq.` | `statute.find_bare_law_citations` | `sg-urias` **14/14** sections (was 0) |
| California codes and regs | `Labor Code § 3600`, `Lab. Code §3600`, `8 CCR section 3205(c)(7)` | `california.py` | `ca-kuciemba` **10/10** (was 0) |
| Sentencing guidelines | `USSG §2D1.1(b)(5)`, `USSG 6A1.3` | `guidelines.py` | `ca5-criminal` **3/3** (was 0) |

Design points worth keeping:

- **A brief can carry both forms of one section.** The M-J-M-A- Word brief writes a
  few U.S.C. sections without `§`; those occurrences now *fold into* the eyecite
  row for the same title + section (`Authority.absorb`) instead of tabling twice —
  it gained 4 marks and no new authorities. The fold key must never match a range:
  the first `_law_key` let the regex backtrack to section `122` so `1-1332` no
  longer looked like a range, and a bare `8 U.S.C. 1221` would have been swallowed
  by `§§ 1221-1332`. A `\b` fixed it; a test guards it.
- **Canonicalise code names before grouping.** One California brief writes `Labor
  Code`, `Lab. Code` and `Lab. Code §3600` for the same section; the detector maps
  every spelling to the Style Manual abbreviation, so they are one row.
- **Where there is no Word category, pick the honest bucket.** Word's built-in TOA
  categories have no guidelines slot; USSG goes to Other Authorities. Moving a
  group between categories is one click in Word; a custom category number is not.
- **The SG table counts subsections; the tool counts sections.** 34 printed entries
  are 14 sections. The tool's convention (from `§ 1229a`) is section-level, and the
  recall figure is stated at that granularity rather than dressed up as 34/34.
- `ca-kuciemba`'s only Rules cite (`Fed. Rules Civ. Proc. 12(b)(6)`) sits entirely
  in its printed table — the body says "rule 12(b)(6)" — so under L16 it earns no
  section. Correct, and the gaps note says so.

## L19. A heading is not one run, and a check that never looks at the heading cannot see it (2026-09-08)

The operator opened the marked M-J-M-A- brief and the heading above the built
table read **"TABLE OF"**. The source heading is two runs — `'TABLE OF '` +
`'AUTHORITIES'` — because Word splits headings at spelling and formatting
boundaries, and `_trim_heading_paragraph` (L-heading-trim, `252da78`) cut by run
position: keep the run holding the heading's start, strip every later run. On
python-docx-built input a heading is one run, so every demo looked right. On the
real brief it took the "AUTHORITIES" run with the table text.

Two failures, both worth keeping:

1. **The fix.** The cut is now by offset: everything past the end of the heading
   *line* in `full_text` goes, everything up to it stays, whatever run it sits
   in. `RunLocator.entries_in(p)` gives a paragraph's runs with their offsets so
   the trim never has to assume where a line's text lives.
2. **The miss.** The marked brief passed `verify_marked` and was F9-verified in
   Word three separate times with the wrong heading, because the Word check
   reads the *table bodies* it builds and nothing read the line above them. A
   verification that does not look at what the reader sees first is not
   verifying the deliverable. `verify_marked` now checks that the paragraph
   above the first TOA field ends in "TABLE OF AUTHORITIES"; it fails the old
   output.

Same screenshot, same session: several case names shipped with a leading
signal word eyecite had folded into the span — "and Arce v. United States",
"and Augustine v. United States", and earlier "of United States v. Sampson" and
"and United States v. Booker". `verbatim_long_cite` now strips a leading
and / but / see (also) / cf. / accord / compare / citing / quoting / of. Not
"in" (it would take "In re Primus") and not "or" (Oregon's "Or.").


## L20. Match the hand-built table's shape, not just its contents (2026-09-08)

The operator compared the built table against the brief's original, hand-built
one. Every entry was there; the table still looked wrong. Four differences, and
the last one is the reason the first three had not been noticed:

1. **Entry text.** Ours carried the pincite and the trailing parenthetical --
   "A. A. R. P. v. Trump, 605 U.S. 91, 96-98 (2025) (applying the voluntary
   cessation doctrine and finding ...)" ran to three lines; the original reads
   "A. A. R. P. v. Trump, 605 U.S. 91 (2025)". `verbatim_long_cite` now trims to
   the citation proper: the pincite goes (eyecite's metadata first, then a
   positional rule after *every* reporter cite in the span, because on a
   parallel cite the merge keeps the S. Ct. anchor and only the U.S. anchor knew
   about ", 481"), and the entry ends at the court/year parenthetical. The
   reporter token must admit digits -- "F.3d", "Cal.5th", "P2d" -- or only
   "U.S." and "S. Ct." ever match.
2. **Italic case names.** Word's own Mark Citation splits the field code into
   runs and puts `<w:i/>` on the name; with no `\f` switch, Word carries that
   into the entry. Ours was one plain run, so every name came out roman.
   `ta_field_complex` now writes the name as its own italic run. Consequence:
   every reader of a field code -- the strip, `verify_marked`, the test helper --
   must reassemble instrText from begin to end. Word's own marks already
   required that; we had been reading fragments and getting away with it.
3. **The field paragraph and the spacing.** The original keeps two blank
   paragraphs between the heading and the table and one after it, and its TOA
   fields sit in `toa heading` paragraphs. Block deletion had swept the blanks
   away with the table. `_delete_between` now keeps the leading and trailing
   blank paragraphs, the fields land after the leading ones, and they carry
   `pStyle=TOAHeading`. The heading check in `verify_marked` walks up past
   those blanks.
4. **Nothing looked at the built table's *appearance*.** `verify_in_word` reads
   entry text and counts. The comparison that caught all of this was reading the
   built paragraphs' style, first-word italics and text out of a saved copy and
   setting them beside the original's cached result. Word refuses `save as` into
   a folder it has not been granted (a sandbox sheet, then a timeout); `save`
   in place on a copy of the marked file works.

Also learned: Word writes `\l` only on an authority's first mark and `\s` alone
on the rest, so "every mark has a `\l`" is not an invariant; "every mark has a
`\s`, and every `\s` is defined by some `\l`" is, and it flags real defects in
hand-marked briefs (two short cites in the original M-J-M-A- brief were never given a
long form).

Verified: the built table from the clean copy matches the original row for row
in style, italics and text; the tracked real-brief output still builds 84
entries. Residual: three bare reporter cites sort to the top of ours. Two are nameless
in the brief itself ("ECF 100 at 36, citing 245 F.3d 1054, 1057"), and the
paralegal left them out of the table; the third is J.E.F.M. v. Lynch, named
one sentence before its cite across "ECF 100 at 32, citing", which eyecite
cannot bridge. One party name the paralegal abbreviated ("U.S..") we keep in
full, as the brief has it.


## L21. Three defects the original-vs-built comparison exposed (2026-09-08)

Setting the built table beside the paralegal's showed three rows the tool got
wrong on its own account, as distinct from judgment calls for the attorney.

1. **A sentence end taken for a name word.** "...against the laws of the
   United States. Gerstein v. Pugh" shipped as "United States. Gerstein v.
   Pugh". eyecite's span was right; our own `extend_party_name` walk took
   "States." for a capitalized name word, as it must for "Corp." and "Sec.".
   The walk now stops at a capitalized word of five or more letters ending in
   a period, unless it is one of the Bluebook T6 abbreviations that long
   ("Assocs.", "Distrib.", ...). Short abbreviations and apostrophe forms are
   never sentence ends inside a cite and stay name words.
2. **A reporter glued to its page.** The brief prints "544 U.S.74". eyecite's
   tokenizer never sees a citation there, so Wilkinson v. Dotson was the one
   authority in the firm's own table the tool did not reach. `find_citations`
   now repairs the glue on a copy, runs eyecite on that, and maps every span
   (span, full span, pin-cite span) back to the original text, so the marks
   still land in the runs the document actually has. matched_text() keeps the
   repaired form, so `verbatim_long_cite` fails its substring check for such
   a cite and the reconstructed form prints it with its space. Read the full
   span before overwriting the span: `full_span()` falls back to `span()`.
3. **"§§" over a single section.** "8 U.S.C. §§ 1252(a)(5), (b)(9)" reaches
   eyecite as "8 U.S.C. §§ 1252": the subsections drop but the plural sign
   survives, and the row read "§§ 1252". `format_long_cite` collapses the
   sign when the cite ends at one section; a range keeps it.

MJMA now scores 74/74 against Word's own table. The comparison also
surfaced things that are not the tool's to decide and went to the attorney:
cases the filed table omits, subsection-level rows, "Rule 12(b)" short
references, and two page lists that reflect a typo in the brief (Boumediene
cited under St. Cyr's volume) and a misattribution in the filed table
(Wilson v. Webster credited to Wilson v. Hewlett-Packard).


## L22. The check is worth more than the build, and needs different plumbing (2026-09-08)

Comparing the built table against the filed one (L20, L21) kept turning up
authorities the *brief* cited and its *table* omitted -- twelve of them. That
is a finding a lawyer wants and a product that cannot misfire: reviewing a
table produces no document, so it cannot put a wrong citation before a court.
It became the default mode.

Three things it needed that building never did:

1. **A join key.** A table row and its body citation are rarely the same
   string: "Aguilar v. U.S.." against "Aguilar v. U.S. Immigr. & Customs
   Enf't Div. of Dep't of Homeland Sec." The reporter cite is the identity --
   volume, reporter, page -- and matching on it needs the same normalisations
   the marker already learned: curly apostrophes ("F. App'x" from Word versus
   pdftotext) and the brief's own glued reporters ("544 U.S.74", L21). Without
   both, real matches show up as defects and the report is noise.
2. **Somewhere to look.** "Gerstein v. Pugh is missing" is not actionable.
   Every finding carries the nearest heading, the sentence around the
   citation, and an estimated page. The estimate is interpolated from the
   *table's own* page numbers for rows that did match, which puts it in the
   document's real pagination rather than in character offsets. First version
   anchored on each authority's first occurrence, which is usually its row in
   the printed table -- every anchor landed in the front matter, every body
   offset fell past the end of the anchor list, and all sixty "page
   differences" read `found=18`. Sixty findings on a table with three real
   defects is worse than none: it teaches the reader to close the tab.
3. **Warnings that match the verb.** The build side warns that existing TA
   marks will be removed and re-created. On the review side that is false and
   alarming, because nothing is being rewritten. Preflight now exposes
   `review_warnings` as well as `warnings`.

Also: snippets are quoted document text rendered into HTML. Escape first, then
insert the single highlight tag -- there is a test that a brief containing
`<script>` stays inert.


## L23. Two reporters that were never being matched (2026-09-08)

Adding PDF support meant running the review over the corpus PDFs, and the
counts looked wrong: on one brief, twelve of eighty-six table rows had no
citation key at all and were quietly filed under "could not be checked".

The join key's reporter pattern required every token to start with a capital,
which is true of "U.S." and "F.3d" and false of **"F. Supp. 3d"** and
**"F. Supp. 2d"** -- the series ordinal is a digit. Two of the most common
reporters in federal practice never keyed, so every district-court opinion in
a table was invisible to the comparison. "I. & N. Dec." failed too, on the
bare ampersand. Both now key, and across four corpus briefs matched rows rose
(58->63, 58->60, 66->69) while uncheckable rows halved.

Also fixed: ECF stamps and page footers sitting inside the table region were
parsed as table rows, so "Page iii - PLAINTIFFS' REPLY ISO MOTION ... 77 Filed
12" became a finding. Court-applied furniture is now filtered out.

The lesson is about where the bug was found. Nothing in the suite failed --
the counts were characterisation values pinned from the same broken code. It
surfaced because a NEW input path made me read the numbers again and ask why
one document had so many uncheckable rows. Pinned baselines protect against
regression and are silent about a defect that was there when they were
written.


## L24. A link that carries a password is not the same as a share link (2026-09-08)

The ask was to put the document URL, the mode and the password in the query
string so a link could be sent to someone who would immediately see their
review. Both halves were built, because they are not the same feature.

A password in a link hands over the whole service, permanently, to anyone the
link reaches -- and links reach further than the person they were sent to:
browser history, server logs, referrer headers, link previews in chat. The
signed form (`sig` + `exp`, HMAC over url + mode + expiry with the app secret)
authorises exactly one document in one mode until a deadline. It cannot be
repointed at another document, cannot be escalated from review to the mode
that writes a file, and dies on its own. Tests cover all three attempts.

The `key` form stayed, because it is what someone will reach for and refusing
it just means they paste the password into an email instead. It is documented
with what it costs.

The real work was not the link, it was `fetch`. Any server that will retrieve
a URL on request is a way into the network it runs on: cloud metadata hands
out credentials, internal admin pages answer without auth, and Railway names
every service `*.railway.internal`. Resolving the host and rejecting private,
loopback, link-local and reserved addresses is the floor, and it has to be
re-applied on every redirect, because the first hop is public exactly so the
second one does not have to be. What that design does NOT close -- a hostname
that resolves differently between the check and the connection -- is written
in the module docstring, because an unnamed residual risk reads as an
overlooked one.


## L25. Measuring the reviewer's false findings, and the three causes (2026-09-08)

Asked whether a review could be trusted on someone else's document, the only
honest answer was a number, and there wasn't one. Built a checker that
verifies each finding by a DIFFERENT method than produced it -- searching the
raw text for the citation rather than key-matching -- on the theory that
verifying with the same code proves nothing. First measurement: **40.6% of
findings were false** (69 of 170). A tool that is wrong two times in five is
not something to send to a lawyer.

Three causes, all fixed:

1. **Parallel citations, keyed on the first only.** A row reading "Bella v.
   Aurora Air, Inc., 279 Or 13, 566 P2d 489 (1977)" keyed on "279 Or 13", so a
   body citation of "566 P2d 489" never matched it and the authority was
   reported missing from a table it was sitting in. Ten of thirteen findings
   on one Oregon brief. An authority now carries EVERY identity in its text
   and matches on any intersection.
2. **Citations split across a line.** PDF extraction breaks them anywhere:
   "Heckler v. Chaney, 470\nU.S. 821", "568 U.S.\n\n398", "727\n\nF.2d 957".
   eyecite sees no citation, the authority is never built, and its row is then
   reported as never cited. Repaired before parsing, with spans mapped back so
   they still index the real document. The first attempt wrote spaces over the
   newlines to keep offsets stable -- but eyecite rejects "715 F.3d  1127" for
   the same reason it rejects the line break, so a same-length substitution
   looked like a fix and changed nothing. Collapsing properly means an offset
   map, the same machinery the glued-reporter repair already needed.
3. **Space-aligned page columns.** or-coa-knox aligns its page numbers with
   padding rather than dot leaders, so not one entry boundary was found, every
   row snapped back to the heading, and 19 of 22 authorities lost their party
   names. Four or more spaces now count as a leader, inside the printed-TOA
   region only.

Result: **14.8%** corpus-wide, and **zero on Word documents** -- both Word
briefs produce no false finding at all. The residue is entirely in PDF text
extraction, which is now stated in the product rather than left for a user to
discover.

The measurement is a test now (`test_review_accuracy.py`), with per-document
ceilings and one corpus-wide rate, because the thing that made this findable
was having a number at all. Every existing baseline still passed while the
reviewer was wrong two times in five: characterisation tests pin behaviour,
and say nothing about whether the behaviour is correct.


## L26. A second pass over the findings, and the danger in it (2026-09-08)

Chasing the residual false findings one cause at a time -- treaties, law-review
articles, regulation subsections -- was going to keep going as long as briefs
keep containing citation formats nobody anticipated. The operator suggested
the general form instead: check each finding again before reporting it.

`review.second_pass` re-checks every finding against the document's raw TEXT
rather than against anything the parser produced. "Missing" claims the
authority is absent from the printed table, so if its citation is sitting in
the table's text the finding is wrong and is dropped; "never cited" likewise
against the body. It composed with the specific fixes and took the corpus from
18 false findings to 0.

Two things this taught that the number alone hides.

**The pass must only ever subtract.** A text search is tolerant by design, and
a tolerant search that could ADD findings would invent them.

**A loose verifier is worse than no verifier.** The first version rendered a
rule key as a bare `\b4\b`, which matches any stray "4" in a brief, so it
would have withdrawn every rule finding in the corpus -- silently, while the
false-positive number went DOWN and looked like success. It was caught only by
measuring the other direction: re-checking each withdrawal by a third method
(literal string search, neither the key-matching that produced the finding nor
the regex that withdrew it). Sixteen withdrawals, five unjustifiable. After
tightening: eleven, all confirmed by hand.

So the accuracy work needs both measurements, and a claimed improvement in one
direction means nothing without the other. Both are tests now.

Also fixed here, found while reading the residue rather than by any failing
test: the ECF stamp a court prints on each page sits inside the table region,
and dropping the whole segment it appeared in threw away the first real row on
every page of the table -- reported, of course, as an authority missing from
the table. Furniture is now removed line by line. And a law section number can
carry letters and a hyphen ("2000bb-1"), which was being truncated to "2000b".


## L27. Two blind spots a user found that the measurement could not (2026-09-08)

The operator opened a scanned Oregon brief and saw *State v. McDonnell* listed
as missing from a table it was printed in. The corpus measurement said zero
false findings. Both were true, and the gap between them is the lesson.

**Scanned filings.** The corpus PDFs are digital exports; this one was a scan,
and OCR damages citations in two ways the parser cannot survive. It splits
numbers -- "313 Or 4 78", "800 P2d 25 9" -- and it reads letters for digits and
back: "94I" for 941, and "ORCP 718" for ORCP 71 B. The second pass is the
tolerant layer, and the only layer where tolerance is safe, because it can only
withdraw a finding. It now matches numbers through both distortions, in both
directions, and a row whose OWN text is damaged gets a second set of identities
from rejoining split digits. That one document went from 13 findings to 2, and
both survivors are real.

**State statutes had no identity at all.** `citation_keys` knew federal
reporters, U.S.C., C.F.R. and federal rules. It did not know ORS, ORCP, ORAP,
UTCR, or any state code. So an Oregon statute could never match a table row:
every ORS citation in a brief was reported missing from a table it was printed
in, and every ORS row was filed under "could not be checked". In the
jurisdiction this tool was built for.

The measurement could not see it because the CHECKER had the same blind spot --
it read the same three federal forms. A verifier that shares the matcher's
vocabulary confirms the matcher's opinion of itself. Widening the checker to
state codes immediately surfaced a real false finding on `or-coa-knox` that had
been sitting there through every "zero" measurement.

So: an accuracy number is only as wide as the checker's vocabulary, and the
honest way to describe one is by what it covers. Two independent readers with
the same gap agree perfectly and both are wrong.


## L28. A corpus with no ground truth still found five citation families (2026-09-15)

The 1,602 Oregon appellate opinions pulled for prospecting
(`outreach/oregon-opinions/`) have no table of authorities, so they cannot score
anything. They can be grepped. Counting "acronym + number" tokens across the full
text and subtracting what the detectors claimed left, in order of how many
opinions carried them: **OEC** (228 opinions, 3,889 cites), **Or Laws** (288 /
1,001), **OAR** (201 / 1,645), **Or Const** (69 in the `Or Const, Art I, § 9`
form — and 977 more in the prose form `Article I, section 9`, which is how
Oregon lawyers actually write it). None of them was detected. One Oregon brief
in seven cites the evidence code; one in eight cites an administrative rule.

`toa/oregon.py` now reads all of them, plus **US Const, Amend VI** — the federal
constitution in the same no-period style, which every criminal brief tables and
`constitution.py`'s Bluebook regex (`U.S. Const. amend. VI`) never saw. The
briefs, not the opinions, settled the conventions: OEC keeps the full cite
because the tables list `OEC 803(18a)(b)`; OAR groups by rule number because the
tables list `OAR 660-004-0040` for a body that cites `(7)`; a session law is one
row per year/chapter/section; `Art VII (Amended)` is a different article from
`Art VII` and keeps its tag. The bare prose form is claimed only when the
document names the Oregon Constitution somewhere, because `Article I, section 8`
is the commerce clause in a brief that never mentions Oregon.

Three things worth keeping from how it went:

- **The checker had the same blind spot again** (as in L27). `citation_keys`
  gained identities for OAR, session laws and both constitutions at the same
  time as the detector, or every one of those table rows would have read as
  "never cited" while the detector was marking them in the body. The accuracy
  guard's independent reader in `test_review_accuracy.py` was widened in its
  own words, not by importing the production patterns.
- **Ground truth came from the brief collection, not the opinions.** The State
  of Oregon Law Library's ContentDM collection holds 41,824 Court of Appeals
  briefs with printed tables; ten of them (2018–2022, text-based, chosen for
  OEC/OAR density) are now in `input/` and pinned in both accuracy tests. All
  ten review with zero false findings on the first run. What they DID show is
  the next set of limits, all reviewer-side: a body that cites a statute range
  (`ORS 195.137 through 195.145`) or a rule division (`OAR c. 660, div. 027`)
  where the table itemises, city charters, Statewide Planning Goals, and an
  author's own typo in a table row.
- **The opinions earn a fixture of their own, for the opposite property.** Ten
  of them are under `input/or-opinions/`, pinned for not crashing on dense
  Oregon text and for never tabling a record reference or docket number. The
  one thing they table that a brief never would is their own `Cite as 340 Or
  App 80 (2025)` running header, which is left alone.

`outreach/oregon-opinions/benchmark.py` runs the detectors over the whole corpus
and lists unclaimed tokens. After this change: 37,174 rows, no crashes, no
record-cite rows; and the next candidates are already visible in its report —
**SB/HB** bill numbers (`SB 1049`, 111 and 96 opinions; legislative history),
**RPC** (Oregon Rules of Professional Conduct, 19 bar-discipline opinions),
**FRE / FRCP** written without periods, and **PCC** (Portland City Code). None
is detected today.


## L29. What the beta can tell the operator, and what it must not (2026-09-16)

Ten to twenty lawyers were about to use a service that logged nothing and
swallowed every exception into "send it to Kevin". Three decisions in wiring
that up:

- **Log the exception's type and frames, never its message.** A traceback's
  source lines are the tool's code and safe; the message is the one part
  that can quote the document (`KeyError` names its key, a `ValueError` from
  a parser repeats its input). So `events.describe_failure` keeps the type
  and the last eight `file:line function` frames, and the error page shows
  the run id as a reference. The test raises `ValueError("SECRET LINE ...")`
  from inside the pipeline and asserts the string reaches neither the page
  nor any log record.
- **A Jinja macro imported with `{% from %}` sees no context.** The feedback
  forms are macros guarded by `{% if not shared_view %}`, and the first
  version rendered them into the shared read-only snapshot anyway, because
  `shared_view` was simply undefined inside the imported macro. The existing
  guard test (`test_a_shared_result_cannot_reach_the_document_or_run_anything`,
  "shared copy carries a form") caught it. `import ... with context` is the
  fix, and the lesson is that the guard test earned its keep in under a day.
- **The sample brief had a false finding on first run**, and it is a real
  reviewer weakness rather than a sample problem. `pdftotext` drops a page
  number between the two halves of a citation that straddles a page break
  (`281 Or App` / `10` / `342`), the detector reads `281 Or App 10`, and the
  reviewer reports *Webber* missing from a table that lists it. The sample
  text has that one line removed (`web/samples/README.md`), because a Word
  document never contains it; a PDF review of a real filing can. The
  second-pass confirmation in L26 does not catch it because `281 Or App 10`
  is genuinely absent from the table's text.
