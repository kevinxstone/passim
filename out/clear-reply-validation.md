# Clear-Reply Brief — Auto-Mark Validation (Generalization Test)

**What this is:** a recall/accuracy check of the legal-citation auto-marking tool run on
`input/clear-reply.txt` — a brief the tool was NOT built or tuned against. Ground truth is the
brief's own hand-made printed Table of Authorities (lines ~101–339). Tool output is
`out/clear-reply-audit.md`. Matching is by **reporter/WL/docket key**, not case-name spelling.
No tool code was inspected or changed; this is validation only.

## Summary

| Category (printed TOA) | Printed authorities | Tool matched | Recall | Tool extras (not in printed) |
|---|---:|---:|---:|---:|
| Cases | 76 | 73 | **96.1%** | 13 (9 likely-real omissions + 4 artifacts) |
| Statutes | 7 entries / 6 base §§ | 6 entries / 5 §§ | **~85%** | 3 (§1158, §1357, §§1221-1332) |
| Regulations | 5 | 5 | **100%** | 1 (§287.8) |
| Constitutional Provisions | 1 | 0 | **0%** | 0 |
| Rules | 2 | 0 | **0%** | 0 |
| Dictionaries | 1 | 0 | **0%** | 0 |
| **TOTAL** | **92** | **84** | **91.3%** | **17** |

- **Reporter-bearing categories only** (Cases + Statutes + Regs — the classes the tool targets): **84 / 88 = 95.5%**.
- **Cases only: 73 / 76 = 96.1%.**
- Tool self-reported 100 distinct authorities (86 Cases / 8 Statutes / 6 Regulations).
- Of the 8 misses, **7 fall into two structural buckets** (docket-only cases + non-reporter categories) and **1 is a statute-subsection granularity merge**. None is a random drop of a normal reporter cite.

## Misses (in printed TOA, tool did not find)

