"""Turn pdftotext output into a clean single-run .docx for the demo.

Splitting on blank lines yields one paragraph per text block, and each
paragraph gets exactly ONE run. This is deliberate: single-run paragraphs make
the offset -> run mapping in extract.py trivial (a citation never straddles two
runs unless it straddles a blank-line block boundary, which we skip).

The text is preserved exactly -- no normalization -- so the string eyecite
parses matches what a reader sees.
"""

from __future__ import annotations

import re
from pathlib import Path

from docx import Document

# one or more blank lines (possibly with trailing spaces) separate blocks
_BLOCK_SEP = re.compile(r"\n[ \t]*\n")

# XML 1.0 forbids control chars except \t \n \r. pdftotext emits form-feed
# (\x0c) page breaks and the occasional other control char; map form-feed to a
# newline (so it still separates blocks) and drop any other forbidden char.
_BAD_CTRL = re.compile(r"[\x00-\x08\x0b\x0e-\x1f]")


def sanitize(text: str) -> str:
    """Make text XML-safe: form-feed -> newline, drop other control chars."""
    return _BAD_CTRL.sub("", text.replace("\x0c", "\n"))


def split_blocks(text: str) -> list[str]:
    """Split `text` into blocks on blank lines. Empty blocks are dropped."""
    blocks = _BLOCK_SEP.split(text)
    return [b for b in blocks if b.strip() != ""]


def build_docx_from_text(txt_path, docx_path) -> str:
    """Build `docx_path` from the text file at `txt_path`.

    One <w:p> per blank-line-delimited block, one run per paragraph, text
    preserved exactly. Returns docx_path (str).
    """
    txt_path = Path(txt_path)
    docx_path = Path(docx_path)
    text = sanitize(txt_path.read_text(encoding="utf-8", errors="replace"))

    doc = Document()
    for block in split_blocks(text):
        para = doc.add_paragraph()
        para.add_run(block)

    docx_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(docx_path))
    return str(docx_path)


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    txt = root / "input" / "brief.txt"
    out = root / "input" / "brief.docx"
    build_docx_from_text(txt, out)
    doc = Document(str(out))
    print(f"wrote {out} ({len(doc.paragraphs)} paragraphs)")


if __name__ == "__main__":
    main()
