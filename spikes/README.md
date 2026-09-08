> **2026-09-07 — the conclusion below was reversed.** The complex-field form in
> `diagnostic.py` failed to index because its field-code runs carried
> `<w:vanish/>`, not because it was complex; Word's own bare complex form indexes
> fine and is now the tool's only encoding. `w:fldSimple` also hangs Word on any
> document authored in Word. See `LEARNINGS.md` L14 and L15. Kept as history.

# Spikes — manual verification steps

Two de-risk spikes gate the rest of the build.

## B0 — eyecite recall (DONE, automated)

```
../.venv/bin/python eyecite_recall.py ../input/brief.txt
```

Reads the filed MJMA brief, runs the citation engine, writes `eyecite_report.md`.
Result: ~90% case recall, 100% on the passim authorities, short-form grouping
works. See the report for the full authority list. No manual step needed.

## B1 — minimal valid Word fields (NEEDS YOU + real MS Word)

```
../.venv/bin/python minimal_field.py
```

Generates two files:

- **`minimal_body.docx`** — one body citation marked with a `TA` field + a `TOA`
  field. Tests the core field shape.
- **`minimal.docx`** — the above PLUS a `TA` field inside a **footnote**. Tests the
  higher-risk footnote surface (the sample brief is footnote-heavy).

### What to do

1. Open **`minimal_body.docx`** in real Microsoft Word (Mac or Windows).
2. **Watch for a "Word repaired unreadable content" prompt.** If it appears, the
   field XML shape is wrong — note it and stop. If the file opens clean, good.
3. Word should offer to update fields on open (say yes). If not: `Ctrl+A` then `F9`
   (Mac: `Cmd+A`, then `fn+F9` or right-click the table → Update Field).
4. Confirm the **Table of Authorities** section lists *Arizona v. United States*
   with a page number.
5. Repeat 1–4 with **`minimal.docx`** and confirm the TOA now lists **both**
   *Arizona* (from the body) **and** *Melendres v. Arpaio* (from the footnote).

### Reporting back

- Both open clean + both entries appear → **B1 passes**, we proceed to the full
  pipeline (B2–B5).
- `minimal_body.docx` fails → the core field shape needs fixing (higher priority).
- Only `minimal.docx` fails → the footnote plumbing needs fixing; body-only marking
  still works and we can ship that first.

The files were also self-checked here (well-formed OOXML, zip intact, footnotes
content-type + relationship present, `updateFields` in correct schema position),
but only real Word confirms the fields actually render — hence this manual gate.
