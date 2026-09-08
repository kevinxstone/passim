"""eyecite-driven authority extraction.

Runs eyecite over full_text, resolves short forms back to their parents, builds
one Authority row per resolved cluster (with a canonical `long_cite` that is
byte-identical across every occurrence -- Word groups TOA rows by exact \\l
match), merges same-case duplicates (pincites, parallel reporters, exact-WL),
then appends the regex-detector rows eyecite cannot see (docket-number cases,
letter-suffixed and symbol-less statutes, constitutional provisions, federal
rules, Oregon and California codes and rules, sentencing guidelines).
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass, field

from eyecite import get_citations, resolve_citations
from eyecite.models import (
    FullCaseCitation,
    FullJournalCitation,
    FullLawCitation,
)

from toa.authority import Authority, name_looks_suspicious
from toa.classify import classify
from toa.california import find_california_citations
from toa.constitution import find_constitutional_citations
from toa.docket import find_docket_citations, normalize_docket
from toa.guidelines import find_guideline_citations
from toa.oregon import find_oregon_citations
from toa.rules import find_rule_citations
from toa.statute import find_bare_law_citations, find_statute_supplements


@dataclass
class AuthorityResult:
    """Everything build_authorities knows, for marking and the audit.

    authorities  one Authority per TOA row (after merging), detectors included
    cites        the raw eyecite citation list (document order)
    resolved     {Resource: [occurrence citations]} from resolve_citations
    merges       list of (kept_long_cite, [dropped_labels]) -- pincite, parallel
                 reporter, exact-WL, and docket-vs-reporter merges
    excluded_dockets  docket long_cites dropped by exclude_declaration_dockets
    """

    authorities: list = field(default_factory=list)
    cites: list = field(default_factory=list)
    resolved: dict = field(default_factory=dict)
    merges: list = field(default_factory=list)
    excluded_dockets: list = field(default_factory=list)

    def occurrence_map(self) -> dict:
        """{id(eyecite citation object): Authority} for every occurrence that
        was actually stamped, AFTER merging -- so the audit names the same
        parent long_cite that the docx carries."""
        return {id(src): auth
                for auth in self.authorities for src in auth.sources}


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
    return _SINGLE_SECTION_RE.sub(r"§\1", full_citation.matched_text())


# "8 U.S.C. §§ 1252(a)(5), (b)(9)" reaches eyecite as "8 U.S.C. §§ 1252": the
# subsections are dropped but the plural sign survives, and the table row
# then reads "§§ 1252" for a single section. Collapse it when the cite ENDS at
# one section; a range ("§§ 2201-2202") keeps its plural.
_SINGLE_SECTION_RE = re.compile(r"§§(\s*\d+[a-z]?(?:\.\d+)?)$")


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


# A capitalized word of 5+ letters ending in a period is the end of the
# previous sentence ("...laws of the United States. Gerstein v. Pugh"), not a
# name word -- unless it is one of the Bluebook T6 abbreviations that long.
# Shorter ones ("Corp.", "Inc.", "Sec.", "U.S.") and apostrophe forms ("Ass'n",
# "Comm'n") are never sentence ends in a cite and stay name words.
_SENTENCE_END_RE = re.compile(r"^[A-Z][a-z]{4,}\.$")
_LONG_ABBREVS = {
    "admin.", "agric.", "assocs.", "auths.", "chems.", "consol.", "constr.",
    "contrs.", "coops.", "corps.", "distrib.", "elecs.", "enters.", "envtl.",
    "equip.", "hosps.", "indus.", "pharm.", "prods.", "props.", "servs.",
    "techs.", "transp.", "univs.",
}


def _ends_sentence(token: str) -> bool:
    return (bool(_SENTENCE_END_RE.match(token))
            and token.lower() not in _LONG_ABBREVS)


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
        if _ends_sentence(token):
            break                       # "...the United States. Gerstein v."
        if _is_cap_name_word(token):
            kept_cap_start = j          # candidate name start
        elif low in _EXT_CONNECTORS:
            pass                        # mid-name connector -- keep walking
        else:
            break                       # lowercase non-connector / leaders / punct
        i = j
    return kept_cap_start


# How a printed-TOA entry ends, in every brief in input/: dot leaders (solid
# "......" or spaced ".. . . . .") or a tab, then the page reference ("5",
# "26-29", "5, 9, 32, 36", "passim"), then the line break. Found before a
# citation, it marks where the PREVIOUS entry stopped.
#
# All three parts are REQUIRED, because a bare digit run is not a page
# reference: California style puts the year first ("Arena v. Owens-Corning
# Fiberglas Corp. (1998) 63 Cal.App.4th 1178"), reporters carry series numbers
# ("-- F. Supp. 3d --, 2025 WL 3465518"), and CA5 entries carry in-entry
# subsequent history ("rev'd en banc on other grounds, 123 F.3d 831 (5th Cir.
# 1997)"). Matching any of those would cut the entry in half.
# The leader is a tab, at least THREE dots (solid "....", spaced ". . .", or
# the CA5 mix ".. . ."), or a run of FOUR OR MORE spaces. Two dots is what an
# abbreviation period plus one leader dot looks like, and is not a leader.
#
# The space form is how or-coa-knox aligns its page column -- no dots at all,
# just padding -- and without it not one entry boundary was found in that
# table, so every row snapped back to the heading and 19 of 22 authorities
# lost their party names (L25). Four spaces because prose does not contain
# them and a column does; the lookbehind keeps it off an indented line's
# leading whitespace. Only ever applied inside the printed-TOA region.
_TOA_ENTRY_TAIL = re.compile(
    r"(?:\.(?:\s*\.){2,}|\t|(?<=[)\d\w.,])[ ]{4,})[ \t]*"
    r"(?P<pages>passim|\d+(?:\s*[-–]\s*\d+)?(?:\s*,\s*\d+(?:\s*[-–]\s*\d+)?)*)"
    r"[ \t]*\n")
# the `pages` group is read by toa/review.py; snap_to_toa_entry only wants the
# match bounds, so capturing here costs it nothing

# how far back to look for that marker (a wrapped entry plus its neighbour)
_TOA_LOOKBACK = 400

# A category heading sitting between two entries ("Cases", "State Court Cases",
# "Secondary Sources", "Federal Decisions", "Legislative Materials"): a short
# digit-free line naming an authority class, optionally followed by the
# "Page(s)" column header a multi-page table repeats at each page top.
_TOA_CATEGORY_LINE = re.compile(
    r"[^\n\d]{0,60}?(?:cases|authorities|provisions|statutes|regulations|"
    r"rules|sources|decisions|opinions|treatises|materials|miscellaneous|"
    r"other|constitutions?|codes?|legislation|history|periodicals|articles|"
    r"books|orders)"
    r"(?:\s+page\(?s?\)?)?\s*:?\n", re.IGNORECASE)

# Table furniture that may sit between an entry boundary and the next entry:
# blank lines, or a category heading line.
_TOA_FURNITURE_LINE = re.compile(
    r"[ \t]*\n|" + _TOA_CATEGORY_LINE.pattern, re.IGNORECASE)


def _is_name_only(full_text: str, start: int, end: int) -> bool:
    """Is `full_text[start:end]` nothing but party-name text?

    Guards the backward half of the entry snap. A digit there means the span
    would swallow something that is not this authority's name -- a neighbouring
    citation, a year, or a page reference. pdftotext routinely joins two
    printed-TOA entries onto one line, and without this the Exodus row absorbed
    the whole Escobar Molina entry ahead of it and the two authorities merged
    into one. A line break means page furniture (numbers, running headers,
    repeated category headings) could be in the way.
    """
    between = full_text[start:end]
    if any(c.isdigit() for c in between):
        return False
    # A wrapped entry is the normal shape in Oregon tables, where the name sits
    # on its own line and the citation is indented under it:
    #
    #     Bella v. Aurora Air, Inc.,
    #           279 Or 13, 17-18, 566 P2d 489 (1977)        9, 14
    #
    # so refusing every line break cost 19 of 22 party names on or-coa-knox.
    # Two breaks is a wrapped name plus the blank line tables put between rows;
    # more than that means page furniture is in the way. The digit test above
    # still does the real work -- a neighbouring entry, a page reference and a
    # running header all carry digits (L25).
    return between.count("\n") <= 2


def snap_to_toa_entry(full_text: str, cite_start: int, toa_region):
    """Where the printed-TOA entry holding the citation at `cite_start` begins,
    or None outside the printed table.

    Inside the table, entries abut one another with nothing between them but
    dot leaders and a page reference, so eyecite's full_span() lands in the
    wrong row in both directions. Too far LEFT gives the bleed -- Payne came
    out as "Md., 486 U.S. 367 (1988) 5 Payne v. Tennessee. 501 U.S. 808
    (1991)", and CLEAR's Exodus row swallowed its neighbour's court and date.
    Too far RIGHT gives the truncation the validation report lists as its worst
    name defects -- "Alliance for Hippocratic Medicine" for FDA v. Alliance,
    "Servs. (TOC), Inc." for Friends of the Earth -- because eyecite starts the
    span mid-name and extend_party_name then stops on the neighbouring entry's
    page digits. So snap to the boundary rather than clamping either way.

    A page reference is an unambiguous end-of-entry marker; any category
    heading following it belongs to the table, not to the entry. Deliberately
    NOT a newline rule: entries wrap ("Air Wis. Airlines Corp. v. Hoeper,\\n
    571 U.S. 237 (2014)") and cutting at the wrap would drop the party name.
    """
    if toa_region is None or not toa_region.covers(cite_start):
        return None
    window = max(cite_start - _TOA_LOOKBACK, 0)
    boundary = None
    for m in _TOA_ENTRY_TAIL.finditer(full_text, window, cite_start):
        boundary = m.end()
    if boundary is None and toa_region.start < cite_start:
        # the FIRST entry has no preceding entry to snap to: the heading line
        # itself is the boundary (Booth came out as "TABLE OF AUTHORITIES U.S.
        # Supreme Court Cases Booth v. Md., ..." without this)
        boundary = full_text.find("\n", toa_region.start) + 1
        if boundary == 0 or boundary > cite_start:
            return None
    if boundary is None:
        return None
    while (h := _TOA_FURNITURE_LINE.match(full_text, boundary, cite_start)):
        boundary = h.end()
    return boundary


# A signal word eyecite sometimes folds into the start of full_span(): "and
# Arce v. United States", "of United States v. Sampson", "and United States v.
# Booker" all shipped as long cites. Stripped after normalisation. Deliberately
# NOT "in" (it would take "In re Primus") and not "or" (Oregon's "Or.").
_LEADING_SIGNAL_RE = re.compile(
    r"^(?:and|but|see\s+also|see|cf\.|accord|compare|citing|quoting|of)\s+",
    re.IGNORECASE)


# the court/year parenthetical that closes a citation: "(9th Cir. 2001)",
# "(D.D.C. Dec. 2, 2025)", "(2025)". Anything after it is a parenthetical
# about the case, not part of the citation, and a table entry stops before it.
_COURT_YEAR_PAREN_RE = re.compile(r"\([^()]*\b(?:1[6-9]|20)\d{2}\)")


# "<vol> <Reporter> <page>, <pin>" where the pin is followed by "," or "(":
# the reporter token is 1-4 words of letters/periods ("U.S.", "F. Supp. 3d",
# "S. Ct.", "Cal. App. 4th", "WL"), the pin a page, a range, or "497 & n.40"
_POSITIONAL_PINCITE_RE = re.compile(
    r"(\b\d+\s+(?:[A-Z][A-Za-z0-9.]*\s+){1,4}\*?\d+)"
    r",\s*\*?\d+(?:\s*[-–]\s*\d+)?(?:\s*&?\s*n\.\s*\d+)?"
    r"(?=\s*[,(])")


def _trim_to_citation(normalized: str, anchor) -> str:
    """Cut a verbatim span down to the citation proper, the way a table entry
    reads: drop the pincite after the reporter page and everything after the
    court/year parenthetical. "A. A. R. P. v. Trump, 605 U.S. 91, 96-98 (2025)
    (applying the voluntary cessation doctrine ...)" becomes "A. A. R. P. v.
    Trump, 605 U.S. 91 (2025)", which is what the hand-built original tables
    (L20). Parallel cites between the page and the year survive."""
    pin = (getattr(anchor.metadata, "pin_cite", None) or "").strip()
    pin = re.sub(r"^at\s+", "", pin)
    if pin:
        normalized = re.sub(
            r",\s*(?:at\s+)?(?:pp?\.\s*)?" + re.escape(pin) + r"(?=\s*[,(]|\s*$)",
            "", normalized, count=1)
    reporter_cite = " ".join(anchor.matched_text().split())
    i = normalized.find(reporter_cite)
    if i >= 0:
        # positional fallback, applied after EVERY reporter cite in the span:
        # a bare page / page range / "497 & n.40" right after a reporter page
        # and followed by another cite or the year paren is a pincite whatever
        # the metadata says. Needed for a parallel cite, where the merge keeps
        # the S. Ct. anchor and only the U.S. anchor knew about ", 481" (L20).
        # ", 92 S. Ct." is not touched: a letter follows the number.
        normalized = _POSITIONAL_PINCITE_RE.sub(r"\1", normalized)
        i = normalized.find(reporter_cite)
        after = i + len(reporter_cite)
        m = _COURT_YEAR_PAREN_RE.search(normalized, after)
        if m:
            return normalized[:m.end()]
        # the span stopped before the year (eyecite ends a parallel cite's
        # first span at its pincite): a table entry still carries the year
        year = getattr(anchor.metadata, "year", None)
        if year and f"({year})" not in normalized:
            normalized = normalized.rstrip(",. ") + f" ({year})"
    return normalized


def verbatim_long_cite(anchor, full_text: str, toa_region=None):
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
    entry_start = snap_to_toa_entry(full_text, anchor.span()[0], toa_region)
    if entry_start is not None and (entry_start > start
                                    or _is_name_only(full_text, entry_start,
                                                     start)):
        # forward: drop the previous entry full_span() bled into.
        # backward: recover a party name eyecite cut mid-way, which
        # extend_party_name cannot because it stops at " v. " -- "Alliance for
        # Hippocratic Medicine" <- "FDA v. Alliance ...".
        start = entry_start
    normalized = _LEADING_SIGNAL_RE.sub("", " ".join(full_text[start:end].split()))
    reporter_cite = " ".join(anchor.matched_text().split())
    if not reporter_cite or reporter_cite not in normalized:
        return None
    if len(normalized) < len(reporter_cite):
        return None
    # trim first: when eyecite's span runs on into the NEXT citation, cutting
    # at this citation's own court/year parenthetical removes the run-on; the
    # guard below then only fires when the run-on survived the cut
    normalized = _trim_to_citation(normalized, anchor)
    if normalized.count(" v. ") > 1:
        return None
    return normalized


def case_long_cite(anchor, full_text: str, toa_region=None) -> str:
    """The long_cite stamped for a case cluster: verbatim source text when the
    sanity checks pass, else the reconstructed form."""
    return (verbatim_long_cite(anchor, full_text, toa_region)
            or format_long_cite(anchor))


_V_SPLIT_RE = re.compile(r"\s+v\.?\s+")


def format_short_cite(full_citation, long_cite: str) -> str:
    """Short form for the TA \\s switch: plaintiff name for cases, matched text
    for laws.

    eyecite's plaintiff metadata is preferred when it is a genuine substring of
    the (verbatim, possibly snapped) long cite -- it is the shortest sensible
    handle ("Arizona"). When it is not (eyecite mangles multi-part names:
    "Agr. Implement Workers  Am." for Int'l Union ... v. Brock), the first
    party is cut from the long cite instead. Last resort: the first
    comma-delimited chunk of the long cite."""
    if isinstance(full_citation, FullCaseCitation):
        plaintiff = (getattr(full_citation.metadata, "plaintiff", None) or "").strip()
        if plaintiff and plaintiff in long_cite:
            return plaintiff
        parts = _V_SPLIT_RE.split(long_cite, maxsplit=1)
        if len(parts) == 2 and parts[0].strip():
            return parts[0].strip()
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
# chars between two mark anchors that count as "the same citation"
_SAME_CITE_REACH = 80


def _merge_cluster(cluster, merges, label=lambda a: a.long_cite):
    """Fold a cluster of same-case Authority rows into the most complete one
    (longest long_cite); record the merge. Returns the survivor."""
    canonical = max(cluster, key=lambda a: len(a.long_cite))
    dropped = []
    for member in cluster:
        if member is canonical:
            continue
        canonical.absorb(member)
        dropped.append(label(member))
    merges.append((canonical.long_cite, dropped))
    return canonical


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
                kept.absorb(auth)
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
                canonical_auth = _merge_cluster([c["auth"] for c in cluster], merges)
                survivors.append(next(c for c in cluster if c["auth"] is canonical_auth))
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
            final.append(_merge_cluster([c["auth"] for c in cluster], merges))
        else:
            final.append(ci["auth"])

    return passthrough + final, merges


def _merge_docket_rows(authorities, docket_auths, merges):
    """A case cited by BOTH a reporter/WL cite and a docket number (e.g.
    "Oregon v. Trump, No. 3:25-cv-01756-IM, 2025 WL 3126773") reaches us twice:
    once from eyecite and once from the docket detector. Fold the docket row
    into the existing case row when the existing long_cite carries the same
    docket number (leading zeros ignored), or when the party keys are identical
    AND the existing row names no docket at all (two suits with the same
    caption but different docket numbers stay distinct). Returns the docket
    rows that remain."""
    remaining = []
    cases = [a for a in authorities if a.category_label == "Cases"]
    for d in docket_auths:
        dn = normalize_docket(d.long_cite)
        party = _party_key(d.long_cite)
        match = None
        for a in cases:
            a_dn = normalize_docket(a.long_cite)
            if dn and a_dn == dn:
                match = a
                break
            if a_dn is None and _party_key(a.long_cite) == party:
                match = a
                break
        if match is None:
            remaining.append(d)
            continue
        # a docket number printed inside the SAME citation as the reporter cite
        # ("No. 3:25-cv-1756-IM, 2025 WL 3126773") would otherwise earn a second
        # mark a few characters from the first; keep only docket occurrences
        # that are not within one citation's reach of an existing mark
        d.occurrences = [
            span for span in d.occurrences
            if not any(abs(span[1] - o[1]) <= _SAME_CITE_REACH
                       for o in match.occurrences)
        ]
        match.absorb(d)
        merges.append((match.long_cite, [d.long_cite]))
    return remaining


# a single section only: a range ("§§ 1221-1332") is its own authority and
# must never absorb a bare cite of its first section
_LAW_KEY_RE = re.compile(
    r"^(\d+)\s+(u\.s\.c\.|c\.f\.r\.)\s+§*\s*(\d+[a-z]?(?:\.\d+)?)\b(?!\s*[-–]\s*\d)")
# the \b is load-bearing: without it the lookahead lets the engine backtrack to
# a shorter section ("122") so that "1-1332" no longer reads as a range


def _law_key(long_cite: str):
    """(title, code, section) for a U.S.C./C.F.R. long cite in either the
    eyecite form ("8 U.S.C. § 1252") or the bare form ("8 U.S.C. 1252"), so the
    two can be recognised as one authority. None for anything else."""
    m = _LAW_KEY_RE.match(" ".join(long_cite.split()).lower())
    return m.groups() if m else None


# "544 U.S.74": a reporter abbreviation glued to its page. eyecite's tokenizer
# never sees a citation there. The digits after the final period of a 1-3
# token capitalized abbreviation are a page when the volume precedes it;
# "F.3d", "Cal.4th" and "9th Cir. 2001" do not match (no period right before
# the digits, or no volume before the abbreviation).
_GLUED_REPORTER_RE = re.compile(
    r"(\b\d{1,4}\s+(?:[A-Z][A-Za-z']{0,6}\.\s?){1,3})(?<=\.)(\d{1,4}\b)")


def _space_glued_reporters(text: str):
    """Insert the missing space; return (spaced text, positions of the
    inserted spaces in the SPACED text, ascending)."""
    out, ins, last = [], [], 0
    for m in _GLUED_REPORTER_RE.finditer(text):
        p = m.start(2)
        out.append(text[last:p])
        ins.append(p + len(ins))
        out.append(" ")
        last = p
    out.append(text[last:])
    return "".join(out), ins


def _unspace(offset: int, ins: list) -> int:
    """Spaced-text offset -> original offset (drop the inserted spaces before it)."""
    return offset - bisect.bisect_left(ins, offset)


# A citation broken across a line, which is what a PDF text extraction does to
# roughly one citation in twenty: "Heckler v. Chaney, 470\nU.S. 821", "568
# U.S.\n\n398", "Jean v. Nelson, 727\n\nF.2d 957". eyecite sees no citation
# there at all, so the authority is never built -- and then its row in the
# printed table is reported as never cited, which is the single largest source
# of false findings on PDF input (L25).
#
# Repaired by writing a space over each newline, which is a SAME-LENGTH
# substitution, so every offset in the document stays valid and nothing has to
# be remapped.
_BROKEN_VOL = re.compile(r"(\b\d{1,4})([ \t]*\n[ \t\n]*)(?=[A-Z][A-Za-z0-9.'’]*[ \t]+\d)")
_BROKEN_PAGE = re.compile(
    r"(\b\d{1,4}[ \t]+(?:[A-Z][A-Za-z0-9.'’]*|\d(?:d|th)\.?)"
    r"(?:[ \t]+(?:[A-Z][A-Za-z0-9.'’]*|\d(?:d|th)\.?)){0,3})([ \t]*\n[ \t\n]*)(?=\d{1,5}\b)")


def _break_spans(text: str, start: int):
    """Whitespace runs inside a citation that should be a single space.

    Yields (from, to) in `text` for the characters to DROP, keeping one space.
    """
    for pattern in (_BROKEN_VOL, _BROKEN_PAGE):
        for m in pattern.finditer(text, start):
            yield m.span(2)               # the whole run; one space replaces it


def repair_line_breaks(text: str, start: int = 0):
    """Rejoin citations split across lines.

    Returns (repaired, removed) where `removed` is the sorted list of ORIGINAL
    offsets that were dropped, so a span in the repaired text maps back with
    `_reoffset`. Collapsing to a single space rather than writing spaces over
    the newlines matters: eyecite will not match "715 F.3d  1127" with two
    spaces any more than with a line break, so a same-length substitution
    looks like a repair and fixes nothing.

    Only from `start` onward, so the front matter is untouched -- the printed
    table is recognised by its line shape and flattening it would destroy the
    structure the entry parser reads.
    """
    cuts = sorted(_break_spans(text, start))
    if not cuts:
        return text, []
    out, removed, last = [], [], 0
    for a, b in cuts:
        if a < last:                      # overlapping matches: keep the first
            continue
        out.append(text[last:a])
        out.append(" ")                   # one space stands in for the run;
        removed.extend(range(a + 1, b))   # position `a` survives, holding it
        last = b
    out.append(text[last:])
    return "".join(out), removed


def _reoffset(offset: int, removed: list) -> int:
    """Repaired-text offset -> original offset."""
    lo, hi = 0, len(removed)
    while lo < hi:                        # how many removals precede it
        mid = (lo + hi) // 2
        if removed[mid] - mid <= offset:
            lo = mid + 1
        else:
            hi = mid
    return offset + lo


def find_citations(full_text: str, *, body_start: int = 0) -> list:
    """eyecite over `full_text`, with the two text defects a real brief carries
    repaired first and every span mapped back so the citations index the
    document as it actually is.

    Repairs, in order:
      1. citations split across a line ("715 F.3d\\n\\n1127") -- rejoined,
         which SHORTENS the text, from `body_start` only;
      2. a reporter glued to its page ("544 U.S.74") -- separated, which
         LENGTHENS it (L21).

    matched_text() reflects the repaired form, so verbatim_long_cite fails its
    substring check for a repaired cite and the reconstructed form is used --
    which prints the citation correctly rather than with the defect.
    """
    joined, removed = repair_line_breaks(full_text, body_start)
    spaced, inserted = _space_glued_reporters(joined)
    cites = get_citations(spaced)
    if not inserted and not removed:
        return cites

    def back(offset: int) -> int:
        return _reoffset(_unspace(offset, inserted), removed)

    for c in cites:
        s0, e0 = c.span()
        fs, fe = c.full_span()            # read BEFORE span_start/end are set
        c.span_start, c.span_end = back(s0), back(e0)
        c.full_span_start, c.full_span_end = back(fs), back(fe)
        md = getattr(c, "metadata", None)
        for attr in ("pin_cite_span_start", "pin_cite_span_end"):
            v = getattr(md, attr, None) if md is not None else None
            if v is not None:
                setattr(md, attr, back(v))
    return cites


def build_authorities(full_text: str,
                      exclude_declaration_dockets: bool = False,
                      toa_region=None) -> AuthorityResult:
    """Run the whole extraction and return an AuthorityResult.

    One Authority per resolved eyecite cluster (anchored on the cluster's full
    citation), AFTER same-case merging, PLUS the detector rows. occurrences
    collect EVERY member's .span() (full + id + supra + short). Clusters whose
    anchor can't be categorized are skipped.

    `toa_region` (extract.find_toa_region) is optional but strongly preferred:
    without it the printed table can supply an authority's long cite. It never
    changes which occurrences are collected, only which one is read for text.
    """
    cites = find_citations(
        full_text,
        body_start=toa_region.body_start if toa_region is not None else 0)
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
        label = classify(anchor)
        # Cases: prefer the verbatim source text (full_span). Laws/journals:
        # matched_text via format_long_cite is already correct ("8 U.S.C. §
        # 1357"). Compute long_cite ONCE from the anchor and stamp it on every
        # occurrence (short/id/supra) -- the identical-\l grouping rule.
        if isinstance(anchor, FullCaseCitation):
            long_cite = case_long_cite(anchor, full_text, toa_region)
            trunc = (_truncated_by_context(anchor, full_text)
                     or name_looks_suspicious(long_cite))
        else:
            long_cite = format_long_cite(anchor)
            trunc = False
        built.append((
            Authority(
                long_cite=long_cite,
                short_cite=format_short_cite(anchor, long_cite),
                category_label=label,
                occurrences=[occ.span() for occ in occurrences],
                truncated=trunc,
                sources=list(occurrences),
            ),
            anchor,
        ))

    authorities, merges = _merge_case_pincites(built)

    # docket-number companion cases (invisible to eyecite), folded into an
    # existing reporter/WL row for the same case where one exists
    docket_auths, excluded_dockets = find_docket_citations(
        full_text, exclude_declaration=exclude_declaration_dockets,
        toa_region=toa_region)
    authorities.extend(_merge_docket_rows(authorities, docket_auths, merges))

    # letter-suffixed U.S.C. sections eyecite drops (e.g. § 1229a), only if not
    # already present as an eyecite-derived statute authority
    existing = {a.long_cite for a in authorities}
    for supp in find_statute_supplements(full_text):
        if supp.long_cite not in existing:
            authorities.append(supp)

    # U.S.C. / C.F.R. written without a section symbol (SG house style). A
    # brief can carry both forms of one section, so a bare row is FOLDED into
    # the eyecite row for the same title + section rather than tabled twice.
    by_law_key = {_law_key(a.long_cite): a for a in authorities
                  if a.category_label in ("Statutes", "Regulations")
                  and _law_key(a.long_cite)}
    for bare in find_bare_law_citations(full_text):
        twin = by_law_key.get(_law_key(bare.long_cite))
        if twin is not None:
            twin.absorb(bare)
        else:
            authorities.append(bare)
            by_law_key[_law_key(bare.long_cite)] = bare

    # constitutional provisions, federal and Oregon rules, Oregon and
    # California codes, sentencing guidelines: eyecite parses none of them.
    # Dedup by mark-anchor span in case eyecite ever overlaps.
    marked_spans = {s for a in authorities for s in a.occurrences}
    for extra in (find_constitutional_citations(full_text)
                  + find_rule_citations(full_text)
                  + find_oregon_citations(full_text)
                  + find_california_citations(full_text)
                  + find_guideline_citations(full_text)):
        extra.occurrences = [s for s in extra.occurrences
                             if s not in marked_spans]
        authorities.append(extra)
        marked_spans.update(extra.occurrences)

    return AuthorityResult(authorities, cites, resolved, merges, excluded_dockets)
