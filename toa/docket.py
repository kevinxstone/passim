"""Detect companion cases cited by DISTRICT-COURT DOCKET NUMBER.

eyecite only recognizes reporter citations (volume/reporter/page), so cases
cited solely by docket number -- e.g. "A-B-D- et al. v. Wamsley, 6:25-cv-02014-AA
(D. Or. 2025)" -- are invisible to it and never reach the TOA. This module fills
that gap with a targeted regex.

Grouping key is the DOCKET NUMBER (same docket = one authority; occurrences
merged). The canonical long_cite is taken verbatim from the brief's own printed
Table of Authorities line when the docket appears there (that is the attorney's
chosen form -- e.g. most drop the "Dkt. N" but the Pichardo entry keeps it); a
body occurrence is the fallback for dockets absent from the printed TOA.
"""

from __future__ import annotations

import re

from toa.authority import Authority, name_looks_suspicious
from toa.extract import find_toa_region

# a docket number: 3:25-cv-2160-AB, 6:25-cv-02014-AA, 3:25-cv-01756-IM,
# 2:24-cr-00123-XYZ (civil, criminal, MDL, misc.; 3-5 digit case seq; 1-3
# letter judge suffix), tolerating a single line-wrap inside (e.g.
# "3:25-cv-01994-\nAB").
_DOCKET = r"\d:\d{2}-(?:cv|cr|md|mc|civ)-\d{3,5}-\s*[A-Z]{1,3}"
_DOCKET_RE = re.compile(_DOCKET)
DOCKET_RE = _DOCKET_RE

# a party name: a capitalized word (may contain . - ' &) then more capitalized
# words, "et al." / "et. al" / "et. al." tolerated (with or without the period
# after "et").
_NAME = (r"[A-Z][A-Za-z0-9.\-'&]*"
         r"(?:[ ,]+(?:et\.?\s*al\.?|[A-Z][A-Za-z0-9.\-'&]*))*?")

# a full docket citation on ONE (whitespace-normalized) line:
#   Party v. Party[, No.] <docket>[, ECF N][, Dkt. N][ at N] (<court year>)
# The optional "No. " prefix and the free-form middle before the court paren
# ("ECF 25", ", ", "Dkt. 78", " at 3") are what CLEAR added over MJMA.
_CITE_RE = re.compile(
    r"(?P<party>" + _NAME + r"\s+v\.?\s+" + _NAME + r")"
    r",\s*(?:No\.?\s*)?(?P<docket>" + _DOCKET + r")"
    r"(?P<mid>[^()]{0,45}?)"
    r"\s*\((?P<court>[^)]*\d{4})\)"
)

# preceding-word signals that mean the party name really starts here (so a
# capitalized preceding token is NOT a dropped-prefix), vs connectors that mean
# the party phrase continued before the match.
_LEADIN_RE = re.compile(r"(?:^|[.;(\n]|\bSee\b|\be\.g\.|\bat\b|filed\b)\s*$")


_SEQ_ZEROS_RE = re.compile(r"-0+(\d)")


def _norm_docket(text: str) -> str:
    """Comparison key for a docket number: whitespace removed and leading
    zeros dropped from the case-sequence number, so "3:25-cv-01756-IM" and
    "3:25-cv-1756-IM" (the same case, as briefs commonly print it both ways)
    group together."""
    return _SEQ_ZEROS_RE.sub(r"-\1", re.sub(r"\s+", "", text))


def normalize_docket(text: str):
    """Comparison key of the first docket number in `text`, or None."""
    m = _DOCKET_RE.search(text)
    return _norm_docket(m.group()) if m else None


def _canonical_long_cite(full_text, docket_norm, toa_region):
    """Verbatim long_cite from the printed-TOA line for this docket, if present.

    The TOA row is its own line, so we take [line-start .. closing paren of the
    court-year], whitespace-normalized. Returns None if the docket is not in the
    printed-TOA region (caller falls back to a body occurrence)."""
    if toa_region is None:
        return None
    r_start, r_end = toa_region.start, toa_region.end
    for m in _DOCKET_RE.finditer(full_text):
        if not (r_start <= m.start() < r_end):
            continue
        if _norm_docket(m.group()) != docket_norm:
            continue
        line_start = full_text.rfind("\n", 0, m.start()) + 1
        paren_open = full_text.find("(", m.end())
        if paren_open == -1:
            continue
        paren_close = full_text.find(")", paren_open)
        if paren_close == -1:
            continue
        return " ".join(full_text[line_start:paren_close + 1].split())
    return None


def _plaintiff(party: str) -> str:
    """First party (short cite): text before ' v.', minus a trailing 'et al.'."""
    left = re.split(r"\s+v\.?\s+", party, maxsplit=1)[0]
    left = re.sub(r",?\s*et al\.?$", "", left).strip()
    return left


_DECL_RE = re.compile(r"declaration|decl\.|filed at", re.IGNORECASE)
_STOP_WORDS = {"see", "in", "at", "filed", "declaration", "decl", "of",
               "e.g", "cf", "accord", "citing", "quoting"}


