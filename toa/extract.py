"""Flatten a .docx body into one offset-addressable string.

For the demo docx (one run per paragraph, produced by build_demo_docx) this is
trivial: walk doc.paragraphs, concatenate each paragraph's text, and put a
single "\\n" separator between paragraphs. The returned `full_text` is the
EXACT string that must be handed to eyecite -- `full_text[start:end]` for any
run_index entry equals that run's text, so citation spans found by eyecite map
straight back onto runs.

TODO: a real authored brief also carries citations in footnotes; a production
version would additionally walk word/footnotes.xml and append those runs with
their own offset spans. The demo brief is reflowed inline (pdftotext output) so
it has no footnote parts -- body-only extraction is complete here.
"""

from __future__ import annotations

PARA_SEP = "\n"


def extract_runs(doc):
    """Return (full_text, run_index).

    run_index is a list of dicts {"start", "end", "para", "run"} in document
    reading order, one entry per text run, such that
        full_text[entry["start"]:entry["end"]] == entry-run's text.
    Paragraphs are joined by a single PARA_SEP; the separator length is
    accounted for in the running offset so full_text stays consistent.
    """
    parts: list[str] = []
    run_index: list[dict] = []
    offset = 0
    paragraphs = doc.paragraphs
    for p_i, para in enumerate(paragraphs):
        for run in para.runs:
            text = run.text
            start = offset
            end = offset + len(text)
            run_index.append({
                "start": start,
                "end": end,
                "para": para,
                "run": run._r,
                # exact python-docx Run.text (w:br -> "\n", w:tab -> "\t"); the
                # run-splitter in inject.py must rebuild from THIS, not itertext.
                "text": text,
            })
            parts.append(text)
            offset = end
        # separator between paragraphs (not after the last one)
        if p_i != len(paragraphs) - 1:
            parts.append(PARA_SEP)
            offset += len(PARA_SEP)
    return "".join(parts), run_index


def find_run_at(run_index, offset):
    """Return the run_index entry whose [start, end) contains `offset`, or None.

    A paragraph-separator position (between two runs) belongs to no run and
    returns None -- callers treat that as a cross-run / unmappable span.
    """
    for entry in run_index:
        if entry["start"] <= offset < entry["end"]:
            return entry
    return None
