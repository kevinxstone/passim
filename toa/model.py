"""Authority model + eyecite-driven authority extraction.

An Authority is one row of the Table of Authorities: a canonical `long_cite`
(the exact string Word groups TOA rows by -- MUST be byte-identical across every
occurrence), a `short_cite`, a category, and the list of run-offset spans where
a TA mark should be stamped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from eyecite import get_citations, resolve_citations
from eyecite.models import (
    FullCaseCitation,
    FullJournalCitation,
    FullLawCitation,
)

from toa.classify import classify


@dataclass
class Authority:
    long_cite: str
    short_cite: str
    category_label: str
    category_num: int
    # each occurrence is a (start, end) span into full_text
    occurrences: list = field(default_factory=list)
    # set when the party name was likely truncated by eyecite / capture (a
    # dropped leading phrase) -- surfaced in the audit, not auto-fixed
    truncated: bool = False


def format_long_cite(full_citation) -> str:
    """Canonical display string for the TA \\l switch.

    THE SAME string must be stamped on every occurrence of an authority -- Word
    groups TOA rows by exact \\l match, so this is the #1 correctness rule.

    Cases:  "Plaintiff v. Defendant, VOL REPORTER PAGE (YEAR)"
    Laws:   the matched text (e.g. "8 U.S.C. § 1357").
    Fallback: matched_text() whenever case-name parts are missing.
    """
    if isinstance(full_citation, FullCaseCitation):
        md = full_citation.metadata
        plaintiff = (getattr(md, "plaintiff", None) or "").strip()
        defendant = (getattr(md, "defendant", None) or "").strip()
        groups = full_citation.groups or {}
        vol = groups.get("volume")
        reporter = groups.get("reporter")
        page = groups.get("page")
        if plaintiff and defendant and vol and reporter and page:
            cite = f"{plaintiff} v. {defendant}, {vol} {reporter} {page}"
            year = getattr(md, "year", None)
            if year:
                cite += f" ({year})"
            return cite
        return full_citation.matched_text()

    # FullLawCitation, FullJournalCitation, anything else
    return full_citation.matched_text()


# Party-name recovery vocabulary. Connectors are the lowercase words eyecite's
# party detector stops at (so it starts the span AFTER them); we walk back over
# them to reattach the dropped leading words.
_EXT_CONNECTORS = {"for", "the", "of", "del", "ex", "rel.", "&"}
# citation signals / lead-ins that must NOT be pulled into the party name.
_EXT_SIGNALS = {"see", "in", "accord", "cf.", "e.g.,", "citing", "quoting",
                "and", "but"}


def _is_cap_name_word(token: str) -> bool:
    """A capitalized name word: starts A-Z, otherwise only letters and the
    in-name punctuation . - ' & (e.g. "Ctr.", "Ass'n", "United")."""
    if not token or not (token[0].isalpha() and token[0].isupper()):
        return False
    return all(c.isalpha() or c in ".-'&" for c in token)


def extend_party_name(full_text: str, full_span_start: int) -> int:
    """Recover a party prefix eyecite dropped by starting its full_span() at a
    lowercase connector ("the Wild Rockies" <- "Alliance for the Wild Rockies").

    Walk LEFT from `full_span_start`, token by token (token = maximal run of
    non-whitespace). Include capitalized name words and mid-name connectors
    ({for,the,of,del,ex,rel.,&}). STOP without including when the token starts
    lowercase and is not a connector, is/contains a digit, is dot-leaders or
    punctuation, is a citation signal (See/In/Cf./e.g.,/...), when a newline
    separates it (a printed-TOA line boundary / sentence end), or after 6 tokens.
    Return the offset of the LEFTMOST kept capitalized word (leading connectors
    are trimmed), or the original start if nothing valid was recovered.
    """
    i = full_span_start
    kept_cap_start = full_span_start
    for _ in range(6):
        # whitespace separating the previous token from position i
        k = i
        while k > 0 and full_text[k - 1] in " \t\n":
            k -= 1
        if k == 0:
            break
        if "\n" in full_text[k:i]:
            break  # printed-TOA line boundary / sentence end -- don't cross
        # gather the token ending at k
        j = k
        while j > 0 and full_text[j - 1] not in " \t\n":
            j -= 1
        token = full_text[j:k]
        low = token.lower()
        if any(ch.isdigit() for ch in token):
            break
        if low in _EXT_SIGNALS:
            break
        if _is_cap_name_word(token):
            kept_cap_start = j          # candidate name start
        elif low in _EXT_CONNECTORS:
            pass                        # mid-name connector -- keep walking
        else:
            break                       # lowercase non-connector / leaders / punct
        i = j
    return kept_cap_start