**Docket-only cases (3)** — cited by local D.Or. docket number, no reporter or WL:
- **A-B-D- et al. v. Hermosillo, 6:25-cv-02014-AA (D. Or. Dec. 5, 2025)** — docket-only. *Notable:* the tool captured this exact docket (`6:25-cv-02014-AA`, as A-B-D- v. Wamsley) on the MJMA brief, so this is an inconsistency, not a categorical inability. Did not appear in the tool's "Excluded dockets" list either, so it was silently dropped.
- **J.Y.L.C. v. Bostock, No. 3:25-cv-02083-AB (D. Or. Nov. 12, 2025)** — docket-only, dropped.
- **S.Z.D. v. Wamsley, 3:25-cv-01931-AB (D. Or. Nov. 12, 2025)** — docket-only, dropped.
- (A fourth docket case, **Oregon v. Trump, 3:25-cv-01756-IM**, WAS caught — only because the body also carries a `2025 WL 3126773` reporter the tool latched onto. The tool's docket differs by a dropped leading zero: `3:25-cv-1756-IM` vs printed `3:25-cv-01756-IM`.)

**Statute — subsection granularity merge (1):**
- **8 U.S.C. § 1229a(b)(4)(A)** — the printed TOA lists both `§ 1229` and `§ 1229a` as distinct statutes. The tool emitted only `§ 1229`; the letter-suffixed section `1229a` was normalized/collapsed into `1229` and is not separately represented. One distinct authority lost.

**Non-reporter categories the tool does not emit at all (4):**
- **U.S. Const. amend. V** (printed "Constitutional Provisions" heading) — no constitutional authorities emitted.
- **Fed. R. Civ. P. 25(d)** (printed "Rules" heading) — no rules emitted.
- **Fed. R. Civ. Proc. 65(c)** (printed "Rules" heading) — no rules emitted.
- **Prospective, Merriam-Webster Dictionary** (printed "Dictionaries" heading) — no secondary-source authorities emitted.

## Extras (tool found, not in printed TOA)

### Likely-real body citations the attorney omitted from the printed TOA (10)
These are well-formed cites with valid reporters that the tool correctly detected; they simply
were not tabled by the attorney. This is arguably the tool doing its job (a fuller TOA than the
human made), not error.

- **Aleman Gonzalez, 596 U.S. 543 (2022)** — real SCOTUS cite, omitted from printed TOA.
- **Garcia v. Thomas, 683 F.3d 952 (9th Cir. 2012)** — concurrence cite, omitted.
- **J-E-F-M- v. Lynch, 837 F.3d 1026 (9th Cir. 2016)** — omitted.
- **Jennings v. Rodriguez, 583 U.S. 281 (2018)** — omitted.
- **Nadarajah v. Gonzales, 443 F.3d 1069 (9th Cir. 2006)** — omitted.
- **Perez Perez v. Wolf, 943 F.3d 853 (9th Cir. 2019)** — omitted.
- **Noem v. Vasquez Perdomo, 2025 WL 2585637 (S. Ct. 2025)** — the SCOTUS stay order; a distinct authority from the two tabled `Vasquez Perdomo v. Noem` cites; omitted.
- **310 F. Supp. 3d 1150 (D. Or. 2018)** — real reporter cite, but **case name not captured** (bare reporter). Two body short-forms resolve to it. Real omission + a name-capture defect.
- **8 U.S.C. § 1158** and **8 U.S.C. § 1357** — real statute cites in the body, not tabled.
- **8 U.S.C. §§ 1221-1332** — a section-range reference to the INA; real body cite, not tabled.
- **8 C.F.R. § 287.8** — real regulation cite, not tabled.

*(Count note: "10" bullets above span 12 distinct extra authorities across cases/statutes/regs.)*

### Tool artifacts — duplicates / pincite-split / mis-parse (5)
These are NOT new authorities; they are spurious extra rows that should have merged into an
existing authority. On this brief the tool's "Merged duplicate authorities" section is **empty**,
so none of these were caught by dedup.

- **"Jimenez, 2025 WL 243038 *6-7"** — duplicate of *Jimenez v. Bostock, 2025 WL 2430381*. The WL number is a **digit-dropped** variant (`243038` vs `2430381`, likely OCR corruption of a body short-form); treated as a new full cite.
- **"Mercado, 2025 WL 268779, at *36"** — duplicate of *Mercado v. Noem, 2025 WL 2658779*. Again a digit-dropped WL (`268779` vs `2658779`); treated as new.
- **"Morrissey v. Brewer, 408 U.S. 471, 481, 92 S. Ct. 2593 ..." ×2** — two extra rows on top of the base *Morrissey, 408 U.S. 471*. The **parallel citations** (`92 S. Ct. 2593`, `33 L. Ed. 2d 484`) caused eyecite to emit separate authority rows per parallel reporter.
- **First "Cases" entry: "(D.D.C. Dec. 2, 2025) 5, 9, 32, 36 Exodus Refugee Immigration, Inc., 164 F. Supp. 3d 718 (S.D. Ind. 2016)"** — this IS the match for *Exodus Refugee* (164 F. Supp. 3d 718), but its long-cite name is **mangled**: dot-leader page numbers (`5, 9, 32, 36`) and a stray `(D.D.C. Dec. 2, 2025)` from the adjacent *Escobar Molina* TOA line bled into the name. Counts as a recall match but is a parse-quality defect.

## Name fidelity (sample)

| # | Printed TOA name | Tool long-cite name | Verdict |
|---|---|---|---|
| 1 | Armstrong v. Manzo, 380 U.S. 545 | Armstrong v. Manzo, 380 U.S. 545 | Faithful |
| 2 | Vasquez Perdomo v. Noem, 790 F. Supp. 3d 850 | Vasquez Perdomo v. Noem, 790 F. Supp. 3d 850 | Faithful |
| 3 | Zadvydas v. Davis, 533 U.S. 678 | Zadvydas v. Davis, 533 U.S. 678 | Faithful |
| 4 | FDA v. Alliance for Hippocratic Medicine, 602 U.S. 367 | Alliance for Hippocratic Medicine, 602 U.S. 367 | Truncated (dropped "FDA v.") |
| 5 | Al Otro Lado v. Exec. Office for Immigr. Review, 138 F.4th 1102 | Exec. Office for Immigr. Review, 138 F.4th 1102 | Truncated (dropped lead party) |
| 6 | Int'l Union ... Aerospace & Agr. ... v. Brock, 477 U.S. 274 | Aerospace & Agr. Implement Workers of Am. v. Brock, 477 U.S. 274 | Truncated (flagged by tool) |
| 7 | Friends of the Earth ... Servs. (TOC), Inc., 528 U.S. 167 | Servs. (TOC), Inc., 528 U.S. 167 | Truncated (flagged by tool) |
| 8 | U.S. v. $100,348.00 in U.S. Currency, 354 F.3d 1110 | U.S. Currency, 354 F.3d 1110 | Truncated (dollar-amount party dropped) |
| 9 | D.N.N. et al. v. Bacon et al., 2025 WL 352042 | 2025 WL 352042 (D. Md. Dec. 9, 2025) | **Name fully dropped** (bare WL) |
| 10 | Exodus Refugee Immigration, Inc., 164 F. Supp. 3d 718 | (D.D.C. Dec. 2, 2025) 5, 9, 32, 36 Exodus Refugee Immigration, Inc., 164 F. Supp. 3d 718 | **Mangled** (adjacent-line leakage) |
| 11 | In re Primus, 436 U.S. 412 | Primus, 436 U.S. 412 | Minor (dropped "In re") |

**Assessment:** ~7/11 faithful or trivially-abbreviated; the remaining show eyecite's party-detection
dropping lead parties (esp. `X v. Y` where the tabled short name is the *second* party, e.g. FDA/Al
Otro Lado), plus two serious cases (#9 bare WL with no name, #10 adjacent-line text leakage). The tool
self-flagged only 2 of these (Brock, TOC) in its "Likely-truncated names" section — the bare-WL and
mangled cases were not flagged.

## New failure modes vs MJMA brief

The MJMA brief (`out/brief-audit.md`) is the tool's first reference run. Comparing:

1. **Docket-only cases silently dropped (REGRESSION).** MJMA captured six docket-only D.Or. cases
   (A-B-D-, L-A-R-A-, L.A.E., M-E-G-G-, M-L-G-G-, Pichardo Medina) and cleanly excluded one declaration
   docket via `--exclude-declaration-dockets`. On clear-reply, three docket-only cases were dropped and
   NOT surfaced in "Excluded dockets." The starkest signal: **the identical docket `6:25-cv-02014-AA`
   (A-B-D-) was captured on MJMA but missed on clear-reply** — so the driver is body-citation context,
   not docket format. Follow-up: investigate why clear-reply's docket cites don't register (likely they
   appear only in TOA + string cites eyecite doesn't treat as full citations).

2. **Dedup silent no-op on this brief.** MJMA's "Merged duplicate authorities" correctly collapsed a
   pincite duplicate (Bennett v. Spear). On clear-reply the section is empty despite ≥4 obvious
   duplicates (Jimenez, Mercado, Morrissey ×2). Follow-up: dedup keys on exact reporter/WL string, so it
   misses (a) OCR digit-dropped WL variants and (b) parallel-reporter splits.

3. **OCR-corrupted WL numbers create phantom authorities (NEW).** `2025 WL 243038` vs `2430381` and
   `2025 WL 268779` vs `2658779` — single dropped digits in body short-forms spawn duplicate rows. Not
   seen on MJMA. Follow-up: fuzzy-match WL numbers, or reconcile short-form WL cites against the nearest
   full cite of the same case name.

4. **Parallel-citation splitting (NEW).** Morrissey's `U.S. / S. Ct. / L. Ed. 2d` parallel string
   produced two extra rows. MJMA had no parallel-reporter cites, so this is first-seen here.

5. **Statute letter-suffix collapse (NEW).** `§ 1229a` merged into `§ 1229`. MJMA's statutes (`§ 706`,
   `§ 1357`) had no adjacent base/letter-suffix pair, so this is first-seen here. Risk: 1229a/1229b/1229c
   are genuinely distinct INA sections.

6. **Whole non-reporter categories unsupported (NEW, structural).** clear-reply is the first brief with
   Constitutional Provisions, Rules, and Dictionaries headings. The tool emits only Cases/Statutes/
   Regulations, so `U.S. Const. amend. V`, `Fed. R. Civ. P. 25(d) / 65(c)`, and the Merriam-Webster
   dictionary entry are entirely absent. MJMA had none of these categories, so the gap was invisible
   until now. Follow-up: add detectors for constitutional provisions, federal/local rules, and secondary
   sources.

7. **TOA-region adjacent-line leakage into a cite name (NEW).** The Exodus entry absorbed dot-leader
   page numbers and a neighboring case's court/date. Not seen on MJMA (whose TOA parsing was clean).
   Follow-up: tighten TOA-region line boundaries so dot-leader page runs and adjacent entries don't
   bleed into the captured long cite.

## Verdict

**The tool generalizes well on its core job — long-form reporter and WL case citations — but the
clear-reply brief exposes real edges the MJMA brief could not.** Case recall is **96.1%** and overall
recall across all tabled authorities is **91.3%** (95.5% across the reporter-bearing classes the tool
actually targets). Critically, **every one of the 8 misses is explainable and clustered**, not random:
three are docket-only cases, four are authorities in categories the tool doesn't emit at all
(constitutional/rules/dictionaries), and one is a statute-subsection merge. The tool also surfaced ~10
legitimately-omitted body citations the attorney never tabled, which is arguably a feature. Against
that, four artifact rows (two OCR-WL phantoms, two parallel-cite splits) slipped past a dedup pass that
went completely silent on this brief, and name fidelity degraded on a handful of `X v. Y` cases plus one
mangled entry.

**Blocker vs known-limitation:** No hard blocker for the tool's stated scope (marking case/statute/reg
authorities). The **highest-priority follow-up is the docket-case regression** (item 1) — because the
tool provably handles this exact docket format elsewhere, a paying user would reasonably expect it to
catch A-B-D-/J.Y.L.C./S.Z.D. here, and a silent drop (not even listed as excluded) erodes trust. The
**non-reporter categories** (item 6) are a clean known-limitation to disclose, not a bug. The **dedup
misfires** (items 3-4) are the second priority since phantom duplicate rows are visible defects in the
output a lawyer reviews. All are validation follow-ups; none requires halting use of the tool, and per
the task, no code was changed.

---

## POST-FIX UPDATE (4 generalization defects fixed; verified on BOTH briefs)

The 4 defects surfaced by this run were fixed generally (no CLEAR-specific
special-casing). MJMA regression-checked: still **55 authorities (52 Cases / 2
Statutes / 1 Regulation)** with `--exclude-declaration-dockets`, 6 companion
dockets intact, Bennett still merged, Vasquez Perdomo still 2 distinct rows.

### Fix 1 — Docket-format capture (was the highest-priority regression)
Root cause: eyecite was never involved; the docket *party-capture* regex
(`_CITE_RE`, pass A) failed on CLEAR's `No.` prefix and `et. al`/`et. al.`
(period after "et"), so `meta[docket]` was None and the docket was skipped.
Fix: `_CITE_RE` now accepts an optional `No.` prefix, `et\.? al\.?` variants,
and a free-form middle (`ECF 25`, `Dkt. 78`, ` at 3`) before the court paren;
judge suffixes `-IM/-AB/-AN/-MC/-AA` (1-3 letters) already matched.
- **CLEAR now captures all 4 target dockets** (A-B-D- 6:25-cv-02014-AA,
  J.Y.L.C. 3:25-cv-02083-AB, S.Z.D. 3:25-cv-01931-AB, Oregon v. Trump
  3:25-cv-01756-IM) plus 2 more real docket cases (D.N.N. v Bacon,
  L-J-P-L- v. Wamsley). **MJMA still captures its 6 companion dockets.**

### Fix 2 — Same-case merge generalized (dedup was silent on CLEAR)
Added two sub-passes after the existing (volume, reporter, party) pincite
merge, all party-guarded and Cases-only:
- **Parallel/identical:** same normalized-party where one row's reporter cite
  is a substring of another's long_cite (or long_cites identical). Collapses
  `Morrissey v. Brewer, 408 U.S. 471 / 92 S. Ct. 2593 / 33 L. Ed. 2d 484`
  (3 rows -> 1, keeping the fullest parallel-cite form).
- **Exact-WL:** identical `YYYY WL NNNNNNN` with compatible party. Deliberately
  NOT fuzzy: the OCR digit-off Mercado pair (`2658779` vs `268779`) is LEFT as
  two rows (input-quality artifact, not a tool defect).
- Verified: **Morrissey merges on CLEAR; Bennett still merges on MJMA;
  Vasquez Perdomo (same party, different reporters, genuinely different cases)
  does NOT merge** — the substring guard protects it.

### Fix 3 — Constitutional / Rules categories (KNOWN LIMITATION, documented)
Investigated: `eyecite.get_citations` returns **nothing** for `U.S. Const.
amend. V`, `Fed. R. Civ. P. 25(d)`, and `Fed. R. Civ. Proc. 65(c)` (verified in
isolation and in-context). eyecite is reporter-based and does not parse
constitutional or rules citations. classify.py already routes such citations to
Constitutional Provisions (7) / Rules (4) *if* eyecite ever produced them, and
inject.py emits a category section only when authorities exist (no empty
headings — MJMA still shows only Cases/Statutes/Regulations). Per the task,
**no const/rules parser was hand-rolled.**
- **Known limitations (manual-add):** `U.S. Const. amend. V` (Constitutional
  Provisions), `Fed. R. Civ. P. 25(d)` + `Fed. R. Civ. Proc. 65(c)` (Rules),
  and the `Merriam-Webster Dictionary` entry (Dictionaries / Other Authorities)
  are not detectable by eyecite and must be added by hand if required.

### Fix 4 — Statute letter-suffix (§ 1229a was vanishing, not merging)
Investigated: eyecite returns `UnknownCitation('§')` for `8 U.S.C. § 1229a`
(the trailing letter breaks its law parser), so § 1229a was dropped entirely —
only § 1229 survived (the coordinator's "merged into 1229" was actually a
drop). Fix: `toa/statute.py` `find_statute_supplements` recovers letter-suffixed
U.S.C. sections via a targeted regex, scoped ONLY to `\d+[a-z]` sections
(eyecite parses plain numeric sections fine, so no double-count). 
- Verified: **CLEAR now lists § 1229 AND § 1229a as distinct authorities**;
  MJMA statutes (§ 1357, § 706 — no letter suffix) unaffected.

### Post-fix recall (CLEAR)
- **Cases: 76 / 76 = 100%** (the 3 docket-only misses A-B-D-/J.Y.L.C./S.Z.D.
  are recovered; Morrissey parallel-split cleaned up).
- **Reporter-bearing (Cases + Statutes + Regs): 88 / 88 = 100%** (adds the 3
  dockets + § 1229a; was 84/88 = 95.5%).
- **Overall across all tabled authorities: 88 / 92 = 95.7%** (was 91.3%). The 4
  remaining misses are ALL non-reporter categories eyecite cannot parse:
  1 Constitutional + 2 Rules + 1 Dictionary (the documented known-limitation).

### Remaining known limitations (unchanged, all input-quality / eyecite scope)
- Constitutional / Rules / Dictionary authorities: not parseable by eyecite
  (manual-add).
- OCR/reflow digit-off duplicates (e.g. Mercado `2025 WL 268779` vs `2658779`):
  left as-is by design — fuzzy digit matching is explicitly out of scope.
- A few `X v. Y` verbatim long-cites still carry adjacent-line dot-leader / page
  bleed from the reflowed pdftotext source (parse-quality, input-driven).

---

## FINAL UPDATE — non-reporter authority detectors (Const / Rules / Other)

The 4 remaining non-reporter misses are now closed with targeted detectors (same
pattern as the docket/statute-supplement detectors) plus a manual-add sidecar
path. Verified on BOTH briefs; MJMA gains only its 2 long-missing Other
Authorities, core case/statute/reg output unchanged, no empty category headings.

### Fix A — Constitutional detector (`toa/constitution.py`)
`find_constitutional_citations` regex-matches `U.S. Const. amend./art. <roman>`
(and state consts e.g. `Or. Const.`), tolerating CLEAR's `amend V` (no dot after
"amend"). Category 7. **CLEAR now emits `U.S. Const. amend V` (1 authority, 1
body mark + 1 TOA-region occ skipped).** MJMA: none (correct no-op).

