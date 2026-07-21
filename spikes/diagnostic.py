"""B1 diagnostic: figure out which TA-field encoding Word actually indexes.

Builds diagnostic.docx with THREE citations in the body, each marked with a
DIFFERENT TA-field encoding and a DISTINCT, alphabetically-obvious case name:

  AAA Complex v. Test  -> complex field, \\c 1  (unquoted category) [current]
  BBB Simple v. Test   -> w:fldSimple field, \\c 1
  CCC Quoted v. Test   -> complex field, \\c "1" (quoted category)

Then one TOA field (category 1). After you update fields in Word, the Table of
Authorities lists whichever encodings Word recognized -- so the entries that
appear name the winner unambiguously.

Usage: python spikes/diagnostic.py  -> diagnostic.docx
"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

# reuse the correct-order updateFields + toa builder from minimal_field
from minimal_field import set_update_fields, toa_field_runs, append_runs_to_paragraph

OUT = Path(__file__).parent


def _vanish_rpr():
    rpr = OxmlElement("w:rPr")
    rpr.append(OxmlElement("w:vanish"))
    return rpr


def complex_ta_runs(long_cite, short_cite, category='1'):
    """begin/instrText/end complex field. category passed as string so caller
    controls quoting."""
    ell = long_cite.replace('"', r"\"")
    ess = short_cite.replace('"', r"\"")
    instr = f' TA \\l "{ell}" \\s "{ess}" \\c {category} '
    runs = []
    # begin
    r = OxmlElement("w:r"); r.append(_vanish_rpr())
    fc = OxmlElement("w:fldChar"); fc.set(qn("w:fldCharType"), "begin"); r.append(fc)
    runs.append(r)
    # instr
    r = OxmlElement("w:r"); r.append(_vanish_rpr())
    t = OxmlElement("w:instrText"); t.set(qn("xml:space"), "preserve"); t.text = instr
    r.append(t); runs.append(r)
    # end
    r = OxmlElement("w:r"); r.append(_vanish_rpr())
    fc = OxmlElement("w:fldChar"); fc.set(qn("w:fldCharType"), "end"); r.append(fc)
    runs.append(r)
    return runs


def simple_ta_element(long_cite, short_cite, category='1'):
    """w:fldSimple form -- a single element carrying the field code."""
    ell = long_cite.replace('"', r"\"")
    ess = short_cite.replace('"', r"\"")
    instr = f' TA \\l "{ell}" \\s "{ess}" \\c {category} '
    fs = OxmlElement("w:fldSimple")
    fs.set(qn("w:instr"), instr)
    r = OxmlElement("w:r"); r.append(_vanish_rpr())
    t = OxmlElement("w:t"); t.set(qn("xml:space"), "preserve"); t.text = ""
    r.append(t); fs.append(r)
    return fs


def toa_field_runs_with_placeholder(category=1, passim=True, heading=True,
                                    placeholder="(update me)"):
    """TOA field whose cached result holds VISIBLE placeholder text, so it can
    be clicked and updated even before Word evaluates it."""
    switches = " TOA "
    if heading:
        switches += "\\h "
    switches += f'\\c "{category}" '
    if passim:
        switches += "\\p "
    runs = []
    # begin
    r = OxmlElement("w:r")
    r.append(_fldchar_local("begin")); runs.append(r)
    # instr
    r = OxmlElement("w:r"); r.append(_instr_local(switches)); runs.append(r)
    # separate
    r = OxmlElement("w:r"); r.append(_fldchar_local("separate")); runs.append(r)
    # cached VISIBLE result
    r = OxmlElement("w:r")
    t = OxmlElement("w:t"); t.set(qn("xml:space"), "preserve"); t.text = placeholder
    r.append(t); runs.append(r)
    # end
    r = OxmlElement("w:r"); r.append(_fldchar_local("end")); runs.append(r)
    return runs


def _fldchar_local(kind):
    fc = OxmlElement("w:fldChar")
    fc.set(qn("w:fldCharType"), kind)
    return fc


def _instr_local(text):
    t = OxmlElement("w:instrText")
    t.set(qn("xml:space"), "preserve")
    t.text = text
    return t


def build(path: Path):
    doc = Document()
    doc.add_heading("Argument", level=1)

    p = doc.add_paragraph("First point about equitable power. ")
    append_runs_to_paragraph(p, complex_ta_runs(
        "AAA Complex v. Test, 100 U.S. 1 (2001)", "AAA Complex v. Test", "1"))

    p = doc.add_paragraph("Second point about particularized suspicion. ")
    p._p.append(simple_ta_element(
        "BBB Simple v. Test, 200 U.S. 2 (2002)", "BBB Simple v. Test", "1"))

    p = doc.add_paragraph("Third point about agency regulations. ")
    append_runs_to_paragraph(p, complex_ta_runs(
        "CCC Quoted v. Test, 300 U.S. 3 (2003)", "CCC Quoted v. Test", '"1"'))

    doc.add_page_break()
    doc.add_heading("Table of Authorities", level=1)
    toa_p = doc.add_paragraph()
    append_runs_to_paragraph(
        toa_p,
        toa_field_runs_with_placeholder(
            category=1,
            placeholder=">>> CLICK THIS LINE, then press fn+F9 to update <<<",
        ),
    )

    set_update_fields(doc)
    doc.save(str(path))


if __name__ == "__main__":
    out = OUT / "diagnostic.docx"
    build(out)
    Document(str(out))  # reparse check
    print(f"wrote {out.name}")
    print("Open in Word. Then EXPLICITLY update: Cmd+A, then fn+F9 (or")
    print("right-click the 'No entries' text -> Update Field).")
    print("Report which of AAA / BBB / CCC appear in the Table of Authorities.")
