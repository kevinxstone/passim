"""Review an existing Table of Authorities instead of building one.

The safer half of the tool. Building a table produces something a lawyer might
file; reviewing one only reports what is already there against what the brief
actually cites, and every finding points back at text the reader can check.

Three things come out of a comparison:

  MISSING     cited in the body, absent from the printed table. This is the
              finding that matters -- on the brief that prompted this mode,
              ten authorities were cited and never tabled.
  UNCITED     printed in the table, never found in the body. Usually a cite
              that was edited out of the brief and left in the table, or a
              party name the tool could not match back.
  PAGES       in both, but the table's page list disagrees with where the
              citation actually appears.

Every finding carries a Location: the heading it sits under, the sentence
around it, and an estimated page. The page estimate is interpolated from the
table's OWN page numbers for entries that did match, so it is in the
document's real pagination rather than a guess from character offsets -- and
it is only ever shown as approximate.
"""
from __future__ import annotations

import re
from bisect import bisect_left
from dataclasses import dataclass, field

from toa.extract import _BODY_HEADING_RE, _lines
from toa.model import (_space_glued_reporters, _TOA_CATEGORY_LINE,
                       _TOA_ENTRY_TAIL)

# The reporter cite is the join key between a printed entry and a body
# authority: party names get abbreviated differently in a table than in text
# ("Aguilar v. U.S.." for "Aguilar v. U.S. Immigr. & Customs Enf't Div."),
# but "510 F.3d 1" is the same string in both places.
# A reporter token starts with a capital ("F.", "Supp.", "App'x", "Cal.5th")
# OR is a bare series ordinal ("3d", "2d", "4th"). Requiring a capital on every
# token silently dropped "F. Supp. 3d" and "F. Supp. 2d" -- two of the most
# common reporters in a federal brief -- because "3d" does not start with one.
# Those rows then had no key at all and were quietly set aside as uncheckable.
_REP_TOKEN = r"(?:[A-Z][A-Za-z0-9.'’&]*|\d(?:d|th|st|nd)\.?|&)"
_REPORTER_KEY = re.compile(
    rf"\b(\d{{1,4}})\s+({_REP_TOKEN}(?:\s+{_REP_TOKEN}){{0,3}}?)\s+(\d{{1,5}})\b")
_WL_KEY = re.compile(r"\b(\d{4})\s+WL\s+(\d+)\b")
# The section part must admit letters and a hyphenated suffix: "2000bb-1" was
# being truncated to "2000b", so a table row and its body citation keyed
# differently and the row was reported as never cited.
_LAW_KEY = re.compile(
    r"\b(\d+)\s+(U\.S\.C\.|C\.F\.R\.)\s*§*\s*"
    r"(\d+[A-Za-z]*(?:\.\d+)?(?:-\d+[A-Za-z]*)?)", re.I)
# State statutes and court rules. Without these, an ORS citation had no
# identity at all: it could never match a table row, so every one was reported
# missing from a table it was printed in, and every ORS row was filed under
# "could not be checked". Oregon is the jurisdiction this tool was built for,
# so that was the worst gap in it -- and the accuracy measurement could not see
# it, because the checker only knew federal reporters (L27).
_STATE_CODE_KEY = re.compile(
    r"\b(ORS|ORCP|ORAP|UTCR|OEC|CRS|RCW|NRS|MCL|CPLR)\s*"
    r"(\d+[A-Za-z]?(?:\.\d+)*)\s*([A-Z]\b)?", re.I)
# "Lab. Code § 3602", "Penal Code section 12.42", "Civ. Proc. Code § 1005"
_NAMED_CODE_KEY = re.compile(
    r"\b([A-Z][A-Za-z'’]*\.?(?:\s+[A-Z][A-Za-z'’]*\.?){0,3}?\s+Code)"
    r"[,\s]*(?:§+|sections?|subds?\.?)?\s*(\d+[A-Za-z]?(?:\.\d+)*)")

_RULE_KEY = re.compile(
    r"\b(?:Fed\.?\s*R\.?\s*(?:Civ|Crim|App|Evid)\.?\s*P\.?|F\.?R\.?C\.?P\.?)\s*"
    r"(\d+(?:\.\d+)?(?:\([a-z0-9]+\))*)", re.I)
# The three Oregon families the opinion scan surfaced (L28), each with a
# shape the code key above cannot hold: a hyphenated rule number, a
# year/chapter/section triple, and an article/section pair that is written
# two ways ("Or Const, Art I, § 9" in a table, "Article I, section 9" in
# prose). Without these a table row for any of them could never be matched.
_OAR_KEY = re.compile(r"\bOAR\s*(\d{3}-\d{3}-\d{4})", re.I)
_SESSION_KEY = re.compile(
    r"\bOr(?:egon)?\s+Laws\s+(\d{4}),\s*ch(?:apter)?\.?\s+(\d+)"
    r"(?:,?\s*(?:§+|sections?)\s*(\d+[a-z]?))?", re.I)
