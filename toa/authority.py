"""The Authority row model shared by eyecite extraction and every detector.

Lives in its own module so the detectors (docket, statute, constitution,
rules, additional) and the eyecite pipeline (model) can all import it without
a cycle.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from toa.classify import CATEGORY_NUMBERS


@dataclass
class Authority:
    """One row of the Table of Authorities.

    long_cite   the exact string Word groups TOA rows by (the TA \\l value) --
                MUST be byte-identical across every occurrence
    short_cite  the TA \\s value
    category_label  a key of classify.CATEGORY_NUMBERS
    occurrences each occurrence is a (start, end) span into full_text; a TA
                mark is stamped immediately after `end`
    truncated   set when the party name was likely truncated by eyecite / the
                capture regex -- surfaced in the audit, not auto-fixed
    sources     the eyecite citation objects that produced the occurrences (in
                the same order), so the audit can name the stamped parent of
                every short form; empty for regex detectors
    """

    long_cite: str
    short_cite: str
    category_label: str
    occurrences: list = field(default_factory=list)
    truncated: bool = False
    sources: list = field(default_factory=list, repr=False, compare=False)

    @property
    def category_num(self) -> int:
        """Word's TOA category number (the TA/TOA \\c value), derived from the
        label so the two can never disagree."""
        return CATEGORY_NUMBERS[self.category_label]

    def absorb(self, other: "Authority") -> None:
        """Fold `other`'s occurrences and sources into this row (dedup exact
        spans), used by the merge passes."""
        seen = set(self.occurrences)
        for span, src in _zip_sources(other):
            if span in seen:
                continue
            seen.add(span)
            self.occurrences.append(span)
            if src is not None:
                self.sources.append(src)
        self.truncated = self.truncated or other.truncated


def _zip_sources(auth: Authority):
    """Pair each occurrence with its source citation (None when the row came
    from a regex detector and has no sources)."""
    if len(auth.sources) == len(auth.occurrences):
        return zip(auth.occurrences, auth.sources)
    return ((span, None) for span in auth.occurrences)


_TRUNCATED_PREFIXES = ("the ", "for ", "del ", "rel. ", "declaration ",
                       "see ", "e.g.")


def prefix_looks_truncated(long_cite: str) -> bool:
    """Heuristic: does a case long_cite look like it starts mid-name or with a
    lead-in phrase? Flags cites that start with a lowercase word, a connector
    that implies a missing prefix ("the " <- "Alliance for the", "for " <-
    "Ctr. for", "del " <- "Valle del", "rel. " <- "United States ex rel."),
    or a lead-in noun a body-fallback capture can pick up ("Declaration of
    Emily Ryo, Clear Clinic ..."). Surfaced for manual review, not auto-fixed.
    """
    tokens = long_cite.split()
    if not tokens:
        return False
    if tokens[0][:1].islower():
        return True
    return long_cite.lower().startswith(_TRUNCATED_PREFIXES)


# What a complete case name contains somewhere before the reporter cite:
# "A v. B" (or Oregon-style "A v B"), or one of the single-party forms.
_PARTY_PATTERN_RE = re.compile(
    r"\bv\.?\s|\bin\s+re\b|\bex\s+parte\b|\bmatter\s+of\b|\bestate\s+of\b|"
    r"\bex\s+rel\.?|\bapplication\s+of\b|\bpetition\s+of\b",
    re.IGNORECASE)


def name_looks_suspicious(long_cite: str) -> bool:
    """Should a case long_cite be surfaced for manual review?

    True when the prefix looks truncated (prefix_looks_truncated), when the
    cite does not START with a letter (a bled-in date or page reference: "(D.D.C.
    Dec. 2, 2025) 5, 9, 32, 36 Exodus Refugee ..."; a bare reporter cite "310
    F. Supp. 3d 1150"), or when nothing that looks like a party pattern ("v.",
    "In re", "Ex parte", "Matter of", ...) appears at all ("Aleman Gonzalez,
    596 U.S. 543" -- a name-only short form eyecite anchored a cluster on).
    """
    stripped = long_cite.strip()
    if not stripped:
        return False
    if prefix_looks_truncated(stripped):
        return True
    if not stripped[0].isalpha():
        return True
    return _PARTY_PATTERN_RE.search(stripped) is None
