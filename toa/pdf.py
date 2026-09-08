"""Read a PDF into the same plain text the rest of the tool expects.

The corpus was built with `pdftotext -layout`, and the layout part matters: a
printed Table of Authorities is recognised by its line shape -- an entry, dot
leaders, then a page number at the end of the line. Reflowed text loses that
and the table stops parsing. So extraction here preserves layout, and
`pdfplumber` was chosen over the alternatives by measuring exactly that:
across four corpus briefs it reproduced the `pdftotext -layout` review results
most closely (pypdf's layout mode matched 0 of 6 rows on one of them).

A PDF can be REVIEWED. It cannot be MARKED: building a table means inserting
Word field codes, and there is nowhere in a PDF to put them.
"""
from __future__ import annotations

import warnings
import zipfile

MAX_PAGES = 400
# Below this many characters per page a "PDF" is a picture of a document.
# Scanned filings are common enough in state practice to be worth naming, and
# OCR is not something to do silently behind someone's back.
_MIN_CHARS_PER_PAGE = 40


class PdfError(Exception):
    """Anything that means we cannot get usable text out, phrased for a reader."""


def is_pdf(path) -> bool:
    """By content, not by extension: people rename files, and the two formats
    have to be told apart before either reader is handed the wrong one."""
    try:
        with open(path, "rb") as fh:
            return fh.read(5) == b"%PDF-"
    except OSError:
        return False


def looks_like_docx(path) -> bool:
    try:
        return "word/document.xml" in zipfile.ZipFile(path).namelist()
    except Exception:                                   # noqa: BLE001
        return False


def extract_text(path) -> str:
    """Layout-preserving text for the whole document.

    Raises PdfError with something a non-technical reader can act on.
    """
    try:
        import pdfplumber
    except ImportError as exc:                          # pragma: no cover
        raise PdfError("PDF support is not installed on this server.") from exc

    with warnings.catch_warnings():
        # pdfminer is chatty about malformed-but-readable PDFs; the only thing
        # that matters here is whether text came out
        warnings.simplefilter("ignore")
        try:
            with pdfplumber.open(path) as pdf:
                pages = pdf.pages
                if len(pages) > MAX_PAGES:
                    raise PdfError(
                        f"This PDF has {len(pages)} pages, and the limit is "
                        f"{MAX_PAGES}. Split it, or upload the brief on its own "
                        f"without its exhibits.")
                chunks = [p.extract_text(layout=True) or "" for p in pages]
        except PdfError:
            raise
        except Exception as exc:                        # noqa: BLE001
            raise PdfError(
                "This file could not be read as a PDF. If it opens normally in "
                "a PDF reader, it may be password-protected."
            ) from exc

    text = "\n".join(chunks)
    if len(text.strip()) < _MIN_CHARS_PER_PAGE * max(1, len(chunks)):
        raise PdfError(
            "This PDF has almost no selectable text, which usually means it is "
            "a scan or a photograph of a document rather than one exported from "
            "Word. Text recognition is not something this tool does. Upload the "
            "Word original, or a PDF exported from it.")
    return text