_USCONST_KEY = re.compile(
    r"\bU\.?S\.?\s+Const\.?,?\s+(amend|art)\.?\s+([IVXL]+)"
    r"(?:,?\s*(?:§|sect?(?:ion)?\.?)\s*(\d+[a-z]?))?", re.I)
_ORCONST_KEY = re.compile(
    r"(?:\bOr(?:egon)?\s+Const(?:itution)?,?\s+Art(?:icle)?\.?|\bArticle)\s+"
    r"([IVXL]+)(\s*\(Amended\))?,?\s*(?:§|sect?(?:ion)?\.?)\s*(\d+[a-z]?)", re.I)


def citation_keys(text: str) -> set:
    """EVERY citation identity in `text`, not just the first.

    A single authority routinely carries more than one: Oregon and California
    print parallel cites ("279 Or 13, 566 P2d 489"), and a table row may give
    subsequent history ("rev\u2019d, 123 F.3d 831"). Keying on the first match
    alone meant a row filed under "279 Or 13" never matched a body citation of
    "566 P2d 489", and the authority was reported missing from a table it was
    sitting in -- 10 of 13 findings on one Oregon brief (L25).
    """
    if not text:
        return set()
    t = " ".join(text.replace("\u2019", "'").replace("\u2018", "'").split())
    t = _space_glued_reporters(t)[0]
    keys = set()
    for m in _WL_KEY.finditer(t):
        keys.add(("wl", m.group(1), m.group(2)))
    for m in _LAW_KEY.finditer(t):
        keys.add(("law", m.group(1), m.group(2).upper().replace(" ", ""),
                  m.group(3).lower()))
    for m in _RULE_KEY.finditer(t):
        keys.add(("rule", m.group(1).lower().replace(" ", "")))
    for m in _STATE_CODE_KEY.finditer(t):
        keys.add(("code", m.group(1).upper(), m.group(2),
                  (m.group(3) or "").upper()))
    for m in _NAMED_CODE_KEY.finditer(t):
        keys.add(("code", re.sub(r"[^a-z]", "", m.group(1).lower()),
                  m.group(2), ""))
    for m in _OAR_KEY.finditer(t):
        keys.add(("code", "OAR", m.group(1), ""))
    for m in _SESSION_KEY.finditer(t):
        keys.add(("sess", m.group(1), m.group(2), m.group(3) or ""))
    for m in _ORCONST_KEY.finditer(t):
        keys.add(("const", "or", m.group(1).upper(),
                  "amended" if m.group(2) else "", m.group(3).lower()))
    for m in _USCONST_KEY.finditer(t):
        keys.add(("const", "us", m.group(1).lower(), m.group(2).upper(),
                  (m.group(3) or "").lower()))
    for m in _REPORTER_KEY.finditer(t):
        keys.add(("cite", m.group(1),
                  re.sub(r"[^a-z0-9]", "", m.group(2).lower()), m.group(3)))
    return keys


def citation_key(text: str):
    """A comparable identity for one authority, or None.

    Deliberately coarse: volume/reporter/page, or the WL number, or
    title/code/section. Two spellings of the same authority must land on the
    same key, and two different authorities must not.
    """
    if not text:
        return None
    # curly quotes reach us from Word ("F. App’x") and straight ones from
    # pdftotext; a table row and its body citation must not key differently
    # over a typographic apostrophe. The glued-reporter repair is the same one
    # find_citations applies, so "544 U.S.74" in a table row keys the same as
    # "544 U.S. 74" in the body (L21).
    t = " ".join(text.replace("’", "'").replace("‘", "'").split())
    t = _space_glued_reporters(t)[0]
    if (m := _WL_KEY.search(t)):
        return ("wl", m.group(1), m.group(2))
    if (m := _LAW_KEY.search(t)):
        return ("law", m.group(1), m.group(2).upper().replace(" ", ""),
                m.group(3).lower())
    if (m := _RULE_KEY.search(t)):
        return ("rule", m.group(1).lower().replace(" ", ""))
    if (m := _REPORTER_KEY.search(t)):
        return ("cite", m.group(1), re.sub(r"[^a-z0-9]", "", m.group(2).lower()),
                m.group(3))
    if (m := _OAR_KEY.search(t)):
        return ("code", "OAR", m.group(1), "")
    if (m := _SESSION_KEY.search(t)):
        return ("sess", m.group(1), m.group(2), m.group(3) or "")
    if (m := _ORCONST_KEY.search(t)):
        return ("const", "or", m.group(1).upper(),
                "amended" if m.group(2) else "", m.group(3).lower())
    if (m := _USCONST_KEY.search(t)):
        return ("const", "us", m.group(1).lower(), m.group(2).upper(),
                (m.group(3) or "").lower())
    return None


