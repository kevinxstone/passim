# Passim - Table of Authorities Auto-Marker

**Live:** https://toa-web-production.up.railway.app (beta, sign-in required; ask for
access) · **Results:** 74 of 74 authorities matched against the table Word itself
built from a lawyer's hand-marked brief ([`input/README.md`](input/README.md)).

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
   **constitutional** provisions (`U.S. Const. amend. V`), **rules**
   (`Fed. R. Civ. P. 25(d)`, `Fed. Rules Civ. Proc. 12(b)(6)`), U.S.C. and C.F.R.
   written **without a section symbol** (`8 U.S.C. 1252(b)(4)(B)`, Solicitor
   General style), **Oregon** statutes, rules, evidence code, administrative rules, session laws
   and both constitutions in Style Manual form (`ORS 164.205(2)`, `ORCP 21 A(8)`,
   `OEC 803(18a)(b)`, `OAR 660-004-0040(7)`, `Or Laws 2017, ch 529, § 26`,
   `Or Const, Art I, § 9` / `Article I, section 9`, `US Const, Amend VI`),
   **California** codes and regulations (`Lab. Code § 3600`, `8 CCR § 3205`), and
   **sentencing guidelines** (`USSG §2D1.1`). Freeform authorities (books,
   dictionaries, settlements) are supplied via a manual-add sidecar (`--additional`).
4. **Mark for Word** — each occurrence gets a `TA` field spliced into the run,
   shaped exactly like Word's own Mark Citation output: a bare complex field with
   the case name in its own italic run, so the built entry shows the name in
   italics. Entries read like a hand-built table — the citation proper, without
   pincites or parentheticals. One `TOA` field per category that actually received
   a mark is inserted where the brief's existing printed TOA was, in a
   `toa heading` paragraph, with the author's blank spacing around the table kept. The printed table's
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
> Marks are written as complex fields shaped exactly like Word's own Mark
> Citation output, with no formatting on the field-code runs. Both of the
> obvious alternatives fail silently or worse — see `LEARNINGS.md` L14 and L15.

## Running it on a brief you haven't seen before

Four steps. Steps 1, 2 and 4 are mechanical; step 3 is the one that matters.

### 1. Inspect the file

```bash
.venv/bin/python check_docx.py "~/Downloads/whatever.docx"
```

It prints the exact command to run, including any flags the document needs, so
you don't have to remember the rules. Three things change how you invoke the
tool and it finds all of them:

| It reports | What you do |
|---|---|
| existing TA marks > 0 | it adds `--strip-existing-marks` for you (see `LEARNINGS.md` L9) |
| tracked changes / comments | **stop** — accept and clear them in Word first; they break extraction |
| no `TABLE OF AUTHORITIES` | fine, but the fields land at the top of the document and you move them |

### 2. Run the command it gave you

```bash
.venv/bin/python mark_toa.py "/Users/you/Downloads/whatever.docx"
```

You get `out/<name>-marked.docx` and `out/<name>-audit.md`.

### 3. Read the audit, and look for what no parser can find

Proofread it the way you'd check a hand-built table:

- **the authority list** — anything obviously wrong or missing?
- **"Suspicious case names"** — names the tool thinks it mangled;
- **"Short-form resolutions"** — every *Id.* and *supra* with the parent the
  tool chose. An *Id.* after a string cite is the classic way to get this wrong.

Then scan the brief for **books, treatises, dictionaries, settlement
agreements, legislative history and law-review articles**. These carry no
citation signature, so no automated finder will ever produce them, and this is
the one step that needs your eyes. Add a line per source to a sidecar (below)
and re-run with `--additional`.

### 3b. Check the file before you open it (optional)

```bash
.venv/bin/python verify_marked.py "out/whatever-marked.docx"
```

Checks everything about the marked file that can be checked without Word: that
no mark is written as `w:fldSimple` (hangs Word on Word-authored documents, L14),
that no field-code run is hidden text (Word silently skips those, L15), that
every mark's category has a TOA field to be tabled in, that no long cite ended
up under two categories (Word groups rows by exact `\l` match), that
`updateFields` is set, and that no stale Word lock file sits beside it.

**LibreOffice is not a substitute for the Word step.** Tested on 26.8: it opens
the file and round-trips all the `TA`/`TOA` field codes intact, but it has no
Table of Authorities index type, so it renders the placeholder and never builds
a table. The `--convert-to pdf` output shows `>>> click + fn+F9 to build <<<`
where the table should be. Updating fields does not help — no index object was
ever created to update.

### 3c. Or let Word build it for you

```bash
.venv/bin/python verify_in_word.py "out/whatever-marked.docx"
```

Drives real Word over AppleScript: opens the document, updates every TOA field,
reads the built table back, and reports the entry count per category. Nothing is
written back to disk.

First run per file, Word may show a modal **Grant File Access** sheet — approve
it and re-run (the script times out at 75s rather than waiting on it; see
`LEARNINGS.md` L12). Add `--quit` to close Word cleanly afterwards; without it
the documents stay open, and never-closed documents pile up across runs until
Word has to be force-quit.

