"""B1 spike: smallest valid docx with Word TA + TOA fields.

Produces two files so Word failures can be localized:
  - minimal_body.docx : one body TA field + one TOA field
  - minimal.docx      : body TA + a TA field INSIDE a footnote + TOA field

python-docx has no field API and no footnote API, so both are built at the
oxml/lxml layer. A blank document also has no footnotes part, so we create
word/footnotes.xml, its content-type override, and its relationship by hand.

Validation here is limited (well-formed XML + reopen through python-docx).
The real gate is MANUAL: open each file in real MS Word and confirm
(a) no "Word repaired unreadable content" prompt and (b) the TOA populates
after Ctrl+A / F9. See spikes/README.md.

Usage: python spikes/minimal_field.py
"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

OUT = Path(__file__).parent


# --------------------------------------------------------------------------
# Field-run builders (reused later by the real pipeline, Task B4)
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


def ta_field_simple(long_cite: str, short_cite: str, category: int = 1):
    """A TA mark as a SINGLE w:fldSimple element (hidden).

    IMPORTANT (verified in Word for Mac, 2026-07): Word indexes TA marks ONLY
    in the w:fldSimple form. The complex-field form (w:fldChar begin/instrText/
    end) is NOT picked up by the TOA field -- it produces "No table of
    authorities entries found". The TOA field itself still works as a complex
    field; only the TA marks must be fldSimple. See spikes/diagnostic.py.
    """
    ell = long_cite.replace('"', r"\"")
    ess = short_cite.replace('"', r"\"")
    instr = f' TA \\l "{ell}" \\s "{ess}" \\c {category} '
    fs = OxmlElement("w:fldSimple")
    fs.set(qn("w:instr"), instr)
    # a hidden empty run so the field has content (TA has no visible result)
    fs.append(_run(lambda: _text("")))
    return fs


def _text(value: str):
    t = OxmlElement("w:t")
    t.set(qn("xml:space"), "preserve")
    t.text = value
    return t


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
# updateFields flag (Word offers to build the table on open)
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
# Footnote plumbing (built entirely by hand -- no python-docx support)
# --------------------------------------------------------------------------
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
PR_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
FOOTNOTES_CT = (
    "application/vnd.openxmlformats-officedocument."
    "wordprocessingml.footnotes+xml"
)
FOOTNOTES_REL = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes"
)


def _footnotes_xml(ta_runs_xml: str) -> str:
    """word/footnotes.xml with the mandatory separator (-1) and
    continuation (0) footnotes plus one real footnote (id 1) that
    contains a TA field."""
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:footnotes xmlns:w="{W_NS}">
  <w:footnote w:type="separator" w:id="-1">
    <w:p><w:r><w:separator/></w:r></w:p>
  </w:footnote>
  <w:footnote w:type="continuationSeparator" w:id="0">
    <w:p><w:r><w:continuationSeparator/></w:r></w:p>
  </w:footnote>
  <w:footnote w:id="1">
    <w:p>
      <w:pPr><w:pStyle w:val="FootnoteText"/></w:pPr>
      <w:r><w:rPr><w:rStyle w:val="FootnoteReference"/></w:rPr><w:footnoteRef/></w:r>
      <w:r><w:t xml:space="preserve"> See Melendres v. Arpaio, 695 F.3d 990 (9th Cir. 2012).</w:t></w:r>
      {ta_runs_xml}
    </w:p>
  </w:footnote>
</w:footnotes>"""


def _ta_runs_as_xml(long_cite: str, short_cite: str, category: int = 1) -> str:
    """fldSimple form of a TA mark, for embedding in hand-built footnote XML.
    The w:instr attribute value is single-quoted, so the field code's double
    quotes are XML-escaped to &quot;."""
    # embedded literal double-quotes in a case name are rare; collapse to a
    # single quote for the spike so they don't collide with the field delimiter
    ell = long_cite.replace('"', "'")
    ess = short_cite.replace('"', "'")
    instr = f' TA \\l &quot;{ell}&quot; \\s &quot;{ess}&quot; \\c {category} '
    return (
        f"<w:fldSimple w:instr='{instr}'>"
        '<w:r><w:rPr><w:vanish/></w:rPr><w:t></w:t></w:r>'
        "</w:fldSimple>"
    )


