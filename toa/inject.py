"""Stamp TA marks onto citation occurrences and splice in a TOA field.

Two jobs:
  1. mark_document -- for every authority occurrence OUTSIDE the printed-TOA
     region, split its run around the citation and insert a hidden TA fldSimple
     mark immediately after the citation text (the split runs keep the original
     run's formatting).
  2. replace the printed front-matter Table of Authorities with a live TOA
     field per present category, and set updateFields so Word offers to build.
     The region comes from extract.find_toa_region and is mapped back onto
     block-level paragraphs through run_index, so the text heuristic and the
     paragraph surgery can never disagree. Paragraphs that carry a section
     break are emptied rather than deleted (deleting one would merge the
     front-matter section into the body and break page numbering).
"""

from __future__ import annotations

from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from toa.classify import CATEGORY_NUMBERS, CATEGORY_ORDER
from toa.extract import RunLocator
from toa.fields import (
    append_runs_to_paragraph,
    make_text_run,
    set_update_fields,
    ta_field,
    toa_field_runs,
)

PLACEHOLDER = ">>> click + fn+F9 to build <<<"
FALLBACK_HEADING = "TABLE OF AUTHORITIES"

_W_P = qn("w:p")
_W_TBL = qn("w:tbl")
_W_PPR = qn("w:pPr")
_W_RPR = qn("w:rPr")
_W_SECTPR = qn("w:sectPr")


def _in_region(span, region) -> bool:
    """Is this occurrence inside the front matter (TOC + printed TOA)?"""
    return region is not None and region.covers(span[0])


# --------------------------------------------------------------------------
# TA marks
# --------------------------------------------------------------------------
def _mark_runs(locator, authorities, toa_region, audit, encoding="simple"):
    """Insert TA marks. Returns nothing; mutates the document tree.

    Two passes:
      1. Single-run occurrences (citation wholly inside one run) are grouped per
         run and spliced in one shot -- text[..p1] TA1 text[p1..p2] TA2 ... --
         so multiple citations in one run don't invalidate each other's offsets.
         Every replacement run carries a copy of the original run's rPr.
      2. Cross-run occurrences (span straddles a run boundary, e.g. an italic
         case name in its own run, or a reflow split "785 F. Supp." <newline>
         "3d 672") are handled AFTER the splice loop: no text split, the TA
         mark is inserted after the run holding the citation END (end-of-
         citation placement is correct for page attribution). Orphan guard:
         the splice loop may have detached the target run element, so we
         anchor addnext only on a LIVE element and otherwise append to the
         (always-live) paragraph.
    """
    audit.setdefault("_stamped_categories", set())   # callers may pass a bare dict
    groups: dict = {}
    crossrun: list = []
    for auth in authorities:
        for span in auth.occurrences:
            start, end = span
            if _in_region(span, toa_region):
                audit["skipped_toa"] += 1
                continue
            entry = locator.find(end - 1)
            if entry is not None and start >= entry["start"] and end <= entry["end"]:
                pos = end - entry["start"]
                g = groups.setdefault(id(entry["run"]),
                                      {"entry": entry, "marks": []})
                g["marks"].append((pos, auth))
                audit["marked"] += 1
                audit["_stamped_categories"].add(auth.category_label)
            else:
                crossrun.append((auth, span))

    # --- pass 1: splice single-run groups ---
    for g in groups.values():
        run_elem = g["entry"]["run"]
        text = g["entry"]["text"]  # exact run text as extract_runs recorded it
        rpr = run_elem.find(_W_RPR)
        marks = sorted(g["marks"], key=lambda m: m[0])

        new_elements = []
        cursor = 0
        for pos, auth in marks:
            seg_run = make_text_run(text[cursor:pos], rpr)
            if seg_run is not None:
                new_elements.append(seg_run)
            new_elements.extend(
                ta_field(auth.long_cite, auth.short_cite, auth.category_num,
                         encoding)
            )
            cursor = pos
        tail = make_text_run(text[cursor:], rpr)
        if tail is not None:
            new_elements.append(tail)

        for el in new_elements:
            run_elem.addprevious(el)
        run_elem.getparent().remove(run_elem)

    # --- pass 2: place cross-run marks (after splices settle) ---
    for auth, span in crossrun:
        start, end = span
        entry = locator.find(end - 1) or locator.find(start)
        if entry is None:
            audit["skipped_unmappable"] += 1
            audit["crossrun_examples"].append((auth.long_cite, span))
            continue
        elements = ta_field(auth.long_cite, auth.short_cite, auth.category_num,
                            encoding)
        anchor = entry["run"]
        if anchor.getparent() is not None:
            for el in elements:           # live element: insert right after it
                anchor.addnext(el)
                anchor = el
        else:
            for el in elements:           # detached by splice: use the paragraph
                entry["p"].append(el)
        audit["marked_crossrun"] += 1
        audit["_stamped_categories"].add(auth.category_label)