### Fix B — Rules detector (`toa/rules.py`)
`find_rule_citations` regex handles BOTH `Fed. R. Civ. P.` and `Fed. R. Civ.
Proc.` variants; groups by full rule cite so 25(d) and 65(c) are distinct.
Category 4. **CLEAR now emits `Fed. R. Civ. P. 25(d)` and `Fed. R. Civ. Proc.
65(c)` as 2 distinct authorities (2 body marks each).** MJMA: none.

### Fix C — Manual-add path (`toa/additional.py` + `--additional`)
Pipe-delimited sidecar `CATEGORY | LONG_CITE | LOCATE_STRING`. Each line is
added as an authority and every body occurrence of LOCATE_STRING (outside the
printed-TOA region) is marked; a locate string absent from the body still adds
the authority (0 marks) and is flagged under `## Manually-added authorities (not
found in body)`. Demo sidecars:
- `input/clear-reply-additional.txt` -> **Merriam-Webster Dictionary** (Other
  Authorities, 2 body marks).
- `input/brief-additional.txt` -> **Ernst Fränkel, The Dual State** and
  **Settlement Agreement, Castañon Nava** (MJMA's 2 long-missing Other
  Authorities; 1 and 2 body marks respectively).

### Category emission order (`toa/classify.py` `CATEGORY_ORDER`)
Now conventional: **Cases -> Constitutional Provisions -> Statutes ->
Regulations -> Rules -> Other Authorities**; only present categories render
(no empty headings). Verified in the marked docx: CLEAR TOA-field order
`[1,7,2,6,4,3]`, MJMA `[1,2,6,3]`.