def verbatim_long_cite(anchor, full_text: str):
    """Verbatim anchor text via full_span(), whitespace-normalized.

    Preferred over the reconstructed form because eyecite's metadata drops the
    court+date and truncates party names ("Am. Beverage Ass'n" -> "Am. Beverage
    Ass'"). Copying the source text keeps the exact printed cite; " ".join(...)
    collapses reflow newlines ("785 F. Supp.\\n\\n3d 672" -> "785 F. Supp. 3d
    672"). The span start is first extended left via extend_party_name to
    reattach any party prefix eyecite dropped at a lowercase connector.

    Returns None (caller falls back to format_long_cite) when a sanity check
    fails:
      - full_span() unavailable / raises;
      - the normalized text does not contain the reporter cite (volume reporter
        page) or is shorter than it -- means the span didn't capture the cite;
      - the span over-extended across a citation boundary (more than one " v. ",
        which happens when a following short cite chains back to this anchor and
        eyecite widens full_span to swallow the intervening full cite).
    """
    try:
        start, end = anchor.full_span()
    except Exception:
        return None
    start = extend_party_name(full_text, start)
    normalized = " ".join(full_text[start:end].split())
    reporter_cite = " ".join(anchor.matched_text().split())
    if not reporter_cite or reporter_cite not in normalized:
        return None
    if len(normalized) < len(reporter_cite):
        return None
    if normalized.count(" v. ") > 1:
        return None
    return normalized


def format_short_cite(full_citation, long_cite: str) -> str:
    """Short form for the TA \\s switch: plaintiff name for cases, matched text
    for laws. Falls back to the first comma-delimited chunk of the long cite."""
    if isinstance(full_citation, FullCaseCitation):
        plaintiff = (getattr(full_citation.metadata, "plaintiff", None) or "").strip()
        if plaintiff:
            return plaintiff
        return long_cite.split(",")[0].strip()
    return full_citation.matched_text()


# Preceding-token analysis for truncation detection.
_CONNECTORS = {"for", "the", "del", "rel.", "ex", "of"}
_SIGNALS = {"see", "cf.", "cf", "e.g.", "e.g.,", "accord", "citing",
            "quoting", "in", "at", "and", "but", "quoted"}


def _preceding_token(full_text: str, pos: int):
    """The whitespace-delimited token ending just before `pos` (skipping
    trailing whitespace) and the index where it starts."""
    i = pos
    while i > 0 and full_text[i - 1].isspace():
        i -= 1
    j = i
    while j > 0 and not full_text[j - 1].isspace():
        j -= 1
    return full_text[j:i], j


def _truncated_by_context(anchor, full_text: str) -> bool:
    """Did eyecite likely drop a leading party phrase? Inspect the token right
    before the anchor's full_span start:
      - a connector ("Ctr. FOR Food Safety", "Valle DEL Sol", "United States ex
        REL. Accardi", "Alliance for THE Wild Rockies") => truncated;
      - a capitalized word that is not a citation signal and is not itself
        introduced by a clause boundary => truncated;
      - otherwise not.
    """
    try:
        start = anchor.full_span()[0]
    except Exception:
        return False
    # evaluate the token before the EXTENDED start: if extend_party_name already
    # reattached the dropped prefix, the recovered name is complete and should
    # not be flagged.
    start = extend_party_name(full_text, start)
    token, tstart = _preceding_token(full_text, start)
    if not token:
        return False
    low = token.lower().strip(",")
    if low in _CONNECTORS:
        return True
    if token[:1].isupper() and low not in _SIGNALS:
        # was the token itself introduced by a clause boundary? then the party
        # legitimately starts at the token (not a dropped prefix) -> not flagged
        k = tstart
        while k > 0 and full_text[k - 1].isspace():
            k -= 1
        if k == 0:
            return False
        prev = full_text[k - 1]
        if prev in ";(\n":
            return False
        if prev == "." and k >= 2 and full_text[k - 2].islower():
            return False  # sentence-ending period (not an abbreviation dot)
        return True
    return False


def _party_key(long_cite: str) -> str:
    """Normalized party string = long_cite up to the first comma, lowercased +
    whitespace-collapsed."""
    return " ".join(long_cite.split(",")[0].split()).lower()