# --------------------------------------------------------------------------
# printed-TOA replacement
# --------------------------------------------------------------------------
def _body_child_containing(body, elem):
    """The direct child of <w:body> that contains `elem` (or is it), or None
    when `elem` lives in another part (footnotes) or outside the body."""
    node = elem
    while node is not None and node.getparent() is not body:
        node = node.getparent()
    return node


def _clear_paragraph_keep_props(p):
    """Drop a paragraph's content but keep its <w:pPr> (which carries the
    section break we must preserve)."""
    for child in list(p):
        if child.tag != _W_PPR:
            p.remove(child)


def _is_blank_paragraph(el) -> bool:
    """A paragraph with no text, no field, and no section break -- spacing."""
    if el.tag != _W_P:
        return False
    ppr = el.find(_W_PPR)
    if ppr is not None and ppr.find(_W_SECTPR) is not None:
        return False
    if el.find(".//" + qn("w:instrText")) is not None or el.find(".//" + qn("w:fldSimple")) is not None:
        return False
    return not "".join(t.text or "" for t in el.iter(qn("w:t"))).strip()


def _delete_between(body, first, last, audit):
    """Remove the block-level children strictly between `first` and `last`
    (paragraphs and tables), emptying instead of removing any paragraph that
    carries a section break -- EXCEPT the blank paragraphs that lead and
    trail the printed table, which are the author's spacing between the
    heading and the table and between the table and the body, and are kept
    (L20). Returns the element the live fields should be inserted after: the
    last leading blank, or `first` when there is none.
    """
    children = list(body)
    i, j = children.index(first), children.index(last)
    inner = children[i + 1:j]
    lead = 0
    while lead < len(inner) and _is_blank_paragraph(inner[lead]):
        lead += 1
    trail = 0
    while trail < len(inner) - lead and _is_blank_paragraph(inner[-1 - trail]):
        trail += 1
    audit["toa_spacing_kept"] = (lead, trail)
    for el in inner[lead:len(inner) - trail]:
        if el.tag == _W_P:
            ppr = el.find(_W_PPR)
            if ppr is not None and ppr.find(_W_SECTPR) is not None:
                _clear_paragraph_keep_props(el)
                audit["toa_section_breaks_kept"] += 1
                continue
            body.remove(el)
            audit["toa_deleted_blocks"] += 1
        elif el.tag == _W_TBL:
            body.remove(el)
            audit["toa_deleted_blocks"] += 1
    return inner[lead - 1] if lead else first


_W_R = qn("w:r")
_W_FLDCHAR = qn("w:fldChar")
_W_INSTRTEXT = qn("w:instrText")
_W_FLDSIMPLE = qn("w:fldSimple")


def strip_existing_ta_marks(doc) -> int:
    """Remove TA marks the document already carries, in both encodings.

    A brief that has been hand-marked with Word's Mark Citation (Alt+Shift+I)
    arrives full of complex-field TA marks. Marking it again stacks ours on top
    and Word tables every authority twice (L9). Stripping first makes the
    result correct.

    Must run BEFORE extract_runs -- it removes elements, which moves every
    offset the run_index is built from.

    Runs are walked in DOCUMENT ORDER across each root, not per parent: a
    field's begin and end runs routinely sit under different parents (a mark
    placed on a hyperlinked cite has its begin outside the w:hyperlink and its
    end inside, or a multi-paragraph TOC spans dozens). The first version
    walked per parent and could only miss such fields, never damage them, but
    it left the depth counter negative for the rest of that parent and skipped
    any TA field that followed. Only TA fields go; TOC, PAGEREF, HYPERLINK and
    the rest are left alone, and nesting is tracked so a PAGEREF inside a TOC
    is not mistaken for the end of the enclosing field.
    """
    removed = 0
    for _kind, root in _iter_roots(doc):
        stack: list[tuple[list, list]] = []      # one (runs, instr) frame per open field
        for r in list(root.iter(_W_R)):
            fld = r.find(_W_FLDCHAR)
            kind = fld.get(qn("w:fldCharType")) if fld is not None else None
            if kind == "begin":
                stack.append(([], []))
            if stack:
                runs, instr = stack[-1]
                runs.append(r)
                it = r.find(_W_INSTRTEXT)
                if it is not None and it.text:
                    instr.append(it.text)
            if kind == "end" and stack:
                runs, instr = stack.pop()
                if stack:                          # closed a nested field: fold it
                    outer_runs, outer_instr = stack[-1]  # into the enclosing one
                    outer_runs.extend(x for x in runs if x not in outer_runs)
                    outer_instr.extend(instr)
                elif " TA " in "".join(instr):
                    for el in runs:
                        parent = el.getparent()
                        if parent is not None:
                            parent.remove(el)
                    removed += 1
        for fs in list(root.iter(_W_FLDSIMPLE)):
            if " TA " in (fs.get(qn("w:instr")) or ""):
                fs.getparent().remove(fs)
                removed += 1
    return removed