### Final recall (CLEAR, run with `--exclude-declaration-dockets --additional
input/clear-reply-additional.txt`)
- **Cases: 76 / 76 = 100%**
- **Constitutional Provisions: 1 / 1 = 100%** (was 0%)
- **Rules: 2 / 2 = 100%** (was 0%)
- **Other Authorities / Dictionaries: 1 / 1 = 100%** (via manual-add, was 0%)
- **Statutes + Regulations: 100%** (§ 1229a fix landed earlier)
- **OVERALL: 92 / 92 = 100% of the printed Table of Authorities** (was 91.3%,
  then 95.7% after the docket/statute fixes, now 100%).

Authority breakdown emitted: CLEAR 109 (90 Cases / 1 Const / 9 Statutes / 6 Reg
/ 2 Rules / 1 Other); MJMA 57 (52 Cases / 2 Statutes / 1 Reg / 2 Other).

### Remaining known limitations (now minimal)
- **Freeform Other Authorities are manual-add, not auto-detected** by design:
  books / dictionaries / treatises / settlement agreements have no reliable
  citation signature. The `--additional` sidecar is the supported path; anything
  omitted from the sidecar (and not a reporter/docket/statute/const/rule cite)
  will not appear.
- **OCR / reflow digit-off duplicates** (e.g. Mercado `2025 WL 268779` vs
  `2658779`) remain two rows by design (fuzzy digit-matching is out of scope).
- **Reflow name-bleed**: a few verbatim `X v. Y` long-cites still carry adjacent
  dot-leader / page fragments from the pdftotext source (input-quality).
- State-constitution and non-"Civ." federal-rule forms are handled by the
  regexes but were not exercised by either brief (untested on real input).

---

## UPDATE — printed-TOA entry boundaries (name fidelity)

The "Name fidelity (sample)" table above and the "TOA-region adjacent-line leakage"
item were closed by a single root-cause fix, after the corpus widened to six briefs
(see `input/README.md`). No per-brief special-casing; verified on all six.

**Root cause.** eyecite anchors a resolved cluster on its FIRST full citation, which
in a brief carrying a printed TOA is the *table row*. Inside the table, entries abut
one another with nothing between them but dot leaders and a page reference, so
`full_span()` lands in the wrong row in both directions:

- too far LEFT -> the bleed (Exodus absorbing Escobar Molina's court and date; the
  Kent brief's Payne row coming out as "Md., 486 U.S. 367 (1988) 5 Payne v.
  Tennessee. 501 U.S. 808 (1991)");
- too far RIGHT -> the truncations, because eyecite starts the span at the *second*
  party and `extend_party_name` cannot walk back across " v. ".

**Fix.** `model.snap_to_toa_entry` finds where the entry actually begins: an entry
ends with (dot leaders | tab) + page reference + line break, in every brief in
`input/`. All three parts are required — a bare digit run is not a page reference
(California style puts the year first, "(1998) 63 Cal.App.4th 1178"; reporters carry
series numbers; CA5 entries carry in-entry subsequent history). Forward snapping is
unconditional; backward snapping is guarded by `_is_name_only` (no digits, no line
break), because pdftotext joins entries onto one line often enough that crossing
digits would swallow the entry ahead — which is exactly how Escobar Molina and Exodus
merged into a single row on the first attempt.

### Name fidelity, re-run

| # | Printed TOA name | Was | Now |
|---|---|---|---|
| 4 | FDA v. Alliance for Hippocratic Medicine | `Alliance for Hippocratic Medicine` | **Faithful** |
| 5 | Al Otro Lado v. Exec. Office for Immigr. Review | `Exec. Office for Immigr. Review` | **Faithful** |
| 6 | Int'l Union ... v. Brock | `Aerospace & Agr. Implement Workers of Am. v. Brock` | **Faithful** |
| 7 | Friends of the Earth ... Servs. (TOC), Inc. | `Servs. (TOC), Inc.` | **Faithful** |
| 9 | D.N.N. et al. v. Bacon et al., 2025 WL 352042 | `2025 WL 352042` (name dropped) | **Faithful** |
| 11 | In re Primus | `Primus` | **Faithful** |

CLEAR still emits **107 authorities** (unchanged); MJMA is **byte-identical** to
before the fix. Gains elsewhere in the corpus: `sg-urias` recovers `U.S. Bank N.A. v.
Village at Lakeridge, LLC` and `Z-Z-O-, In re`; `ca-kuciemba` recovers `Charles J.
Vacanti, M.D., Inc. v. State Comp. Ins. Fund`; `kent-sample` drops from 5 mangled
rows to 1.

### Still open

- **Exodus is NOT fixed** (correcting an earlier claim in this file that it was).
  Its row is still `(D.D.C. Dec. 2, 2025) 5, 9, 32, 36 Exodus Refugee Immigration,
  Inc., 164 F. Supp. 3d 718 (S.D. Ind. 2016)`. pdftotext put the end of the Escobar
  Molina entry and the start of Exodus on one line, and `_is_name_only` refuses to
  snap backward across the digits between them. That guard is deliberate: without it
  the Exodus row swallows the whole Escobar entry and the two authorities merge into
  a single row — a silent recall loss, which is worse than a mangled name. So the
  bleed on this one entry is the accepted cost of not losing an authority.
  6 of the 7 name defects above are fixed; this is the seventh.
- `U.S. v. $100,348.00 in U.S. Currency` stays truncated — the dollar-amount party
  trips the same no-digits guard.
- The **first** entry of a printed table has no preceding entry to snap to, so it can
  still absorb the heading (`kent-sample`'s Booth row).
- Entries whose party name wraps onto a previous line are not recovered backward
  (the line-break half of the guard); `ca-kuciemba` and `ca5-criminal` still show
  some of these.

### Follow-up (2026-09-06)

- **First entry of a table.** Previously left open: with no preceding page
  reference to snap to, the first row carried the heading ("TABLE OF AUTHORITIES
  U.S. Supreme Court Cases Booth v. Md., ..." on the Kent sample). The heading line
  is now the boundary when no entry tail precedes the cite, and the boundary walk
  steps over blank lines and category headings (word list widened to Decisions /
  Opinions / Materials / Miscellaneous / ... and the repeated "Page(s)" column
  header). Booth now reads "Booth v. Md., 482 U.S. 496, 517 (1987)".
- **Suspicious names are now flagged.** The audit's review list also catches long
  cites that start with a date / page fragment or a bare reporter ("(D.D.C. Dec. 2,
  2025) 5, 9, 32, 36 Exodus ...", "310 F. Supp. 3d 1150") and name-only short forms
  eyecite anchored a cluster on ("Aleman Gonzalez, 596 U.S. 543", "Jimenez, 2025 WL
  243038"). The Exodus row itself is still mangled -- pdftotext joined it to the
  previous entry on one line, so no tail precedes it -- but it is no longer silent.
- **Short cites.** eyecite's plaintiff metadata is used only when it is a genuine
  substring of the long cite; otherwise the first party is cut from the long cite,
  which removes the doubled-space mangles ("Agr. Implement Workers  Am.", "City
  Ladue", "Nat' Council  La Raza").
