"""Stamp TA marks onto citation occurrences and splice in a TOA field.

Two jobs:
  1. mark_document -- for every authority occurrence OUTSIDE the printed-TOA
     region, split its run around the citation and insert a hidden TA fldSimple
     mark immediately after the citation text.
  2. replace the printed front-matter Table of Authorities with a live TOA
     field per present category, and set updateFields so Word offers to build.
"""

from __future__ import annotations

from toa.fields import (
    append_runs_to_paragraph,
    make_text_run,
    set_update_fields,
    ta_field_simple,
    toa_field_runs,
)
from toa.classify import CATEGORY_ORDER
from toa.extract import find_run_at

TOA_HEADING = "table of authorities"
BODY_ANCHOR = "introduction"
PLACEHOLDER = ">>> click + fn+F9 to build <<<"


def find_toa_region(full_text: str):
    """Return (start, end) char span of the printed TOA region, or None.

    start = offset of the "TABLE OF AUTHORITIES" heading.
    end   = offset of the body "INTRODUCTION" heading (the first "introduction"
            AFTER the TOA heading; the earlier one is the TOC line, which sits
            before the TOA heading in this brief).
    """
    low = full_text.lower()
    toa_idx = low.find(TOA_HEADING)
    if toa_idx == -1:
        return None
    intro_idx = low.find(BODY_ANCHOR, toa_idx + len(TOA_HEADING))
    if intro_idx == -1:
        return None
    return (toa_idx, intro_idx)


def _in_region(span, region) -> bool:
    if region is None:
        return False
    start, end = span
    r_start, r_end = region
    return start >= r_start and start < r_end


def _mark_runs(run_index, authorities, toa_region, audit):
    """Insert TA marks. Returns nothing; mutates the document tree.

    Two passes:
      1. Single-run occurrences (citation wholly inside one run) are grouped per
         run and spliced in one shot -- text[..p1] TA1 text[p1..p2] TA2 ... --
         so multiple citations in one run don't invalidate each other's offsets.
      2. Cross-run occurrences (span straddles a reflow blank-line split, e.g.
         "785 F. Supp." <newline> "3d 672") are handled AFTER the splice loop as
         a distinct pass: no text split, the TA mark is inserted after the run
         holding the citation END (a position marker; end-of-citation placement
         is correct for page attribution). Orphan guard: the splice loop may have
         detached the target run element, so we anchor addnext only on a LIVE
         element and otherwise append to the (always-live) paragraph.
    """
    # group single-run marks per run element; defer cross-run occurrences
    groups: dict = {}
    crossrun: list = []
    for auth in authorities:
        for span in auth.occurrences:
            start, end = span
            if _in_region(span, toa_region):
                audit["skipped_toa"] += 1
                continue
            entry = find_run_at(run_index, end - 1)
            if entry is not None and start >= entry["start"] and end <= entry["end"]:
                pos = end - entry["start"]
                g = groups.setdefault(id(entry["run"]),
                                      {"entry": entry, "marks": []})
                g["marks"].append((pos, auth))
                audit["marked"] += 1
            else:
                crossrun.append((auth, span))

    # --- pass 1: splice single-run groups ---
    for g in groups.values():
        run_elem = g["entry"]["run"]
        text = g["entry"]["text"]  # exact run text as extract_runs recorded it
        marks = sorted(g["marks"], key=lambda m: m[0])

        # rebuild the run's neighborhood: text[..p1] TA1 text[p1..p2] TA2 ...
        new_elements = []
        cursor = 0
        for pos, auth in marks:
            seg = text[cursor:pos]
            seg_run = make_text_run(seg)
            if seg_run is not None:
                new_elements.append(seg_run)
            new_elements.append(
                ta_field_simple(auth.long_cite, auth.short_cite, auth.category_num)
            )
            cursor = pos
        tail = make_text_run(text[cursor:])
        if tail is not None:
            new_elements.append(tail)

        # splice the new elements in where the original run was, then drop it
        for el in new_elements:
            run_elem.addprevious(el)
        run_elem.getparent().remove(run_elem)

    # --- pass 2: place cross-run marks (distinct pass, after splices settle) ---
    for auth, span in crossrun:
        start, end = span
        entry = find_run_at(run_index, end - 1)  # prefer the END run
        if entry is None:
            entry = find_run_at(run_index, start)  # fall back to the START run
        if entry is None:
            audit["skipped_unmappable"] += 1
            audit["crossrun_examples"].append((auth.long_cite, span))
            continue
        ta = ta_field_simple(auth.long_cite, auth.short_cite, auth.category_num)
        run_elem = entry["run"]
        if run_elem.getparent() is not None:
            run_elem.addnext(ta)              # live element: insert right after it
        else:
            entry["para"]._p.append(ta)       # detached by splice: use the paragraph
        audit["marked_crossrun"] += 1


def _replace_printed_toa(doc, authorities, audit):
    """Delete the printed TOA body paragraphs (keeping the heading) and insert a
    live TOA field paragraph per present category, in canonical order."""
    paragraphs = doc.paragraphs

    heading_i = None
    for i, para in enumerate(paragraphs):
        if TOA_HEADING in para.text.lower():
            heading_i = i
            break
    if heading_i is None:
        audit["toa_heading_found"] = False
        return

    # first paragraph after the heading whose text carries the body anchor
    intro_i = None
    for i in range(heading_i + 1, len(paragraphs)):
        if BODY_ANCHOR in paragraphs[i].text.lower():
            intro_i = i
            break
    if intro_i is None:
        intro_i = len(paragraphs)

    heading_p = paragraphs[heading_i]._p

    # delete the printed-TOA body paragraphs (heading..intro exclusive)
    for i in range(heading_i + 1, intro_i):
        el = paragraphs[i]._p
        el.getparent().remove(el)

    # which categories are actually present, in canonical order
    present = [c for c in CATEGORY_ORDER
               if any(a.category_label == c for a in authorities)]
    from toa.classify import CATEGORY_NUMBERS

    anchor = heading_p
    for label in present:
        num = CATEGORY_NUMBERS[label]
        new_p = _new_paragraph()
        anchor.addnext(new_p)
        append_runs_to_paragraph(
            _ParaShim(new_p),
            toa_field_runs(category=num, placeholder=PLACEHOLDER),
        )
        anchor = new_p

    audit["toa_heading_found"] = True
    audit["toa_categories"] = present


class _ParaShim:
    """Minimal shim so append_runs_to_paragraph (which wants para._p) works on a
    bare <w:p> element."""

    def __init__(self, p_elem):
        self._p = p_elem


def _new_paragraph():
    from docx.oxml import OxmlElement
    return OxmlElement("w:p")


def mark_document(doc, authorities, run_index, toa_region, full_text):
    """Mark every out-of-region occurrence and swap in the live TOA field.

    Returns an audit dict with counts (marked, marked_crossrun, skipped_toa,
    skipped_unmappable, crossrun_examples, toa_categories).
    """
    audit = {
        "marked": 0,             # single-run marks
        "marked_crossrun": 0,    # cross-run spans now marked at the end run
        "skipped_toa": 0,
        "skipped_unmappable": 0,  # both start AND end runs unmappable
        "crossrun_examples": [],  # truly-unmappable spans only
        "toa_categories": [],
    }
    _mark_runs(run_index, authorities, toa_region, audit)
    _replace_printed_toa(doc, authorities, audit)
    set_update_fields(doc)
    return audit
