"""Word field builders.

Originally copied verbatim from spikes/minimal_field.py, whose conclusion --
"TA marks index ONLY as w:fldSimple" -- turned out to be wrong and has been
reversed (LEARNINGS L14, L15). What is verified now, on Word for Mac 16.112,
by F9 on the M-J-M-A- Word brief and on the demo rebuilds:

  TA marks   complex fields (begin / instrText / end) as BARE runs -- exactly
             what Word writes for Mark Citation. No rPr on the code runs: a
             <w:vanish/> there makes Word skip the mark silently (L15). The
             w:fldSimple form hangs Word on any document authored in Word
             (L14) and is kept only as an explicit experiment override.
  TOA field  a complex field (begin / instrText / separate / cached / end);
             its runs may stay hidden, it builds regardless.

Also here: `make_text_run` (the run-splitting helper used by inject.py) and
field-code escaping of backslashes and quotes.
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
    """A TA mark as a SINGLE w:fldSimple element. NOT the default any more.

    History: L1 (2026-07) concluded Word for Mac indexes only this form. That
    was wrong -- the complex form in that spike carried <w:vanish/> on its
    field-code runs, which is what Word refuses to index (L15). Worse, this
    form HANGS Word when opening a document authored in Word (L14). Kept for
    experiments via --ta-encoding simple; ta_field_complex is the encoding.
    """
    ell = _escape_field_arg(long_cite)
    ess = _escape_field_arg(short_cite)
    instr = f' TA \\l "{ell}" \\s "{ess}" \\c {category} '
    fs = OxmlElement("w:fldSimple")
    fs.set(qn("w:instr"), instr)
    # a hidden empty run so the field has content (TA has no visible result)
    fs.append(_run(lambda: _text("")))
    return fs


def _case_name_len(long_cite: str) -> int:
    """Length of the case-name prefix of a Cases long cite, or 0.

    The name runs up to the comma before the volume ("Arce v. United States"
    in "Arce v. United States, 899 F.3d 796 (9th Cir. 2018)"), and only counts
    when it looks like a case name -- "X v. Y", "In re X", "Ex parte X",
    "Matter of X" -- so a statute or rule never gets italics."""
    m = re.search(r",\s+\d+\s+[A-Z]", long_cite)
    if not m:
        return 0
    name = long_cite[:m.start()]
    if " v. " in name or name.startswith(("In re ", "Ex parte ", "Matter of ")):
        return m.start()
    return 0


def _instr_run(text: str, italic: bool = False):
    r = OxmlElement("w:r")
    if italic:
        rpr = OxmlElement("w:rPr")
        rpr.append(OxmlElement("w:i"))
        rpr.append(OxmlElement("w:iCs"))
        r.append(rpr)
    r.append(_instr(text))
    return r


def ta_field_complex(long_cite: str, short_cite: str, category: int = 1):
    """A TA mark as a COMPLEX field, shaped exactly like Word's own Mark
    Citation output: bare begin/end runs, and the field code split so the case
    name sits in its own ITALIC run.

    Word carries formatting from the TA code into the built entry (no `\\f`
    switch), which is how a hand-built table shows "A. A. R. P. v. Trump" in
    italics; our earlier one-run code produced roman names (L20). The runs
    still carry no <w:vanish/>: Word does not index a hidden TA code (L15).

    Because the code is split across runs, anything that reads a TA code must
    reassemble instrText from begin to end -- as strip_existing_ta_marks,
    verify_marked and the test helper do, and as Word's own marks already
    required.
    """
    n = _case_name_len(long_cite) if category == 1 else 0
    ess = _escape_field_arg(short_cite)
    tail = f'" \\s "{ess}" \\c {category} '
    runs = [OxmlElement("w:r")]
    runs[0].append(_fldchar("begin"))
    if n:
        runs.append(_instr_run(" TA \\l \""))
        runs.append(_instr_run(_escape_field_arg(long_cite[:n]), italic=True))
        runs.append(_instr_run(_escape_field_arg(long_cite[n:]) + tail))
    else:
        runs.append(_instr_run(f' TA \\l "{_escape_field_arg(long_cite)}' + tail))
    end = OxmlElement("w:r")
    end.append(_fldchar("end"))
    runs.append(end)
    return runs


def field_code(runs) -> str:
    """The full field code of a complex field given its runs (instrText
    joined in order) -- the inverse of the split above."""
    return "".join((r.find(qn("w:instrText")).text or "")
                   for r in runs if r.find(qn("w:instrText")) is not None)


TA_ENCODINGS = ("simple", "complex")


def ta_field(long_cite: str, short_cite: str, category: int = 1,
             encoding: str = "simple"):
    """The elements for one TA mark, as a list, in the requested encoding.
    Callers insert every element in order; "simple" is a one-element list."""
    if encoding == "complex":
        return ta_field_complex(long_cite, short_cite, category)
    if encoding == "simple":
        return [ta_field_simple(long_cite, short_cite, category)]
    raise ValueError(f"unknown TA encoding {encoding!r}; use one of {TA_ENCODINGS}")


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