# --------------------------------------------------------------------------
# what to call the document
# --------------------------------------------------------------------------
# A filing names itself on its first page, far better than any filename does:
# "p17027coll8_15000.pdf" against "State of Oregon v. Larry Gene Klamroth --
# Respondent's Brief". Both parts are read out of the caption block, which is
# the top of page one in every brief in the corpus.
# A caption is laid out around a line that is just "v.":
#
#     STATE OF OREGON,                  Curry County Circuit Court No. 02CR1345
#           Plaintiff-Respondent,
#           v.
#                                       Appellate Court No. A121044
#     LARRY GENE KLAMROTH,
#           Defendant-Appellant.
#
# so the party names are NOT the lines either side of the "v." -- those are the
# procedural roles and the docket block. Anchor on the "v." and walk outward,
# skipping anything that is a role, a court, or a number.
_V_LINE_RE = re.compile(r"^\s*v[s]?\.?\s*,?\s*$", re.IGNORECASE)
_ROLE_RE = re.compile(
    r"(?i)^\W*(?:and\s+)?(?:plaintiffs?|defendants?|appellants?|appellees?|"
    r"respondents?|petitioners?|movants?|intervenors?|applicants?|amici?"
    r"|amicus curiae|et\s+al)\b[\w\s\-,.]*$")
_COURTISH_RE = re.compile(
    r"(?i)\b(?:no\.|nos\.|case|docket|court|division|circuit|county|"
    r"district|on appeal|appeal from|before the|filed|page \d)\b")
# the same caption written on one line: "Smith v. Jones,"
_INLINE_CAPTION_RE = re.compile(
    r"^\s*(?P<first>[A-Z][A-Za-z0-9.'’\-&() ]{2,60}?)\s+v[s]?\.\s+"
    r"(?P<second>[A-Z][A-Za-z0-9.'’\-&() ]{2,60}?)\s*,?\s*$", re.MULTILINE)
# what the filing calls itself
# The whole shouted line, not a lazy fragment of it: stopping at the first
# keyword gave "Plaintiffs' Opposition To" for a line that reads "PLAINTIFFS'
# OPPOSITION TO DEFENDANTS' MOTION TO DISMISS".
_DOCTYPE_RE = re.compile(
    r"^[ \t]*([A-Z][A-Z’'\-,. ]{0,90}?"
    r"(?:BRIEF|MOTION|RESPONSE|REPLY|PETITION|MEMORANDUM|OPPOSITION|ANSWER)"
    r"[A-Z’'\-,. ]{0,90})[ \t]*$", re.MULTILINE)


def _left_column(line: str) -> str:
    """The caption column of a line.

    A caption sits beside the docket block, and a text extraction flattens the
    two into one line: "STATE OF OREGON,        Curry County Circuit Court No.
    02CR1345". Taking the whole line rejects the party name for the court
    words sitting next to it, so split on the column gap first.
    """
    return re.split(r"\s{3,}", line.strip(), maxsplit=1)[0]


def _party_like(line: str) -> bool:
    """Is this line a party name rather than caption furniture?"""
    t = _left_column(line).strip().strip(",.")
    if not (3 < len(t) < 75):
        return False
    if _ROLE_RE.match(t) or _COURTISH_RE.search(t):
        return False
    if not re.search(r"[A-Za-z]{3}", t):
        return False
    if sum(c.isdigit() for c in t) > 2:
        return False
    return True


def _caption_from_lines(head: str) -> str:
    lines = head.splitlines()
    for i, line in enumerate(lines):
        if not _V_LINE_RE.match(_left_column(line)):
            continue
        before = next((lines[j] for j in range(i - 1, max(-1, i - 6), -1)
                       if _party_like(lines[j])), None)
        after = next((lines[j] for j in range(i + 1, min(len(lines), i + 7))
                      if _party_like(lines[j])), None)
        if before and after:
            a, b = _tidy(_left_column(before)), _tidy(_left_column(after))
            if _sane_party(a) and _sane_party(b):
                return f"{a} v. {b}"
    return ""


