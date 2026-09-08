"""Inspect a .docx before marking it, as data rather than printed text.

Everything here is read straight off the zip with regexes, never python-docx:
the whole point is to answer "can this file be marked, and how" for a file we
may not be able to open at all. check_docx.py prints this for the CLI; the web
upload form turns the same fields into the flags it passes to run_pipeline.
"""
from __future__ import annotations

import os
import re
import zipfile
from dataclasses import dataclass, field

PARTS = ("document.xml", "footnotes.xml", "endnotes.xml")


@dataclass
class Preflight:
    ok: bool                       # False -> error is set and nothing else is meaningful
    error: str | None = None
    kind: str = "docx"             # "docx" | "pdf"
    ta_marks: int = 0
    insertions: int = 0
    deletions: int = 0
    comments: int = 0
    heading: bool = False
    compat_mode: int = 0
    lock_file: str | None = None
    warnings: list = field(default_factory=list)

    @property
    def is_pdf(self) -> bool:
        return self.kind == "pdf"

    @property
    def can_mark(self) -> bool:
        """Marking means writing Word field codes into the document. A PDF has
        nowhere to put them, so it can be reviewed and not built."""
        return self.kind == "docx"

    @property
    def word_authored(self) -> bool:
        return self.compat_mode >= 15      # 15+ = saved by Word 2013 or later

    @property
    def strip_existing(self) -> bool:
        """The flag run_pipeline needs: re-marking a document that already
        carries TA marks would double every entry."""
        return self.ta_marks > 0

    @property
    def review_warnings(self) -> list:
        """The subset that still means something when nothing is being changed.

        Reviewing a table rewrites nothing, so the note about existing TA marks
        being removed and re-created is not just irrelevant there, it is
        alarming and untrue. Tracked changes and comments still matter: they
        move the text the citations are read out of.
        """
        return [w for w in self.warnings
                if not w.startswith("The document already carries")]

    @property
    def blocking(self) -> list:
        """Warnings the operator must clear BEFORE marking, as opposed to
        things that merely change the result."""
        return [w for w in self.warnings if w.startswith(("Tracked changes",
                                                          "Comments",
                                                          "Word lock file"))]


def _lockfile(path) -> str | None:
    """Word's owner file for `path`, if present.

    Word writes `~$<name>` beside an open document and leaves it behind when
    force-quit. A stale one makes Word believe the document is still open
    elsewhere, and it then HANGS on open -- with no error to read, so it looks
    like a corrupt file. Cheap to spot, expensive to diagnose (L11).
    """
    d, n = os.path.split(os.path.abspath(path))
    for cand in (os.listdir(d) if os.path.isdir(d) else []):
        # Word truncates the stem to fit "~$" + 20 chars of the original name
        if cand.startswith("~$") and n.endswith(cand[2:]):
            return os.path.join(d, cand)
    return None


def inspect(path, *, check_lock: bool = True) -> Preflight:
    """Read `path` and report what marking or reviewing it would involve.

    Handles both Word documents and PDFs; `kind` says which, and `can_mark`
    says whether a table can be built from it.

    `check_lock` is for uploads: a temp file the server just wrote cannot have
    a Word owner file beside it, and looking for one only risks a false hit on
    a neighbouring upload.
    """
    from toa.pdf import PdfError, extract_text, is_pdf

    if is_pdf(path):
        try:
            text = extract_text(path)
        except PdfError as exc:
            return Preflight(False, error=str(exc), kind="pdf")
        pf = Preflight(True, kind="pdf",
                       heading=bool(re.search(r"TABLE\s+OF\s+AUTHORITIES",
                                              text, re.I)))
        if not pf.heading:
            pf.warnings.append(
                "No 'TABLE OF AUTHORITIES' heading was found in this PDF, so "
                "there may be no table in it to check.")
        return pf

    try:
        z = zipfile.ZipFile(path)
        names = z.namelist()
        if "word/document.xml" not in names:
            return Preflight(False, error="not a Word document (no document part)")
        xml = "".join(z.read(n).decode("utf8", "replace")
                      for n in names if n.endswith(PARTS))
    except zipfile.BadZipFile:
        return Preflight(False, error="not a readable .docx -- PDF and legacy "
                                      ".doc are different formats and are not "
                                      "supported")
    except FileNotFoundError:
        return Preflight(False, error="file not found")
    except Exception as exc:                        # noqa: BLE001 - report, don't crash
        return Preflight(False, error=f"could not be read ({type(exc).__name__})")

    ta = (len([t for t in re.findall(r"<w:instrText[^>]*>(.*?)</w:instrText>",
                                     xml, re.S) if " TA " in t])
          + len([m for m in re.findall(r'w:instr="([^"]*)"', xml)
                 if " TA " in m]))
    settings = (z.read("word/settings.xml").decode("utf8", "replace")
                if "word/settings.xml" in names else "")
    m = re.search(r'compatibilityMode[^>]*w:val="(\d+)"', settings)

    pf = Preflight(
        True,
        ta_marks=ta,
        insertions=xml.count("<w:ins "),
        deletions=xml.count("<w:del "),
        comments=xml.count("commentRangeStart"),
        heading=bool(re.search(r"TABLE\s+OF\s+AUTHORITIES", xml, re.I)),
        compat_mode=int(m.group(1)) if m else 0,
        lock_file=_lockfile(path) if check_lock else None,
    )
    if pf.insertions or pf.deletions:
        pf.warnings.append(
            f"Tracked changes are present ({pf.insertions} insertions, "
            f"{pf.deletions} deletions). Accept or reject them in Word first: "
            f"marks land in the text as it stands now.")
    if pf.comments:
        pf.warnings.append(
            f"Comments are present ({pf.comments}). Clear them in Word first.")
    if not pf.heading:
        pf.warnings.append(
            "No 'TABLE OF AUTHORITIES' heading was found, so the table will be "
            "placed at the very start of the document and you will need to move it.")
    if pf.lock_file:
        pf.warnings.append(
            f"Word lock file present ({os.path.basename(pf.lock_file)}). The "
            f"document is open in Word, or Word was force-quit. Close it or "
            f"delete that file, or Word will hang on the output.")
    if pf.ta_marks:
        pf.warnings.append(
            f"The document already carries {pf.ta_marks} TA marks. They will be "
            f"removed and re-created, so entries are not duplicated.")
    return pf