### 4. Build the table in Word

```bash
open "out/whatever-marked.docx"
```

`Cmd+A`, then `fn+F9`. If nothing appears, click into the table and press
`fn+F9` again — Word for Mac's update-on-open skips TOA fields (L3), so there
is a visible `>>> click + fn+F9 to build <<<` placeholder to aim at. If step 1
warned about a missing heading, drag the fields to where the table belongs
first.

## Usage

```bash
# Mark a brief and generate the audit report
.venv/bin/python mark_toa.py path/to/brief.docx

# Match a specific attorney's table: skip declaration-context docket cites
.venv/bin/python mark_toa.py path/to/brief.docx --exclude-declaration-dockets

# Add freeform authorities the parser can't detect (books, dictionaries, etc.)
.venv/bin/python mark_toa.py path/to/brief.docx --additional extra.txt

# Brief already part-marked by hand (Alt+Shift+I)? Clear those marks first,
# or Word indexes both sets and tables every authority twice.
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

## Two modes

The tool does two things with a brief, and the safer one is the default:

- **Check a table** (`review_toa.py`, or "Check my table" on the web).
  Reads the Table of Authorities the document already has, compares it against
  every authority the body cites, and reports what is missing, what is tabled
  but never cited, and where page references disagree. Each finding carries a
  heading, a quotation and an estimated page, so it can be checked in the
  document. Nothing is written and nothing is produced for filing.
- **Build a table** (`mark_toa.py`, or "Build a table"). Marks every citation
  and inserts the fields for Word to build from. The output has to be read
  against the brief before it is filed, and the result page says so.

The check is the one to hand to someone else. It cannot put a wrong citation
in front of a court, because it does not produce a document.

### How accurate is the check?

Measured, not asserted. `tests/test_review_accuracy.py` verifies every finding
by a different method than produced it -- searching the raw text for the
citation rather than key-matching -- and fails if the rate rises.

| | False findings |
|---|---|
| Corpus, first measurement | 69 of 170 (**40.6%**) |
| After the three fixes in L25 | 18 of 122 |
| After the second pass (L26) | **0** of 102 |

Every finding goes through a **second pass** that tries to confirm it against
the document's raw text rather than against anything the parser produced. A
"missing" finding claims the authority is absent from the table; if its
citation is sitting in the table's text, the finding is withdrawn. Likewise
for "never cited" against the body. The pass can only drop a finding, never
add one.

That cuts both ways, so it is tested in both directions: no finding may
survive that the text contradicts, and no finding may be withdrawn that the
text supports. The second check matters more than it looks -- the first
version rendered a rule citation as a bare `\b4\b` and would have deleted
every rule finding in the corpus against any stray "4" in a brief.

Zero on this corpus is not zero in general, and the limit is the checker's
vocabulary rather than the corpus size. Until L27 neither the matcher nor the
checker knew what an ORS citation was, so every Oregon statute was reported
missing from tables it was printed in while the measurement read zero. Widening
both surfaced a real false finding that had been there all along. An accuracy
number is only as wide as what the checker can see.

Scanned filings are handled in the second pass, which is the only layer where
tolerance is safe. OCR splits numbers ("313 Or 4 78") and swaps letters for
digits ("ORCP 718" for ORCP 71 B), so the pass matches through both, in both
directions. PDF input remains the weaker path and the review page says so.

**A PDF can be checked but not built.** Building means writing Word field codes
into the document; a PDF is a finished page image with nowhere to put them.
PDF text is read with `pdfplumber`, chosen over the alternatives by measuring
review results against the `pdftotext -layout` corpus baseline rather than by
reputation: a printed table is recognised by its line shape, and pypdf's
layout mode matched 0 of 6 rows on one corpus brief. A scanned PDF has no text
to read and is refused by name rather than silently returning nothing.

Page numbers in a review are **estimated** by interpolating the table's own
page numbers between the entries that matched. They are for finding a passage,
not for citing.

## Links

A document can be given as a URL instead of a file, and a result can be sent
to someone as a link.

```
/check?url=<document>&mode=review&sig=...&exp=...   # signed, expiring
/check?url=<document>&mode=review&key=<password>    # password in the query
```

The **Share** box on a review produces the signed form. Prefer it: it grants
one document in one mode, cannot be replayed against a different document or
escalated to the mode that writes a file, and expires (`SHARE_TTL`, default
14 days). The `key` form works because it is the obvious thing to reach for,
but a password in a link travels into browser history, server logs, referrer
headers and chat previews, and it hands over the whole service rather than one
result.

Fetching a URL server-side is how a server gets used to reach its own network,
so `toa/fetch.py` resolves the host and refuses every private, loopback,
link-local and reserved address, re-checks on each redirect, and caps size and
time. Cloud metadata endpoints and Railway's `*.railway.internal` names are
covered by that. The residual risk it does not close -- DNS rebinding -- is
named in the module docstring rather than left implicit.

A link has to open without signing in. Google Docs and SharePoint need their
published or download link, not the one in the address bar.

## Web front end

`web/app.py` is a small Flask front end so someone without a terminal can use
the tool: sign in, upload a `.docx`, download it marked. It runs the same
`run_pipeline` the CLI does and adds nothing to the marking itself.

```bash
pip install -r requirements.txt
APP_PASSWORD=choose-something SECRET_KEY=$(python -c 'import secrets;print(secrets.token_hex(32))') \
  .venv/bin/python web/app.py        # http://localhost:8000
