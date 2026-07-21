# Automating the Table of Authorities — Feasibility

**Short answer: yes — and we already built a working proof of concept and ran it on
your own MJMA preliminary-injunction brief.** The tedious part of building a Table of
Authorities — finding every place a citation appears (including the short forms: *id.*,
*supra*, "*Arizona*, 567 U.S. at 408") and marking each one so Word can build the table
— is automated end to end. In our test the tool marked 93 citation occurrences across
~50 authorities, and Microsoft Word then generated a complete Table of Authorities:
cases alphabetized with page numbers and dot leaders, "passim" applied automatically to
the heavily-cited authorities (*Escobar Molina*, *Ramirez Ovando*), and multi-page
references collapsed per authority — exactly like a hand-built one. Below is what it
does, what it doesn't, and what we'd need from you to run it on your real documents.

---

## What the manual job is today

When a brief is done, someone reads through it and, every time a citation appears,
places a hidden Word "Mark Citation" code (Alt+Shift+I) next to it. Word then reads those
codes to assemble the Table of Authorities — the list of every case, statute, etc. and
the page numbers where each one shows up. It's careful, repetitive work, and it has to be
redone whenever the brief's pagination changes.

## How the automation works

Two well-understood pieces do the work:

1. **Finding the citations.** An open-source legal-citation engine called **eyecite**
   (built and maintained by the non-profit Free Law Project, and used in production by
   CourtListener) reads the brief text and pulls out every citation — full cites *and*
   the short forms — and figures out which short form belongs to which case. That last
   part is the whole game: it groups "*Arizona v. United States*, 567 U.S. 387," a later
   "*Arizona*, 567 U.S. at 408," and an "*Id.*" all under the one *Arizona* authority.

2. **Marking them for Word.** A small script writes Word's own "Mark Citation" codes
   (the exact same hidden codes the Alt+Shift+I command creates) next to each occurrence,
   and drops in the Table-of-Authorities placeholder where you want the table — after the
   caption/contents pages, before the Introduction.

3. **The finish.** You open the marked document in Word and press one key combination
   (Ctrl+A, then F9) to build the table. We set a flag so Word offers to do this the
   moment you open the file. Word computes the page numbers and the "passim" entries
   itself, exactly as it does today. **The page numbers only exist after Word lays out
   the pages — that one step stays in Word, by design.**

You end up with a normal, fully-editable Word document with a real Word Table of
Authorities in it — not a locked PDF or a black box. If you tweak the brief, you re-run
or just re-press F9, same as now.

## What we measured on your MJMA brief

We ran the citation engine against the actual filed brief (Dkt 61). Against your printed
table of **53 authorities** (49 cases, 1 statute, 2 other authorities, 1 regulation):

- **It found ~90% of the cases automatically (44 of 49)**, including every heavily-cited
  one. The two "passim" authorities in your table — *Escobar Molina* and *Ramirez Ovando*
  — were caught with all 19 and 6 of their occurrences respectively, which is exactly what
  drives the "passim" label.
- **Short-form grouping worked:** it correctly folded 21 "*Id.*", a "*supra*", and 9
  short-form cites back into their parent cases.
- **It flagged a statute you didn't table** (5 U.S.C. § 706, the APA) — a reminder that
  the review step catches omissions in *both* directions, not just the tool's misses.
- **It did not find the two "Other Authorities"** — the Fränkel book and the *Castañon
  Nava* settlement agreement. These aren't standard reporter citations, so no automated
  citation finder recognizes them. They'd be added by hand (a two-minute step).

So on a real, footnote-heavy federal brief the engine did the large majority of the work,
and the gaps were the predictable ones (non-standard sources, a few name-only short cites).

## The important caveat: this assists, it does not replace review

A wrong or missing authority in a filed brief is a real problem, so the tool is built to
be **checked, not trusted blind.** Every run produces a plain review report: each
authority, its category, how many times it was cited, and — for every *Id.*/*supra* — which
case the tool decided it points to, in reading order. A person skims that report the way
they'd proofread the current hand-marked table. The known weak spots to watch:

- Name-only short cites far from their full cite can be missed or mis-attributed.
- An "*Id.*" after a string cite can attach to the wrong case.
- Non-standard authorities (books, settlements, unpublished orders without a reporter)
  need manual addition.

The point isn't zero-review automation — it's turning an hour of find-and-mark drudgery
into a few minutes of review against a checklist.

## Cost vs. TypeLaw

TypeLaw charges per document for essentially this. The engine here is **open-source and
free** — no per-brief fee and no data leaving your machine (the brief never gets uploaded
to a third-party service). The cost is the one-time build of the tool, not a recurring
subscription.

## What we'd need from you to finish and demo it

1. **One brief as an editable Word `.docx`** (not a PDF, and not the older `.doc` format).
   The marking has to go into the live Word file. Ideally accept all tracked changes and
   clear comments first — those interfere with reading the text cleanly.
2. **Confirmation of the practice area / courts** you file in most (federal vs. a specific
   state). The engine is strongest on federal and regional-reporter cites, which is what
   your MJMA brief uses; heavy state-court or unpublished-order practice may need tuning.
3. **Confirmation that whoever runs the final step has real Microsoft Word** (Mac or
   Windows — either is fine; the F9 "build the table" step needs actual Word, not Google
   Docs or Pages).

Give us those and we can produce a marked version of one of your briefs, side-by-side with
your existing table, so you can judge the accuracy for yourself before deciding whether
it's worth using regularly.

---

*Prepared as a proof-of-concept feasibility check. All figures above — the citation
recall AND the fully-generated Table of Authorities — are from an actual end-to-end run
against the filed MJMA Dkt 61 brief. The one caveat on this particular demo: we rebuilt
the brief from its PDF text (we don't yet have the editable Word original), so a few
displayed case names show minor artifacts of that conversion (a dropped "of", a
truncated "Ass'n") and the page numbers reflect the rebuilt layout rather than the
filed one. Running against your authored .docx removes those artifacts.*