def _iter_roots(doc):
    """body + the footnotes/endnotes trees, like extract._roots."""
    from toa.extract import note_parts
    yield "body", doc.element.body
    for kind, _part, tree in note_parts(doc):
        yield kind, tree


# the run children that contribute text, in python-docx's own CT_R.text terms
_RUN_TEXT_TAGS = ("w:br", "w:cr", "w:noBreakHyphen", "w:ptab", "w:t", "w:tab")


def _truncate_run_text(run, keep: int) -> None:
    """Keep the first `keep` characters of `run`'s text, drop the rest.

    Lengths are measured with str(child), the same mapping python-docx's
    CT_R.text uses (and therefore the same one extract.py indexed offsets
    against), so the cut lands exactly where the caller means it to. A w:br or
    w:tab cannot be half-kept, so it is dropped whole.
    """
    seen = 0
    for child in run.xpath(" | ".join(_RUN_TEXT_TAGS)):
        s = str(child)
        if seen >= keep:
            run.remove(child)
        elif seen + len(s) > keep:
            if child.tag == qn("w:t"):
                child.text = s[:keep - seen]
            else:
                run.remove(child)
        seen += len(s)


def _trim_heading_paragraph(p, toa_region, audit, locator, full_text) -> None:
    """Drop printed-TOA content that shares the heading's paragraph.

    _delete_between works at block level, so it cannot reach text sitting in
    the SAME paragraph as the "TABLE OF AUTHORITIES" heading -- and a heading
    followed by a line break rather than a paragraph break is common in
    pdftotext-rebuilt input. Left alone, the printed table's first category
    label survives and Word's own `\\h` heading lands under it, so the built
    table shows "Cases" twice.

    The cut is made by OFFSET: everything in the paragraph past the end of the
    heading LINE goes, everything up to it stays, whatever run it sits in. The
    first version cut by run position -- keep the run holding the heading's
    start, strip every later run -- which assumed a heading is one run. Word
    splits headings into several ("TABLE OF " + "AUTHORITIES") at spelling and
    formatting boundaries, so on the M-J-M-A- Word brief the heading shipped as
    "TABLE OF" through three Word-verified runs (L19). A run carrying a
    commentReference or bookmark keeps that anchor even when its text goes.
    """
    nl = full_text.find("\n", toa_region.start)
    line_end = len(full_text) if nl < 0 else nl
    trimmed = False
    for e in locator.entries_in(p):
        if e["end"] <= line_end:
            continue                                 # heading text: keep whole
        keep = max(0, line_end - e["start"])
        run = e["run"]
        _truncate_run_text(run, keep)
        if keep == 0 and not [c for c in run if c.tag != _W_RPR]:
            p.remove(run)
        trimmed = True
    if trimmed:
        audit["toa_heading_trimmed"] = True