```

It is built for privileged documents, so nothing reaches disk. An upload lives
in a `TemporaryDirectory` for one request; the marked result is held in that
process's memory under an unguessable token and dropped after `RESULT_TTL`
(default 30 minutes) or when the user clicks Discard.

Sharing an uploaded document's results keeps one more thing: the **rendered
page**, for `SHARED_RESULT_TTL` (default 24 hours), so a colleague can open a
read-only copy without a password. That is the only place findings are held
for anyone but the uploader, so the share box says so plainly before the link
is created, and the shared copy carries no download, no form and no link back
into the app. The document itself is never stored either way.
Nothing is written to disk, no document text reaches the logs, and a traceback
is never shown to the user because it can quote the brief. An access code
guards every route except the health check and the About page, and the server
refuses to accept documents at all if no code is set.

| Variable | |
|---|---|
| `APP_PASSWORD` | required; the shared access code |
| `TESTER_CODES` | optional; `code=Name,code=Name`, one code per tester |
| `ALERT_WEBHOOK_URL` | optional; failures, feedback and state requests are POSTed here |
| `SECRET_KEY` | required in production; signs the session cookie |
| `RESULT_TTL` | seconds a result stays downloadable (default 1800) |
| `MAX_UPLOAD_MB` | default 25 |

### What the beta records

The operator never sees a document, so the app records the shape of what
happened instead. `web/events.py` writes one JSON line per event to stderr,
which Railway keeps as the process log:

- **`run`** -- who (the tester's name from `TESTER_CODES`, or `shared`),
  mode, input (`upload`, `url` or `sample`), format, bytes, the counts the run
  produced (authorities, marks, findings), the outcome (`ok`, `no_table`,
  `cannot_build`, `unreadable`, `rejected`, `too_big`) and the time taken.
- **`failure`** -- the same, plus the exception's *type* and the frames it
  passed through. Never its message: a message can quote the document. The
  error page shows the run id as a reference and asks the tester to quote
  it, which is how a report gets tied to its log line.
- **`feedback`** -- a tester's Yes/No on one finding (the citation string and
  which section it was in), or a free-text note from the box at the bottom
  of any result page. The text they typed and the citation, nothing else.
- **`state_request`** -- a state or court a tester needs read. The
  detectors cover federal, Oregon and California authorities today, and
  another state's statutes show as "not checked" until a reader is added,
  so the upload page asks rather than leaving them to guess.

The last three are also POSTed to `ALERT_WEBHOOK_URL` when it is set, in a
body that Slack and Discord incoming webhooks both accept.

`/about` is open without a code. It says what the tool does, what happens
to a document, how to test, and what it reads; a lawyer can read it before
deciding to sign in. `/sample?mode=review|generate` runs either mode on a
public Oregon appellate brief (`web/samples/`) so a tester need not upload a
client document to see what the output looks like.

Deployment is `railway.toml` plus `.railwayignore`, which keeps `input/` and
`out/` out of the build archive -- the server needs none of the corpus.
Run one worker: finished documents live in that process's memory.

**The table is still built by Word.** The download is a marked document, not a
finished table; the result page says so and gives the Cmd+A, F9 steps. Nothing
on a Linux server can build it, which is why `verify_in_word.py` drives real
Word over AppleScript instead.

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
check_docx.py          pre-flight a .docx: which flags does it need?
verify_marked.py       check a marked .docx for everything Word needs
verify_in_word.py      drive real Word over AppleScript and build the table
make_clean_copy.py     strip marks + printed table, for re-testing a brief
input/                 test corpus + provenance (input/README.md)
toa/                   library
  authority.py         the Authority row model shared by every detector
  classify.py          category labels + Word category numbers
  fields.py            Word TA/TOA field builders (bare complex fields, L15)
  extract.py           docx text extraction (body/tables/footnotes/hyperlinks),
                       offset->run mapping, printed-TOA region finder
  model.py             eyecite pipeline, same-case merging, detector assembly
  docket.py            docket-number case detector
  statute.py           letter-suffixed and symbol-less U.S.C. / C.F.R. detectors
  constitution.py      constitutional-provision detector
  rules.py             federal-rule detector
  oregon.py            ORS / ORCP / ORAP / UTCR detector
  california.py        California code and CCR detector
  guidelines.py        USSG detector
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