def _party_start(full_text: str, docket_start: int) -> int:
    """Approximate the char offset where this cite's PARTY NAME begins, by
    finding the ' v.' just before the docket and walking back over the
    plaintiff's name tokens to the nearest clause boundary / lead-in word."""
    win_start = max(0, docket_start - 100)
    window = full_text[win_start:docket_start]
    v_hits = list(re.finditer(r"\sv\.?\s", window))
    if not v_hits:
        return docket_start
    i = win_start + v_hits[-1].start()
    while i > 0 and full_text[i - 1] in " \t\n":
        i -= 1
    pstart = i
    for _ in range(8):
        k = i
        while k > 0 and full_text[k - 1] in " \t\n":
            k -= 1
        if k == 0:
            break
        j = k
        while j > 0 and full_text[j - 1] not in " \t\n":
            j -= 1
        token = full_text[j:k]
        if token.lower().strip(".,;") in _STOP_WORDS:
            break
        pstart = j
        i = j
    return pstart


def _is_declaration_context(full_text: str, docket_start: int) -> bool:
    """True iff the ~80-char lookback anchored at the party-name start mentions a
    declaration / 'filed at' (an evidentiary reference, not a cited authority)."""
    pstart = _party_start(full_text, docket_start)
    return bool(_DECL_RE.search(full_text[max(0, pstart - 80):pstart]))




def find_docket_citations(full_text: str, exclude_declaration: bool = False,
                          toa_region=None):
    """Return (authorities, excluded) for docket-number companion cases.

    Grouped by docket number. `occurrences` holds the mark anchors -- a 1-char
    span ending at each docket-number's end (in-body AND printed-TOA hits; the
    TOA ones are skipped later by mark_document's region guard, exactly like
    eyecite authorities). Category is always Cases.

    When `exclude_declaration` is set, a docket authority is dropped iff ALL of
    its occurrences are declaration-context (an evidentiary "Declaration ... /
    filed at ..." reference rather than a cited authority, e.g. Clear Clinic v.
    Noem). `excluded` is the list of dropped long_cites (for the audit).

    `toa_region` is the caller's extract.find_toa_region result (computed here
    when not supplied) -- the printed-TOA line for a docket is the preferred
    source of its long cite.
    """
    if toa_region is None:
        toa_region = find_toa_region(full_text)

    # --- pass A: canonical party/court per docket from clean (no 'at') cites,
    #     read off the whitespace-normalized text so line-wraps don't matter ---
    norm = " ".join(full_text.split())
    meta: dict[str, dict] = {}
    for m in _CITE_RE.finditer(norm):
        dn = _norm_docket(m.group("docket"))
        mid = m.group("mid") or ""
        has_at = " at " in mid
        dkt_m = re.search(r"Dkt\.?\s*\d+", mid)
        party = " ".join(m.group("party").split())
        entry = meta.setdefault(dn, {"clean": None, "any": None})
        record = {
            "party": party,
            "docket": m.group("docket"),
            "dkt": (dkt_m.group(0) if dkt_m else ""),
            "court": " ".join(m.group("court").split()),
        }
        # prefer the shortest party for a docket (drops lead-in words like
        # "Declaration of Emily Ryo, ")
        if entry["any"] is None or len(party) < len(entry["any"]["party"]):
            entry["any"] = record
        if not has_at and (entry["clean"] is None
                           or len(party) < len(entry["clean"]["party"])):
            entry["clean"] = record

    # --- pass B: every in-text docket occurrence that is part of a 'v.' cite
    #     (excludes the page-header "Case 6:25-cv-02011-MTK Document" dockets) ->
    #     mark anchors, grouped by docket ---
    # each occurrence carries its span AND whether it is declaration-context
    spans: dict[str, list] = {}
    for m in _DOCKET_RE.finditer(full_text):
        pre = full_text[max(0, m.start() - 60):m.start()]
        if not re.search(r"\sv\.?\s", pre):
            continue
        dn = _norm_docket(m.group())
        decl = _is_declaration_context(full_text, m.start())
        spans.setdefault(dn, []).append(((m.end() - 1, m.end()), decl))

    authorities: list[Authority] = []
    excluded: list[str] = []
    for dn, hits in spans.items():
        info = meta.get(dn)
        if info is None:
            continue  # a docket with no parseable 'Party v. Party, ... (year)'
        long_cite = _canonical_long_cite(full_text, dn, toa_region)
        record = info["clean"] or info["any"]
        if long_cite is None:
            # not in the printed TOA -> reconstruct from a body occurrence,
            # dropping the 'at N' pincite, keeping any 'Dkt. N'
            dkt = f", {record['dkt'].lstrip(', ')}" if record["dkt"] else ""
            long_cite = (f"{record['party']}, {record['docket']}"
                         f"{dkt} ({record['court']})")
            long_cite = " ".join(long_cite.split())

        # drop dockets that are ONLY ever a declaration/filed-at reference
        if exclude_declaration and all(decl for _span, decl in hits):
            excluded.append(long_cite)
            continue

        occ = [span for span, _decl in hits]
        short_cite = _plaintiff(record["party"])
        authorities.append(Authority(
            long_cite=long_cite,
            short_cite=short_cite,
            category_label="Cases",
            occurrences=occ,
            truncated=name_looks_suspicious(long_cite),
        ))
    return authorities, excluded