# Prose that wandered into the caption block reads far worse than a filename:
# "individually and on behalf of others similarly situated; v. KRISTI NOEM".
# Better to show nothing than something wrong, so anything that does not look
# like a party name is refused.
_PROSE_RE = re.compile(
    r"(?i)\b(?:individually|on behalf of|similarly situated|et\s+al\.?$|"
    r"in (?:his|her|their) (?:official|individual)|as (?:the )?(?:director|"
    r"secretary|commissioner)|a (?:nevada|delaware|california) corporation)\b")


def _sane_party(name: str) -> bool:
    if not (2 < len(name) <= 55):
        return False
    if _PROSE_RE.search(name) or ";" in name:
        return False
    return name[:1].isupper()


def _tidy(name: str) -> str:
    name = " ".join(name.split()).strip(" ,.")
    if name.isupper() and len(name) > 4:          # captions are shouted
        name = name.title().replace("’S", "’s").replace("'S", "'s")
    return name


# A filing's own title is often shouted across two or three lines:
#     PLAINTIFFS’ OPPOSITION TO
#     DEFENDANTS’ MOTION TO DISMISS
# so a line-anchored match returns "Plaintiffs’ Opposition To", which reads as
# broken. Consecutive shouted lines are joined, and a result still ending in a
# preposition is refused -- a filename beats a sentence that stops mid-phrase.
_SHOUTED_RE = re.compile(r"^[ \t]*[A-Z][A-Z0-9’'\-,.() ]{3,90}[ \t]*$")
_DANGLING_RE = re.compile(r"(?i)\b(?:to|of|for|in|on|and|the|a|an|by|with)$")


def _doctype_from_lines(head: str) -> str:
    lines = head.splitlines()
    for i, line in enumerate(lines):
        if not _DOCTYPE_RE.match(line):
            continue
        parts = [line.strip()]
        for j in range(i + 1, min(len(lines), i + 3)):
            nxt = lines[j]
            if _SHOUTED_RE.match(nxt) and not _COURTISH_RE.search(nxt):
                parts.append(nxt.strip())
            else:
                break
        cand = _tidy(" ".join(parts))
        if 4 < len(cand) < 110 and not _COURTISH_RE.search(cand) \
                and not _DANGLING_RE.search(cand):
            return cand
    return ""


def document_title(full_text: str, fallback: str = "") -> str:
    """A human name for the document, from how it names itself.

    Display only: a wrong guess costs nothing but a slightly odd heading, and
    the filename is always there to fall back to.
    """
    head = full_text[:3000]
    caption = _caption_from_lines(head)
    if not caption:
        for m in _INLINE_CAPTION_RE.finditer(head):
            a, b = m.group("first"), m.group("second")
            if _party_like(a) and _party_like(b):
                caption = f"{_tidy(a)} v. {_tidy(b)}"
                break
    doctype = _doctype_from_lines(head)
    if caption and doctype:
        return f"{caption} — {doctype}"
    return caption or doctype or fallback


# --------------------------------------------------------------------------
# reading the printed table
# --------------------------------------------------------------------------
@dataclass
class PrintedEntry:
    """One row of the table as the document prints it."""
    text: str                  # the entry, leaders and page reference removed
    pages: str                 # "15, 16", "passim", or "" if unreadable
    offset: int                # where the row starts in full_text
    category: str = ""         # the category heading it sits under

    @property
    def key(self):
        return citation_key(self.text)

    @property
    def keys(self) -> set:
        return citation_keys(self.text)

    @property
    def page_numbers(self) -> list:
        return [int(n) for n in re.findall(r"\d+", self.pages)]


# A running header or footer that fell inside the table region: the ECF stamp
# a court applies to every page, or the document's own footer. Left in,
# "Page iii - PLAINTIFFS' REPLY ISO MOTION ... 77 Filed 12" becomes a table row
# and then a finding, which is noise of exactly the kind that stops a reader
# trusting the report. Matched and removed LINE BY LINE: the stamp shares its
# segment with the first real row on the page.
_FURNITURE = re.compile(
    r"(?i)\b(?:case\s+\d+:\d+-[a-z]{2}-\d|document\s+\d+\s+filed|"
    r"filed\s+\d{1,2}/\d{1,2}/\d{2,4}|page\s+\d+\s+of\s+\d+|"
    r"pageid|appellate\s+case:)")