def add_footnote_with_ta(doc: Document, para, long_cite, short_cite, category=1):
    """Attach a footnote (containing a TA field) to the end of `para`.
    Wires up footnotes.xml part, content-type override, and relationship."""
    from docx.opc.part import Part
    from docx.opc.packuri import PackURI

    package = doc.part.package

    # 1. footnotes.xml part
    xml = _footnotes_xml(_ta_runs_as_xml(long_cite, short_cite, category))
    partname = PackURI("/word/footnotes.xml")
    part = Part(partname, FOOTNOTES_CT, xml.encode("utf-8"), package)
    # 2. relationship from document.xml -> footnotes.xml
    rid = doc.part.relate_to(part, FOOTNOTES_REL)

    # 3. footnote reference run in the body paragraph
    r = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    rstyle = OxmlElement("w:rStyle")
    rstyle.set(qn("w:val"), "FootnoteReference")
    rpr.append(rstyle)
    r.append(rpr)
    ref = OxmlElement("w:footnoteReference")
    ref.set(qn("w:id"), "1")
    r.append(ref)
    para._p.append(r)
    return rid


# --------------------------------------------------------------------------
# Builders
# --------------------------------------------------------------------------
def build_body_only(path: Path):
    doc = Document()
    doc.add_heading("Argument", level=1)
    p = doc.add_paragraph(
        "The court has broad equitable power. See Arizona v. United States, "
        "567 U.S. 387 (2012). "
    )
    p._p.append(ta_field_simple(
        "Arizona v. United States, 567 U.S. 387 (2012)",
        "Arizona v. United States",
        category=1,
    ))

    doc.add_page_break()
    doc.add_heading("Table of Authorities", level=1)
    toa_p = doc.add_paragraph()
    append_runs_to_paragraph(toa_p, toa_field_runs(category=1))

    set_update_fields(doc)
    doc.save(str(path))


def build_with_footnote(path: Path):
    doc = Document()
    doc.add_heading("Argument", level=1)
    p = doc.add_paragraph(
        "The court has broad equitable power. See Arizona v. United States, "
        "567 U.S. 387 (2012). "
    )
    p._p.append(ta_field_simple(
        "Arizona v. United States, 567 U.S. 387 (2012)",
        "Arizona v. United States",
        category=1,
    ))

    # a second paragraph carrying a footnote whose text holds a TA field
    p2 = doc.add_paragraph(
        "Officers must have particularized suspicion for each stop."
    )
    add_footnote_with_ta(
        doc, p2,
        "Melendres v. Arpaio, 695 F.3d 990 (9th Cir. 2012)",
        "Melendres v. Arpaio",
        category=1,
    )

    doc.add_page_break()
    doc.add_heading("Table of Authorities", level=1)
    toa_p = doc.add_paragraph()
    append_runs_to_paragraph(toa_p, toa_field_runs(
        category=1,
        placeholder=">>> CLICK THIS LINE, then press fn+F9 to update <<<",
    ))

    set_update_fields(doc)
    doc.save(str(path))


def reopen_check(path: Path) -> str:
    """Weak self-check: the file must re-parse through python-docx and unzip."""
    import zipfile

    with zipfile.ZipFile(path) as z:
        bad = z.testzip()
        names = z.namelist()
    Document(str(path))  # raises if OOXML is malformed
    has_fn = "word/footnotes.xml" in names
    return f"reopened OK (zip intact={bad is None}, footnotes.xml={has_fn})"


def main():
    body = OUT / "minimal_body.docx"
    full = OUT / "minimal.docx"
    build_body_only(body)
    build_with_footnote(full)
    print(f"{body.name}: {reopen_check(body)}")
    print(f"{full.name}: {reopen_check(full)}")
    print("\nNEXT (manual gate): open BOTH in real MS Word.")
    print("  Expect: no 'Word repaired unreadable content' prompt, and after")
    print("  Ctrl+A then F9 the Table of Authorities lists the marked case(s).")


if __name__ == "__main__":
    main()
