"""Flatten a .docx into one offset-addressable string, and locate the printed
Table of Authorities inside it.

`extract_runs` walks every paragraph in reading order -- the body (including
paragraphs inside tables and text boxes), then the footnotes part, then the
endnotes part -- and every text run inside each paragraph, INCLUDING runs
nested in hyperlinks, tracked insertions, content controls and smart tags
(python-docx's `Paragraph.runs` only yields direct children, which makes
hyperlinked citations invisible). Paragraphs are joined with a single PARA_SEP.

The returned `full_text` is the EXACT string that must be handed to eyecite:
`full_text[start:end]` for any run_index entry equals that run's text, so
citation spans map straight back onto run elements.

Footnotes/endnotes: python-docx exposes them only as opaque blob parts, so we
parse the XML ourselves, cache the tree on the part, and `commit_parts` must be
called before `doc.save` to write the (possibly marked) tree back.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from typing import NamedTuple

from docx.opc.oxml import serialize_part_xml
from docx.oxml import parse_xml
from docx.oxml.ns import qn

PARA_SEP = "\n"

_W_P = qn("w:p")
_W_R = qn("w:r")
# runs under these ancestors are not visible document text: deleted tracked
# changes, and the legacy fallback half of an mc:AlternateContent (which
# duplicates the mc:Choice content)
_SKIP_ANCESTORS = {
    qn("w:del"),
    "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback",
}
_NOTE_RELTYPES = {
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes":
        "footnotes",
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/endnotes":
        "endnotes",
}
_TREE_ATTR = "_toa_xml_tree"


# --------------------------------------------------------------------------
# run extraction
# --------------------------------------------------------------------------
def _nearest_paragraph(elem):
    parent = elem.getparent()
    while parent is not None and parent.tag != _W_P:
        parent = parent.getparent()
    return parent


def _is_skipped(run) -> bool:
    parent = run.getparent()
    while parent is not None:
        if parent.tag in _SKIP_ANCESTORS:
            return True
        parent = parent.getparent()
    return False


def _paragraph_runs(p):
    """Text runs belonging to paragraph element `p` (not to a paragraph nested
    inside it, e.g. a text box), in document order."""
    return [r for r in p.iter(_W_R)
            if _nearest_paragraph(r) is p and not _is_skipped(r)]


def note_parts(doc):
    """[(kind, part, tree)] for the footnotes / endnotes parts present in
    `doc`. The parsed tree is cached on the part so repeated calls (and
    commit_parts) see the same, possibly mutated, element tree."""
    found = []
    for rel in doc.part.rels.values():
        kind = _NOTE_RELTYPES.get(rel.reltype)
        if kind is None or rel.is_external:
            continue
        part = rel.target_part
        tree = getattr(part, _TREE_ATTR, None)
        if tree is None:
            tree = parse_xml(part.blob)
            setattr(part, _TREE_ATTR, tree)
        found.append((kind, part, tree))
    return found


def commit_parts(doc) -> None:
    """Write any parsed footnotes/endnotes trees back into their parts. Must
    run before doc.save() or marks stamped inside notes are lost."""
    for _kind, part, tree in note_parts(doc):
        part._blob = serialize_part_xml(tree)


def _roots(doc):
    yield "body", doc.element.body
    for kind, _part, tree in note_parts(doc):
        yield kind, tree


def extract_runs(doc):
    """Return (full_text, run_index).

    run_index is a list of dicts in document reading order, one per text run:
        start, end   span of the run's text in full_text
        run          the <w:r> element
        p            the <w:p> element that owns the run
        part         "body" | "footnotes" | "endnotes"
        text         exact run text (w:br -> "\\n", w:tab -> "\\t"); the
                     run-splitter in inject.py must rebuild from THIS
    """
    parts: list[str] = []
    run_index: list[dict] = []
    offset = 0
    first = True
    for part_kind, root in _roots(doc):
        for p in root.iter(_W_P):
            if not first:
                parts.append(PARA_SEP)
                offset += len(PARA_SEP)
            first = False
            for run in _paragraph_runs(p):
                text = run.text
                run_index.append({
                    "start": offset,
                    "end": offset + len(text),
                    "run": run,
                    "p": p,
                    "part": part_kind,
                    "text": text,
                })
                parts.append(text)
                offset += len(text)
    return "".join(parts), run_index


class RunLocator:
    """O(log n) offset -> run_index entry lookup (entries are in ascending,
    non-overlapping offset order)."""

    def __init__(self, run_index):
        self._entries = run_index
        self._starts = [e["start"] for e in run_index]

    def entries_in(self, p):
        """Every run entry belonging to paragraph element `p`, in document
        order -- so a caller can reason about a paragraph's runs by OFFSET
        rather than assuming any one run holds a whole line."""
        return [e for e in self._entries if e["p"] is p]

    def find(self, offset):
        """The entry whose [start, end) contains `offset`, or None. A
        paragraph-separator position belongs to no run and returns None."""
        i = bisect_right(self._starts, offset) - 1
        if i < 0:
            return None
        entry = self._entries[i]
        if entry["start"] <= offset < entry["end"]:
            return entry
        return None


def find_run_at(run_index, offset):
    """Convenience wrapper over RunLocator for one-off lookups."""
    return RunLocator(run_index).find(offset)


def compatibility_mode(doc) -> int:
    """The w:compatSetting compatibilityMode from settings.xml (0 if absent).

    14 = Word 2010 mode -- what python-docx's default template carries.
    15 = Word 2013+ mode -- what every document authored in modern Word carries.

    Used only as a PROXY for "was this authored in Word rather than built by
    python-docx", which decides the TA mark encoding (LEARNINGS L14). It is
    not the cause: forcing the value does not change Word's behaviour.
    """
    settings = doc.settings.element
    for cs in settings.iter(qn("w:compatSetting")):
        if cs.get(qn("w:name")) == "compatibilityMode":
            try:
                return int(cs.get(qn("w:val")) or 0)
            except ValueError:
                return 0
    return 0


# --------------------------------------------------------------------------
# printed-TOA region
# --------------------------------------------------------------------------
class ToaRegion(NamedTuple):
    """Where the printed Table of Authorities sits in full_text.

    start        offset of the "TABLE OF AUTHORITIES" heading text
    end          offset of the heading that ends the printed TOA (the body's
                 first heading, or a TABLE OF CONTENTS that follows the TOA).
                 [start, end) is what gets REPLACED by live TOA fields.
    front_start  start of the front matter to SKIP when marking: the TABLE OF
                 CONTENTS heading when one precedes the TOA, else `start`.
                 A TOC line such as "Defendants are wrong about 8 U.S.C.
                 § 1252(f)" must not earn § 1252 a TA mark on page ii.
    body_start   first body heading after the TOA; marking resumes here.
    """
    start: int
    end: int
    front_start: int
    body_start: int

    @property
    def skip_span(self):
        return (self.front_start, self.body_start)

    def covers(self, offset: int) -> bool:
        """Is `offset` inside the front matter (TOC + printed TOA)? Used both
        to skip marking there and to keep the printed table from being used as
        the source of an authority's long cite. Pass an occurrence's START."""
        return self.front_start <= offset < self.body_start


_TOA_HEADING_RE = re.compile(r"table\s+of\s+authorities\s*:?", re.IGNORECASE)
_TOC_HEADING_RE = re.compile(r"table\s+of\s+contents\s*:?", re.IGNORECASE)
# a heading line that starts the body. Optional "I." / "1." / "A." prefix.
#
# The second group is the appellate front matter that is really BODY: it sits
# between the printed table and the argument, carries page numbers of its own,
# and is where the constitutional provision or question under review is cited.
# Treating it as front matter left kent-sample's "U.S. Const. amend. XIV, § 1"
# unmarked and its category with nothing to table (LEARNINGS L16).
_BODY_HEADING_RE = re.compile(
    r"(?:[IVXLC]+\.|\d+\.|[A-Z]\.)?\s*"
    r"(?:introduction|preliminary\s+statement|statement\s+of\s+the\s+case|"
    r"statement\s+of\s+facts|summary\s+of\s+(?:the\s+)?argument|argument|"
    r"background|statement|"
    r"constitutional\s+(?:and\s+statutory\s+)?provisions?\s+(?:involved|at\s+issue)|"
    r"questions?\s+presented|statement\s+of\s+(?:the\s+)?issues?|"
    r"issues?\s+presented|statement\s+of\s+jurisdiction|jurisdictional\s+statement|"
    r"standard\s+of\s+review)\s*\.?",
    re.IGNORECASE,
)


def _lines(full_text: str):
    """(offset_of_first_nonspace, stripped_text) for every line."""
    pos = 0
    for raw in full_text.split("\n"):
        stripped = raw.strip()
        lead = len(raw) - len(raw.lstrip())
        yield pos + lead, stripped
        pos += len(raw) + 1


def find_toa_region(full_text: str):
    """Locate the printed TOA, or None.

    Headings are matched as WHOLE LINES, so a table-of-contents entry such as
    "TABLE OF AUTHORITIES ..... iii" (dot leaders + page number) is never taken
    for the heading. When several candidate headings precede a valid end
    heading, the LAST one wins -- the real heading sits after any TOC entry.
    """
    headings: list[int] = []
    tocs: list[int] = []
    bodies: list[int] = []
    for off, line in _lines(full_text):
        if not line:
            continue
        if _TOA_HEADING_RE.fullmatch(line):
            headings.append(off)
        elif _TOC_HEADING_RE.fullmatch(line):
            tocs.append(off)
        elif _BODY_HEADING_RE.fullmatch(line):
            bodies.append(off)
    for h in reversed(headings):
        body_after = [b for b in bodies if b > h]
        if not body_after:
            continue
        body_start = body_after[0]
        toc_after = [t for t in tocs if h < t < body_start]
        end = toc_after[0] if toc_after else body_start
        toc_before = [t for t in tocs if t < h]
        front_start = toc_before[-1] if toc_before else h
        return ToaRegion(h, end, front_start, body_start)
    return None