def parse_printed_entries(full_text: str, region) -> list:
    """Every row of the printed table, in order.

    Rows are delimited by the leader-and-page-reference tail rather than by
    line breaks, because entries wrap: "Air Wis. Airlines Corp. v. Hoeper,\\n
    571 U.S. 237 (2014)" is one row on two lines.
    """
    if region is None:
        return []
    start = full_text.find("\n", region.start)
    if start < 0:
        return []
    entries, seg, category = [], start + 1, ""
    for m in _TOA_ENTRY_TAIL.finditer(full_text, start, region.end):
        raw = full_text[seg:m.start()]
        seg = m.end()
        # a category heading between two rows belongs to the table, not the row
        for cat in _TOA_CATEGORY_LINE.finditer(raw):
            category = " ".join(cat.group(0).split()).rstrip(":")
        raw = _TOA_CATEGORY_LINE.sub("", raw)
        # Drop the furniture LINE, keep the rest of the segment. Discarding the
        # whole segment threw away the row printed under it -- and because the
        # stamp sits at the top of every page, that was the first authority on
        # each page of the table, silently reported as missing (L26).
        raw = "\n".join(l for l in raw.splitlines() if not _FURNITURE.search(l))
        text = " ".join(raw.split()).strip(" .")
        if not text:
            continue
        entries.append(PrintedEntry(text=text, pages=m.group("pages").strip(),
                                    offset=seg - len(raw), category=category))
    return entries


# --------------------------------------------------------------------------
# where in the document
# --------------------------------------------------------------------------
# A body heading: the named front-matter headings the extractor already knows,
# plus numbered argument headings ("II.", "B.", "1.") which carry the text a
# reader actually navigates by. Kept conservative -- naming the wrong heading
# is worse than naming none.
_ARG_HEADING_RE = re.compile(
    r"(?:[IVXLC]{1,6}\.|[A-Z]\.|\d{1,2}\.)\s+\S.{0,110}$")


def body_headings(full_text: str, region=None) -> list:
    """(offset, text) for every heading in the body, in order."""
    floor = region.body_start if region is not None else 0
    out = []
    for off, line in _lines(full_text):
        if off < floor or not line or len(line) > 130:
            continue
        if _BODY_HEADING_RE.fullmatch(line) or (
                _ARG_HEADING_RE.fullmatch(line) and not line.endswith((",", ";"))):
            out.append((off, line.rstrip(". ")))
    return out


@dataclass
class Location:
    """Where a citation sits, in terms a reader can act on."""
    heading: str = ""          # nearest heading above it
    snippet: str = ""          # the sentence around it, citation included
    highlight: str = ""        # the citation text within `snippet`, to mark up
    page: int | None = None    # estimated, from the table's own numbering
    offset: int = 0

    @property
    def page_label(self) -> str:
        return f"~p. {self.page}" if self.page else ""


