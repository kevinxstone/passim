# TOA POC — Learnings

## L1. Word for Mac indexes TA marks ONLY as `w:fldSimple`, not complex fields (verified 2026-07-20)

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

A filed client brief (`input/mjma-response.docx`) arrived hand-marked with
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
Verified on the client brief: 129 removed, 148 of ours stamped, TOC/PAGEREF/HYPERLINK
counts unchanged.

## L10. Marks in footnotes were never round-trip tested

`_ta_instrs` in the test suite walked only `doc.element.body`, so the "every mark
survives save/reopen" assertion silently skipped footnotes. Nothing caught it because
every earlier corpus document is a `pdftotext` rebuild, which flattens footnotes into
body text. The client brief is the first authored input with real footnote citations —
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
   the script leaves documents open and sets `saved` to true, which stops Word
   prompting later; a repeat run reuses the open document. Nothing is written
   back to disk.

`System Events` window inspection needs Accessibility permission, which is a
separate grant — avoid depending on it.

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