def _insert_toa_fields(after_elem, authorities, audit) -> None:
    """One TOA-field paragraph per category that actually received a mark, in
    canonical order, inserted immediately after `after_elem`.

    A category whose authorities exist but whose every occurrence was skipped
    (all inside the front matter, or a sidecar cite never located in the body)
    gets NO field: Word would render it as a heading over "No table of
    authorities entries found", which is the one thing a filed brief must not
    contain. Those categories are reported in audit["empty_categories"].
    """
    with_authorities = [c for c in CATEGORY_ORDER
                        if any(a.category_label == c for a in authorities)]
    stamped = audit.get("_stamped_categories")
    present = ([c for c in with_authorities if c in stamped]
               if stamped is not None else with_authorities)
    audit["empty_categories"] = [c for c in with_authorities if c not in present]
    anchor = after_elem
    for label in present:
        new_p = OxmlElement("w:p")
        # the paragraph Word's own Insert Table of Authorities uses for the
        # field: the built-in "toa heading" style, so the category line above
        # each table sits where the author's would (L20). A document without
        # the style falls back to Normal harmlessly.
        ppr = OxmlElement("w:pPr")
        ps = OxmlElement("w:pStyle")
        ps.set(qn("w:val"), "TOAHeading")
        ppr.append(ps)
        new_p.append(ppr)
        anchor.addnext(new_p)
        append_runs_to_paragraph(
            _ParaShim(new_p),
            toa_field_runs(category=CATEGORY_NUMBERS[label],
                           placeholder=PLACEHOLDER),
        )
        anchor = new_p
    audit["toa_categories"] = present


def _replace_printed_toa(doc, authorities, locator, toa_region, audit,
                         full_text=None):
    body = doc.element.body
    if toa_region is None:
        # No printed TOA found. Don't fail silently: put a heading + the live
        # fields at the very start of the body so the deliverable still builds,
        # and flag it loudly for the operator to move.
        heading_p = OxmlElement("w:p")
        heading_p.append(make_text_run(FALLBACK_HEADING))
        body.insert(0, heading_p)
        _insert_toa_fields(heading_p, authorities, audit)
        audit["toa_heading_found"] = False
        return

    head_entry = locator.find(toa_region.start)
    end_entry = locator.find(toa_region.end)
    head_block = _body_child_containing(body, head_entry["p"]) if head_entry else None
    end_block = _body_child_containing(body, end_entry["p"]) if end_entry else None
    if head_block is None:
        # heading text lives outside the body (a footnote?) -- treat as absent
        return _replace_printed_toa(doc, authorities, locator, None, audit)

    insert_after = head_entry["p"]
    if end_block is not None and end_block is not head_block:
        insert_after = _delete_between(body, head_block, end_block, audit)
        # only safe once the body is known to start in a LATER block -- when
        # the heading and the body's first heading share a paragraph, the tail
        # of that paragraph is body text, not printed table
        if full_text is not None:
            _trim_heading_paragraph(head_entry["p"], toa_region, audit,
                                    locator, full_text)
    _insert_toa_fields(insert_after, authorities, audit)
    audit["toa_heading_found"] = True


class _ParaShim:
    """Minimal shim so append_runs_to_paragraph (which wants para._p) works on a
    bare <w:p> element."""

    def __init__(self, p_elem):
        self._p = p_elem


def mark_document(doc, authorities, run_index, toa_region, full_text=None,
                  encoding="simple"):
    """Mark every out-of-region occurrence and swap in the live TOA field.

    Returns an audit dict with counts (marked, marked_crossrun, skipped_toa,
    skipped_unmappable, crossrun_examples, toa_heading_found, toa_categories,
    toa_deleted_blocks, toa_section_breaks_kept).
    """
    audit = {
        "marked": 0,               # single-run marks
        "marked_crossrun": 0,      # cross-run spans marked at the end run
        "skipped_toa": 0,
        "skipped_unmappable": 0,   # both start AND end runs unmappable
        "crossrun_examples": [],   # truly-unmappable spans only
        "toa_heading_found": None,
        "toa_categories": [],
        "toa_deleted_blocks": 0,
        "toa_section_breaks_kept": 0,
        "toa_spacing_kept": (0, 0),    # blank paragraphs kept before / after the table
        "toa_heading_trimmed": False,  # printed-table text shared the heading's
                                       # paragraph and was cut off it
        "_stamped_categories": set(),  # categories that received >= 1 mark
        "empty_categories": [],        # had authorities, got no mark, no field
    }
    locator = RunLocator(run_index)
    audit["ta_encoding"] = encoding
    _mark_runs(locator, authorities, toa_region, audit, encoding)
    _replace_printed_toa(doc, authorities, locator, toa_region, audit,
                         full_text)
    audit["_stamped_categories"] = sorted(audit["_stamped_categories"])
    set_update_fields(doc)
    return audit
