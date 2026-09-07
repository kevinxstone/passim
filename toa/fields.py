"""Word field builders -- copied VERBATIM from spikes/minimal_field.py.

These are VERIFIED against Word for Mac (2026-07): TA marks are indexed by the
TOA field ONLY in the w:fldSimple form; the complex-field form is ignored. The
TOA field itself is a complex field (begin/instrText/separate/end). Do not
change the encoding -- see spikes/README.md and spikes/diagnostic.py.

Only additions vs the spike: `make_text_run` (a run-splitting helper used by
inject.py), field-code escaping of backslashes, and the module docstring. The
field encoding itself is untouched.
"""

from __future__ import annotations

import re
from copy import deepcopy

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn


# --------------------------------------------------------------------------
# Field-run builders (verbatim from spikes/minimal_field.py)
# --------------------------------------------------------------------------
def _vanish_rpr():
    """rPr with <w:vanish/> so the TA mark is hidden text."""
    rpr = OxmlElement("w:rPr")
    rpr.append(OxmlElement("w:vanish"))
    return rpr


def _run(child_maker):
    r = OxmlElement("w:r")
    r.append(_vanish_rpr())
    r.append(child_maker())
    return r


def _fldchar(kind: str):
    fc = OxmlElement("w:fldChar")
    fc.set(qn("w:fldCharType"), kind)
    return fc


def _instr(text: str):
    t = OxmlElement("w:instrText")
    t.set(qn("xml:space"), "preserve")
    t.text = text
    return t


def _text(value: str):
    t = OxmlElement("w:t")
    t.set(qn("xml:space"), "preserve")
    t.text = value
    return t


def _escape_field_arg(value: str) -> str:
    """Escape a quoted field-code argument: backslash first (it is the field
    escape character), then the embedded double quotes."""
    return value.replace("\\", "\\\\").replace('"', '\\"')


def ta_field_simple(long_cite: str, short_cite: str, category: int = 1):
    """A TA mark as a SINGLE w:fldSimple element (hidden).

    IMPORTANT (verified in Word for Mac, 2026-07): Word indexes TA marks ONLY
    in the w:fldSimple form. The complex-field form (w:fldChar begin/instrText/
    end) is NOT picked up by the TOA field -- it produces "No table of
    authorities entries found". The TOA field itself still works as a complex
    field; only the TA marks must be fldSimple. See spikes/diagnostic.py.
    """
    ell = _escape_field_arg(long_cite)
    ess = _escape_field_arg(short_cite)
    instr = f' TA \\l "{ell}" \\s "{ess}" \\c {category} '
    fs = OxmlElement("w:fldSimple")
    fs.set(qn("w:instr"), instr)
    # a hidden empty run so the field has content (TA has no visible result)
    fs.append(_run(lambda: _text("")))
    return fs


def toa_field_runs(category: int = 1, passim: bool = True, heading: bool = True,
                   placeholder: str | None = None):
    """Runs for a TOA field (begin / instrText / separate / [cached] / end).
    The TOA HAS a result, so it needs the 'separate' node (unlike TA).

    If `placeholder` is given, a VISIBLE cached-result run is added between
    'separate' and 'end' so the field can be clicked and updated in Word for
    Mac (whose on-open field update skips TOA fields -- see LEARNINGS L3)."""
    switches = " TOA "
    if heading:
        switches += "\\h "
    switches += f'\\c "{category}" '
    if passim:
        switches += "\\p "
    runs = []
    # begin
    r = OxmlElement("w:r"); r.append(_fldchar("begin")); runs.append(r)
    # instr
    r = OxmlElement("w:r"); r.append(_instr(switches)); runs.append(r)
    # separate
    r = OxmlElement("w:r"); r.append(_fldchar("separate")); runs.append(r)
    # optional visible cached result
    if placeholder is not None:
        r = OxmlElement("w:r"); r.append(_text(placeholder)); runs.append(r)
    # end
    r = OxmlElement("w:r"); r.append(_fldchar("end")); runs.append(r)
    return runs


def append_runs_to_paragraph(paragraph, runs):
    for r in runs:
        paragraph._p.append(r)


# --------------------------------------------------------------------------
# updateFields flag (verbatim from spikes/minimal_field.py)
# --------------------------------------------------------------------------
# CT_Settings child elements that must appear AFTER <w:updateFields> in the
# OOXML schema sequence. Inserting updateFields at the wrong position causes
# Word to show a "repaired unreadable content" prompt, so we splice it in
# immediately before the first of these that exists.
_AFTER_UPDATE_FIELDS = {
    "hdrShapeDefaults", "footnotePr", "endnotePr", "compat", "docVars",
    "rsids", "mathPr", "attachedSchema", "themeFontLang", "clrSchemeMapping",
    "doNotIncludeSubdocsInStats", "doNotAutoCompressPictures", "forceUpgrade",
    "captions", "readModeInkLockDown", "smartTagType", "schemaLibrary",
    "shapeDefaults", "doNotEmbedSmartTags", "decimalSymbol", "listSeparator",
}


def set_update_fields(doc: Document):
    settings = doc.settings.element
    existing = settings.find(qn("w:updateFields"))
    if existing is not None:
        settings.remove(existing)
    uf = OxmlElement("w:updateFields")
    uf.set(qn("w:val"), "true")

    insert_before = None
    for child in settings:
        local = child.tag.split("}")[-1]
        if local in _AFTER_UPDATE_FIELDS:
            insert_before = child
            break
    if insert_before is not None:
        insert_before.addprevious(uf)
    else:
        settings.append(uf)


# --------------------------------------------------------------------------
# Run-splitting helper (NEW -- used by inject.py to split a run around a
# citation and re-emit the text on either side)
# --------------------------------------------------------------------------
def make_text_run(text: str, rpr=None):
    """Build a <w:r> element carrying `text`, mirroring python-docx's own
    Run.text setter: literal "\\n" -> <w:br/>, "\\t" -> <w:tab/>, everything
    else into an xml:space="preserve" <w:t>. `rpr` (the original run's
    <w:rPr>) is deep-copied in first so italics / fonts / sizes survive the
    split. Returns None for empty text so callers can skip inserting an empty
    run."""
    if text == "":
        return None
    r = OxmlElement("w:r")
    if rpr is not None:
        r.append(deepcopy(rpr))
    for part in re.split(r"([\n\t])", text):
        if part == "\n":
            r.append(OxmlElement("w:br"))
        elif part == "\t":
            r.append(OxmlElement("w:tab"))
        elif part != "":
            r.append(_text(part))
    return r