def _reporter_cite(anchor) -> str:
    """The bare reporter cite (volume reporter page), whitespace-normalized."""
    return " ".join(anchor.matched_text().split())


_WL_RE = re.compile(r"\b\d{4}\s+WL\s+\d+\b")


def _merge_case_pincites(built):
    """Merge duplicate case authorities. Three sub-passes, all Cases-only and
    party-guarded (same volume+reporter but DIFFERENT party never merge):

    1. PINCITE: identical (volume, reporter, normalized-party) at different
       pages (Bennett v. Spear 520 U.S. 154 / 520 U.S. 178) -> keep lowest page.
    2. PARALLEL / IDENTICAL: same normalized-party where one row's reporter cite
       is a substring of another's long_cite, or the long_cites are identical
       (Morrissey v. Brewer 408 U.S. 471 / 92 S. Ct. 2593 / 33 L. Ed. 2d 484
       parallel reporters) -> keep the most complete (longest) long_cite.
    3. EXACT-WL: identical "YYYY WL NNNNNNN" number with compatible party (equal
       or one a substring of the other). Deliberately NOT fuzzy: an OCR digit-off
       WL number (e.g. 2658779 vs 268779) is left as two rows (input quality).

    Returns (authorities, merges) where merges is a list of
    (kept_long_cite, [dropped_labels]).
    """
    merges: list = []

    # --- pass 1: pincite merge on (vol, reporter, party) ---
    groups: dict = {}
    passthrough: list[Authority] = []
    cases: list[dict] = []  # surviving case authorities + merge metadata
    for auth, anchor in built:
        if isinstance(anchor, FullCaseCitation):
            g = anchor.groups or {}
            vol, rep, page = g.get("volume"), g.get("reporter"), g.get("page")
            if vol and rep and page and str(page).isdigit():
                groups.setdefault((vol, rep, _party_key(auth.long_cite)), []).append(
                    (auth, anchor, int(page)))
                continue
            # case without a numeric page still participates in passes 2/3
            cases.append({"auth": auth,
                          "party": _party_key(auth.long_cite),
                          "reporter": _reporter_cite(anchor)})
            continue
        passthrough.append(auth)

    for _key, items in groups.items():
        items.sort(key=lambda x: x[2])  # lowest page first = canonical
        kept, kept_anchor, _pg = items[0]
        if len(items) > 1:
            dropped = []
            for auth, _anchor, pg in items[1:]:
                kept.occurrences = kept.occurrences + auth.occurrences
                kept.truncated = kept.truncated or auth.truncated
                dropped.append(str(pg))
            merges.append((kept.long_cite, dropped))
        cases.append({"auth": kept,
                      "party": _party_key(kept.long_cite),
                      "reporter": _reporter_cite(kept_anchor)})

    # --- pass 2: parallel / identical merge, grouped by normalized-party ---
    def _same_case(a, b) -> bool:
        if a["auth"].long_cite == b["auth"].long_cite:
            return True
        return (a["reporter"] and a["reporter"] in b["auth"].long_cite) or \
               (b["reporter"] and b["reporter"] in a["auth"].long_cite)

    by_party: dict = {}
    for c in cases:
        by_party.setdefault(c["party"], []).append(c)

    survivors: list[dict] = []
    for _party, group in by_party.items():
        used = [False] * len(group)
        for i, ci in enumerate(group):
            if used[i]:
                continue
            cluster = [ci]
            for j in range(i + 1, len(group)):
                if used[j]:
                    continue
                if any(_same_case(member, group[j]) for member in cluster):
                    cluster.append(group[j])
                    used[j] = True
            if len(cluster) > 1:
                # keep the most complete (longest) long_cite as canonical
                canonical = max(cluster, key=lambda c: len(c["auth"].long_cite))
                dropped = []
                for member in cluster:
                    if member is canonical:
                        continue
                    canonical["auth"].occurrences = (
                        canonical["auth"].occurrences + member["auth"].occurrences)
                    dropped.append(member["auth"].long_cite)
                merges.append((canonical["auth"].long_cite, dropped))
                survivors.append(canonical)
            else:
                survivors.append(ci)

    # --- pass 3: exact-WL dedup across compatible parties ---
    def _wl(c):
        m = _WL_RE.search(c["auth"].long_cite)
        return " ".join(m.group(0).split()) if m else None

    def _party_compatible(a, b) -> bool:
        pa, pb = a["party"], b["party"]
        return pa == pb or pa in pb or pb in pa

    wl_used = [False] * len(survivors)
    final: list[Authority] = []
    for i, ci in enumerate(survivors):
        if wl_used[i]:
            continue
        wi = _wl(ci)
        cluster = [ci]
        if wi:
            for j in range(i + 1, len(survivors)):
                if wl_used[j]:
                    continue
                cj = survivors[j]
                if _wl(cj) == wi and _party_compatible(ci, cj):
                    cluster.append(cj)
                    wl_used[j] = True
        if len(cluster) > 1:
            canonical = max(cluster, key=lambda c: len(c["auth"].long_cite))
            dropped = []
            for member in cluster:
                if member is canonical:
                    continue
                canonical["auth"].occurrences = (
                    canonical["auth"].occurrences + member["auth"].occurrences)
                dropped.append(member["auth"].long_cite)
            merges.append((canonical["auth"].long_cite, dropped))
            final.append(canonical["auth"])
        else:
            final.append(ci["auth"])

    return passthrough + final, merges