def _snippet(full_text: str, start: int, end: int, width: int = 150):
    """The citation with enough either side to recognise the passage.

    Returns (snippet, highlight). Both are whitespace-collapsed the same way,
    so the caller can find the highlight inside the snippet even though the
    source text may have wrapped mid-citation.
    """
    a = max(0, start - width // 2)
    b = min(len(full_text), end + width // 2)
    text = " ".join(full_text[a:b].split())
    return (("… " if a > 0 else "") + text + (" …" if b < len(full_text) else ""),
            " ".join(full_text[start:end].split()))


class PageEstimator:
    """Maps a character offset to a page number in the document's own scheme.

    Built from the entries that DID match: each gives an (offset, page) pair
    from the table's own numbering, and everything between them is linear
    interpolation. That beats guessing from character counts because it is
    anchored to real page numbers the document itself asserts. Approximate by
    construction, and labelled that way wherever it is shown.
    """

    def __init__(self, anchors: list):
        pairs = sorted({(off, pg) for off, pg in anchors if pg})
        self.offsets = [o for o, _ in pairs]
        self.pages = [p for _, p in pairs]

    def page_for(self, offset: int):
        if len(self.offsets) < 2:
            return None
        i = bisect_left(self.offsets, offset)
        if i == 0:
            return self.pages[0]
        if i >= len(self.offsets):
            return self.pages[-1]
        o0, o1 = self.offsets[i - 1], self.offsets[i]
        p0, p1 = self.pages[i - 1], self.pages[i]
        if o1 == o0:
            return p0
        frac = (offset - o0) / (o1 - o0)
        return max(1, round(p0 + frac * (p1 - p0)))


def locate(full_text: str, span, headings: list, pages: PageEstimator) -> Location:
    start, end = span
    i = bisect_left([h[0] for h in headings], start)
    heading = headings[i - 1][1] if i > 0 else ""
    snippet, highlight = _snippet(full_text, start, end)
    return Location(heading=heading, snippet=snippet, highlight=highlight,
                    page=pages.page_for(start), offset=start)


# --------------------------------------------------------------------------
# the comparison
# --------------------------------------------------------------------------
@dataclass
class Finding:
    kind: str                  # "missing" | "uncited" | "pages"
    cite: str                  # the authority, as best we can name it
    category: str = ""
    locations: list = field(default_factory=list)   # where it is cited
    table_pages: str = ""      # what the printed table says
    body_pages: str = ""       # where we actually found it
    times_cited: int = 0


@dataclass
class ReviewResult:
    has_table: bool
    entries: list = field(default_factory=list)     # PrintedEntry
    matched: int = 0
    missing: list = field(default_factory=list)     # cited, never tabled
    uncited: list = field(default_factory=list)     # tabled, never cited
    page_diffs: list = field(default_factory=list)
    unmatched_entries: list = field(default_factory=list)
    withdrawn: int = 0          # findings the second pass could not confirm

    @property
    def clean(self) -> bool:
        return not (self.missing or self.uncited or self.page_diffs)

    @property
    def total_findings(self) -> int:
        return len(self.missing) + len(self.uncited) + len(self.page_diffs)


def review(full_text: str, authorities: list, region) -> ReviewResult:
    """Compare the printed table against what the body actually cites."""
    entries = parse_printed_entries(full_text, region)
    res = ReviewResult(has_table=region is not None and bool(entries),
                       entries=entries)
    if not res.has_table:
        return res

    # every identity a row carries points back at that row
    by_key: dict = {}
    for e in entries:
        for k in e.keys:
            by_key.setdefault(k, e)

    # anchors for the page estimator: an authority we matched, cited in the
    # body, whose table row names a first page
    anchors = []
    for a in authorities:
        e = _row_for(a.long_cite, by_key)
        if e and e.page_numbers:
            body = [s for s, _ in a.occurrences
                    if region is None or not region.covers(s)]
            if body:
                anchors.append((min(body), e.page_numbers[0]))
    pages = PageEstimator(anchors)
    headings = body_headings(full_text, region)

    seen_keys = set()
    for a in authorities:
        akeys = citation_keys(a.long_cite)
        # occurrences outside the front matter are the real citations
        spans = [s for s in a.occurrences
                 if region is None or not region.covers(s[0])]
        if not spans:
            continue
        locs = [locate(full_text, s, headings, pages) for s in sorted(spans)]
        entry = _row_for(a.long_cite, by_key, akeys)
        if entry is None:
            res.missing.append(Finding(
                kind="missing", cite=a.long_cite, category=a.category_label,
                locations=locs, times_cited=len(spans),
                body_pages=_page_list(locs)))
            continue
        seen_keys.update(akeys & set(by_key))
        seen_keys.update(entry.keys)
        res.matched += 1
        found = sorted({l.page for l in locs if l.page})
        listed = entry.page_numbers
        # only claim a mismatch when both sides are readable and the estimate
        # is not merely rounding onto a neighbouring page
        if listed and found and not _pages_agree(listed, found):
            res.page_diffs.append(Finding(
                kind="pages", cite=a.long_cite, category=a.category_label,
                locations=locs, table_pages=entry.pages,
                body_pages=", ".join(str(p) for p in found),
                times_cited=len(spans)))

    for e in entries:
        ekeys = e.keys
        if not ekeys:
            res.unmatched_entries.append(e)
        elif not (ekeys & seen_keys):
            res.uncited.append(Finding(kind="uncited", cite=e.text,
                                       category=e.category, table_pages=e.pages))
    return second_pass(res, full_text, region)


def _row_for(long_cite: str, by_key: dict, keys: set | None = None):
    """The printed row this authority belongs to, matched on ANY shared
    citation identity rather than on one canonical key."""
    for k in (keys if keys is not None else citation_keys(long_cite)):
        if k in by_key:
            return by_key[k]
    return None


# --------------------------------------------------------------------------
# second pass: confirm each finding by a different method
# --------------------------------------------------------------------------
# A finding is produced by matching parsed authorities against parsed table
# rows. Confirming it the same way proves nothing, so the second pass goes back
# to the TEXT and looks for the citation itself. The two disagree whenever a
# citation is present but was never parsed -- a treaty, a law-review article, a
# regulation subsection, a case the extractor mangled -- and in every one of
# those the finding is wrong and the text is right.
#
# Withdrawal is deliberately one-way: this pass can only DROP a finding, never
# add one. A text search is tolerant by design and would invent findings if it
# were allowed to.
# Tolerant of what actually breaks the parser -- a line break or doubled
# spacing inside a citation -- and nothing else. A verifier that matches
# loosely does not merely fail to help: it withdraws TRUE findings, silently,
# which is worse than the false ones it was built to remove. The first version
# rendered a rule key as a bare "\b4\b" and would have deleted every rule
# finding in the corpus against any stray "4" in the brief (L26).
_GAP = r"\s{0,4}"

# Scanned filings reach us through OCR, which makes two mistakes constantly:
# it splits numbers ("313 Or 4 78", "800 P2d 25 9") and it reads letters for
# digits ("94I" for 941, "33I Or 455" for 331, "I2" for 12). The second pass is
# the tolerant layer -- it can only ever WITHDRAW a finding -- so it is the
# right place to absorb that, and the only place it is safe to.
_OCR_DIGIT = {
    "0": "0OoDQ", "1": "1IlJ|", "2": "2Z", "3": "3", "4": "4A",
    "5": "5S", "6": "6G", "7": "7", "8": "8B", "9": "9gq",
}


# The confusion runs both ways: a subdivision letter is read as a digit just as
# often. "ORCP 71 B" is printed "ORCP 718" in a scanned Oregon table.
_OCR_LETTER = {
    "A": "A4", "B": "B8", "D": "D0", "G": "G6", "I": "I1l", "L": "L1",
    "O": "O0", "S": "S5", "Z": "Z2",
}


def _loose_number(n: str) -> str:
    """A pattern matching `n` as OCR may have rendered it."""
    return r"\s?".join(f"[{_OCR_DIGIT.get(ch, ch)}]" for ch in n)


def _loose_letter(t: str) -> str:
    return "".join(f"[{_OCR_LETTER[ch]}]" if ch in _OCR_LETTER else re.escape(ch)
                   for ch in t)


def _verify_patterns(key) -> list:
    """Regexes that would find `key`'s citation in running text."""
    kind = key[0]
    if kind == "wl":
        return [rf"\b{_loose_number(key[1])}{_GAP}WL{_GAP}{_loose_number(key[2])}"]
    if kind == "law":
        code = re.escape(key[2]).replace(r"\.", r"\.\s*")
        return [rf"\b{_loose_number(key[1])}\s+{code}\s*§*\s*{re.escape(key[3])}"]
    if kind == "rule":
        # a rule number means nothing on its own; it has to be cited AS a rule
        num = re.escape(key[1])
        return [rf"(?:\bRules?\b|\bR\.)(?:\s*[A-Za-z]{{1,5}}\.){{0,3}}\s*{num}"]
    if kind == "code":
        code, num, sub = key[1], key[2], key[3]
        if code.isupper() and len(code) <= 5:            # ORS, ORCP, RCW ...
            head = re.escape(code)
        else:                                            # "labcode" -> Lab. Code
            head = r"[\s.,’']*".join(re.escape(c) for c in code)
        num_pat = r"\.?\s*".join(_loose_number(part) for part in num.split("."))
        tail = rf"\s*{_loose_letter(sub)}\b" if sub else ""
        return [rf"\b{head}[\s.,§]*{num_pat}{tail}"]
    if kind == "sess":
        year, ch, sec = key[1], key[2], key[3]
        tail = rf",?\s*(?:§+|sections?)\s*{_loose_number(sec)}\b" if sec else ""
        return [rf"\bOr(?:egon)?\s+Laws\s+{_loose_number(year)},\s*ch(?:apter)?\.?"
                rf"\s+{_loose_number(ch)}{tail}"]
    if kind == "const" and key[1] == "us":
        what, num, sec = key[2], key[3], key[4]
        tail = rf",?\s*(?:§|sect?(?:ion)?\.?)\s*{sec}\b" if sec else ""
        return [rf"\bU\.?S\.?\s+Const\.?,?\s+{what}\.?\s+{num}\b{tail}"]
    if kind == "const":
        art, amended, sec = key[2], key[3], key[4]
        am = r"\s*\(Amended\)" if amended else r"(?!\s*\(Amended\))"
        return [rf"(?:\bOr(?:egon)?\s+Const(?:itution)?,?\s+Art(?:icle)?\.?|\bArticle)"
                rf"\s+{art}{am},?\s*(?:§|sect?(?:ion)?\.?)\s*{sec}\b"]
    if kind == "cite":
        vol, rep, page = key[1], key[2], key[3]
        # the reporter is stored letters-only ("fsupp3d"); allow the
        # punctuation and spacing its printed form carries
        sep = r"[\s.,'’&]*"
        loose = sep.join(re.escape(ch) for ch in rep)
        # the reporter's own closing period sits between it and the page
        # ("98 HARV. L. REV. 1357", "1465 U.N.T.S. 85"), so that gap has to
        # admit punctuation, not only whitespace
        return [rf"(?<![0-9]){_loose_number(vol)}{_GAP}{loose}{sep}{_GAP}"
                rf"{_loose_number(page)}(?![0-9])"]
    return []


def _appears_in(keys, text: str) -> bool:
    """Does any of these citations appear in `text` as text?"""
    for key in keys:
        for pat in _verify_patterns(key):
            try:
                if re.search(pat, text, re.IGNORECASE):
                    return True
            except re.error:                 # a pathological key: do not withdraw
                continue
    return False


# OCR splits numbers in the ROW as readily as in the body: a row printed
# "State v. Brown, 3 10 Or 34 7, 800 P2d 25 9" keys as volume 10, page 34 and
# matches nothing, so the row is reported as never cited when the body cites it
# perfectly well. Rejoining the digits gives a second set of identities to try.
# Confined to the second pass, where the only possible effect is to withdraw a
# finding -- doing it in the matching layer could manufacture a wrong match.
_SPLIT_DIGITS_RE = re.compile(r"(?<=\d) (?=\d)")


def _tolerant_keys(text: str) -> set:
    keys = citation_keys(text)
    rejoined = _SPLIT_DIGITS_RE.sub("", text)
    if rejoined != text:
        keys |= citation_keys(rejoined)
    return keys


def second_pass(res: "ReviewResult", full_text: str, region) -> "ReviewResult":
    """Drop findings the document's own text contradicts.

    A "missing" finding claims the authority is absent from the printed table;
    if its citation is sitting in the table's text, it is not. An "uncited"
    finding claims the brief never cites the row; if the citation is in the
    body, it does. Both are checked against the raw text, not against anything
    the parser produced.
    """
    if not res.has_table or region is None:
        return res
    table_text = full_text[region.start:region.end]
    body_text = full_text[region.body_start:]

    kept_missing = []
    for f in res.missing:
        if _appears_in(_tolerant_keys(f.cite), table_text):
            res.withdrawn += 1
        else:
            kept_missing.append(f)
    res.missing = kept_missing

    kept_uncited = []
    for f in res.uncited:
        if _appears_in(_tolerant_keys(f.cite), body_text):
            res.withdrawn += 1
        else:
            kept_uncited.append(f)
    res.uncited = kept_uncited
    return res


def _page_list(locations) -> str:
    pp = sorted({l.page for l in locations if l.page})
    return ", ".join(str(p) for p in pp)


def _pages_agree(listed: list, found: list, slack: int = 1) -> bool:
    """Is every page we found within `slack` of one the table lists?

    The estimator interpolates, so being one page out is noise rather than a
    finding. A table page with no citation near it IS reported, because that is
    the real defect: a row pointing at a page the authority is not on.
    """
    if not listed or not found:
        return True
    return all(any(abs(f - l) <= slack for l in listed) for f in found)


# --------------------------------------------------------------------------
# the same locating machinery, for the build side
# --------------------------------------------------------------------------
@dataclass
class Entry:
    """One authority that will appear in a built table, and where it came from.

    The point of handing this back is that a built table has to be checked by
    a human before it is filed, and "check it" is not actionable without
    somewhere to look. Each entry carries the passages it was drawn from.
    """
    cite: str
    category: str
    times_cited: int
    locations: list = field(default_factory=list)

    @property
    def first(self):
        return self.locations[0] if self.locations else None


def describe_authorities(full_text: str, authorities: list, region) -> dict:
    """{category: [Entry, ...]} in document order, each entry located.

    Page estimates need anchors, and on the build side the only anchors are
    whatever printed table the document arrived with -- which is about to be
    replaced, but is still readable now. Without one, entries carry a heading
    and a quotation and no page, which is honest: nothing in the document
    asserts a page number yet.
    """
    anchors = []
    if region is not None:
        by_key = {e.key: e for e in parse_printed_entries(full_text, region)
                  if e.key}
        for a in authorities:
            e = by_key.get(citation_key(a.long_cite))
            if e and e.page_numbers:
                body = [s for s, _ in a.occurrences if not region.covers(s)]
                if body:
                    anchors.append((min(body), e.page_numbers[0]))
    pages = PageEstimator(anchors)
    headings = body_headings(full_text, region)

    out: dict = {}
    for a in authorities:
        spans = sorted(s for s in a.occurrences
                       if region is None or not region.covers(s[0]))
        locs = [locate(full_text, s, headings, pages) for s in spans]
        out.setdefault(a.category_label, []).append(Entry(
            cite=a.long_cite, category=a.category_label,
            times_cited=len(spans) or len(a.occurrences), locations=locs))
    for cat in out:
        out[cat].sort(key=lambda e: (e.first.offset if e.first else 0))
    return out
