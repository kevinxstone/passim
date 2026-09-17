# Outreach

Not part of the tool. This is prospecting: who files briefs that need a Table
of Authorities, and how to reach them.

## `pull_attorneys.py`

Pulls attorney-of-record contact blocks from
[CourtListener](https://www.courtlistener.com)'s RECAP archive, which is PACER
data donated by its users. Free Law Project runs it, and also maintains
eyecite, the citation parser this repo already depends on.

```bash
export COURTLISTENER_TOKEN=...          # free, from courtlistener.com/profile/api/
.venv/bin/python outreach/pull_attorneys.py --court ca9 --since 2025-01-01
.venv/bin/python outreach/pull_attorneys.py --court ord --since 2025-01-01 --state OR
```

Output is `outreach/leads.csv`: name, firm, email, phone, the case they
appeared in, their role, and the raw PACER contact block so any row can be
checked by hand. Both the CSV and the response cache are gitignored — the
script is shared, what it collects is not.

### Which court to pull

The API knows who appeared. It does not know whether a filing had a table of
authorities, so the court stands in for that:

| `--court` | Why |
|---|---|
| `ca9` | FRAP 28(a)(2) **requires** a table of authorities in every principal brief, so counsel of record on a merits appeal files them by rule. Highest signal. |
| `ord` | District of Oregon. Substantive motion briefs usually carry one, routine filings do not. Lower hit rate, but local. |

`--state OR` keeps only attorneys whose PACER address is in Oregon, which
matters because large Oregon filings are full of pro hac vice counsel from
elsewhere.

### Rate limits shape everything

CourtListener allows **5 requests/minute, 50/hour, 125/day**, whichever bites
first, and one docket costs one request. So a day's budget is about a hundred
dockets, and the script is built to be stopped and resumed:

- every response is cached on disk, so a re-run costs nothing for what it has;
- every processed docket is checkpointed in `done-<court>.json`;
- the request budget is persisted, so two runs in one afternoon share one
  daily allowance instead of blowing through it;
- when the day's budget runs out it says so and writes what it has.

Run it once a day for a week and you have a real list. There is no faster
setting, and asking for one gets the token throttled.

### Caveats worth keeping in mind

- **RECAP is contributed, not complete.** It holds what people have donated.
  Absence from these results is not absence from the court.
- **`contact_raw` is free text** as PACER printed it. `firm_from_contact` is a
  heuristic; the raw block stays in the CSV so you can check any row.
- **Government and pro hac vice counsel** show up in volume. Filter before
  writing to anyone.

## `oregon-opinions/`

Who files briefs in the Oregon appellate courts, from the courts' own opinions.
Every written opinion of the Oregon Supreme Court and Court of Appeals names the
lawyers who argued and who were "on the brief", and ORAP 5.35 requires an index
of authorities in every brief they filed. So the counsel block is a public list
of proven table-of-authorities filers, ranked by how often they appear.

```bash
.venv/bin/python outreach/oregon-opinions/or_counsel.py 2024-09-01   # list + download
.venv/bin/python outreach/oregon-opinions/or_parse.py               # parse + rank
.venv/bin/python outreach/oregon-opinions/benchmark.py              # detectors over the corpus
```

- `or_counsel.py` pages CourtListener's free search API for both courts since a
  date and downloads each opinion PDF, from the Oregon Judicial Department's
  ContentDM server first (CourtListener's storage bucket rate-limits at four
  parallel requests; the OJD server sometimes returns an HTML viewer page
  instead of the PDF, which the script rejects). Everything is cached; re-runs
  are free.
- `or_parse.py` parses the counsel block ("X argued the cause for appellant.
  Also on the brief was Y, and Firm LLP.") into `or_counsel_rows.csv` — one
  row per attorney per opinion with firm, sector (government / public-defense
  contractor / private), case type, court, date and URL — and prints the
  ranking in `or_parse_report.txt`. Firm attribution is whatever the opinion
  printed; verify against the OSB directory before writing to anyone.
- `benchmark.py` is not prospecting. It runs the citation detectors over every
  opinion text and reports category totals, unclaimed "acronym + number"
  tokens (the raw material for the next detector — see `LEARNINGS.md` L28) and
  any row that looks like a record cite or docket number.

`pdfs/`, `fulltxt/`, the JSON index and the report are gitignored (241 MB);
`opinions-index.json` maps each PDF's id back to case name, court, date and
URL. Ten of these opinions are tracked in `input/or-opinions/` as a test
fixture.