def build_authorities(full_text: str, exclude_declaration_dockets: bool = False):
    """Return (authorities, cites, resolved, merges, excluded_dockets).

    - cites    : the raw eyecite citation list (document order)
    - resolved : {Resource: [occurrence citations]} from resolve_citations
    - authorities: one Authority per resolved cluster (anchored on the cluster's
      full citation), PLUS docket-number companion cases, AFTER same-case
      pincite merging. occurrences collect EVERY member's .span() (full + id +
      supra + short). Clusters whose anchor can't be categorized are skipped.
    - merges   : list of (kept_long_cite, [dropped_pages]) from the pincite merge
    - excluded_dockets: docket long_cites dropped when exclude_declaration_dockets
      is set (all-declaration-context dockets, e.g. Clear Clinic v. Noem)
    """
    cites = get_citations(full_text)
    resolved = resolve_citations(cites)

    built: list = []  # (Authority, anchor)
    for resource, occurrences in resolved.items():
        anchor = getattr(resource, "citation", None)
        if anchor is None:
            anchor = occurrences[0]
        # only cluster anchors we can categorize into a TOA category
        if not isinstance(
            anchor, (FullCaseCitation, FullLawCitation, FullJournalCitation)
        ):
            continue
        label, num = classify(anchor)
        # Cases: prefer the verbatim source text (full_span). Laws/journals:
        # matched_text via format_long_cite is already correct ("8 U.S.C. §
        # 1357"). Compute long_cite ONCE from the anchor and stamp it on every
        # occurrence (short/id/supra) -- the identical-\l grouping rule.
        if isinstance(anchor, FullCaseCitation):
            long_cite = verbatim_long_cite(anchor, full_text) \
                or format_long_cite(anchor)
            trunc = _truncated_by_context(anchor, full_text)
        else:
            long_cite = format_long_cite(anchor)
            trunc = False
        short_cite = format_short_cite(anchor, long_cite)
        spans = [occ.span() for occ in occurrences]
        built.append((
            Authority(
                long_cite=long_cite,
                short_cite=short_cite,
                category_label=label,
                category_num=num,
                occurrences=spans,
                truncated=trunc,
            ),
            anchor,
        ))

    authorities, merges = _merge_case_pincites(built)

    # append docket-number companion cases (invisible to eyecite) before marking
    from toa.docket import find_docket_citations
    docket_auths, excluded_dockets = find_docket_citations(
        full_text, exclude_declaration=exclude_declaration_dockets)
    authorities.extend(docket_auths)

    # append letter-suffixed U.S.C. sections eyecite drops (e.g. § 1229a), only
    # if not already present as an eyecite-derived statute authority
    from toa.statute import find_statute_supplements
    existing = {a.long_cite for a in authorities}
    for supp in find_statute_supplements(full_text):
        if supp.long_cite not in existing:
            authorities.append(supp)

    # append constitutional-provision + federal-rule citations (eyecite parses
    # neither). Dedup by mark-anchor span in case eyecite ever overlaps.
    from toa.constitution import find_constitutional_citations
    from toa.rules import find_rule_citations
    marked_spans = {s for a in authorities for s in a.occurrences}
    for extra in (find_constitutional_citations(full_text)
                  + find_rule_citations(full_text)):
        extra.occurrences = [s for s in extra.occurrences
                             if s not in marked_spans]
        authorities.append(extra)
        marked_spans.update(extra.occurrences)

    return authorities, cites, resolved, merges, excluded_dockets
