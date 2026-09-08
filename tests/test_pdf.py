"""PDFs: readable for a review, never markable.

The corpus keeps both the PDF and the `pdftotext -layout` extraction of each
public filing, so the extractor can be held to the baseline the rest of the
suite is pinned against rather than merely "produced some text".
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from toa.extract import find_toa_region                 # noqa: E402
from toa.model import build_authorities                 # noqa: E402
from toa.pdf import PdfError, extract_text, is_pdf      # noqa: E402
from toa.preflight import inspect                       # noqa: E402
from toa.review import parse_printed_entries, review    # noqa: E402

PDF = ROOT / "input" / "dor-pcun-opp.pdf"
REF = ROOT / "input" / "dor-pcun-opp.txt"
DOCX = ROOT / "input" / "mjma-response.docx"


def test_format_is_decided_by_content_not_by_extension(tmp_path):
    assert is_pdf(PDF) and not is_pdf(DOCX)
    renamed = tmp_path / "actually-a-docx.pdf"
    renamed.write_bytes(DOCX.read_bytes())
    assert not is_pdf(renamed)
    assert not is_pdf(tmp_path / "does-not-exist.pdf")


@pytest.mark.skipif(not PDF.exists(), reason="corpus PDF not present")
def test_extraction_reproduces_the_pdftotext_baseline_for_the_table():
    """The printed table is recognised by its line shape, so the only
    extraction test that means anything is whether the table still parses the
    same way it does from the corpus baseline."""
    from_pdf = extract_text(PDF)
    ref = REF.read_text()
    a = parse_printed_entries(from_pdf, find_toa_region(from_pdf))
    b = parse_printed_entries(ref, find_toa_region(ref))
    assert len(a) == len(b) != 0
    # the same authorities, in the same order
    assert [e.key for e in a] == [e.key for e in b]


@pytest.mark.skipif(not PDF.exists(), reason="corpus PDF not present")
def test_a_pdf_reviews_to_the_same_findings_as_its_text_baseline():
    def run(text):
        r = find_toa_region(text)
        return review(text, build_authorities(text, toa_region=r).authorities, r)
    a, b = run(extract_text(PDF)), run(REF.read_text())
    assert a.matched == b.matched
    assert len(a.missing) == len(b.missing)
    # Findings may differ by one either way: the two extractions break lines in
    # different places, so a citation the second pass can confirm in one is
    # occasionally unreachable in the other. The counts must stay close.
    assert abs(len(a.uncited) - len(b.uncited)) <= 1


@pytest.mark.skipif(not PDF.exists(), reason="corpus PDF not present")
def test_preflight_says_a_pdf_can_be_reviewed_but_not_built():
    pf = inspect(PDF)
    assert pf.ok and pf.is_pdf and pf.kind == "pdf"
    assert pf.can_mark is False
    assert pf.heading is True
    assert inspect(DOCX).can_mark is True


def test_a_truncated_pdf_is_refused_in_words_a_reader_can_act_on(tmp_path):
    f = tmp_path / "bad.pdf"
    f.write_bytes(b"%PDF-1.4 and then nothing")
    with pytest.raises(PdfError) as e:
        extract_text(f)
    assert "could not be read as a PDF" in str(e.value)
    assert "password" in str(e.value)          # the likeliest real cause


def _blank_pdf(path, pages=3):
    """A structurally valid PDF whose pages carry no text -- what a scan looks
    like to a text extractor. Written by hand so the suite needs no PDF writer."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{i + 3} 0 R" for i in range(pages))
    objs.append(f"<< /Type /Pages /Count {pages} /Kids [{kids}] >>")
    for _ in range(pages):
        objs.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>")
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for n, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    path.write_bytes(bytes(out))
    return path


def test_a_scanned_pdf_is_named_as_such_rather_than_silently_empty(tmp_path):
    """A picture of a document yields no text. Saying "no citations found"
    would be true and useless; the reader needs to know why."""
    f = _blank_pdf(tmp_path / "scan.pdf")
    assert is_pdf(f)                            # it really is a readable PDF
    with pytest.raises(PdfError) as e:
        extract_text(f)
    assert "scan" in str(e.value) and "Word original" in str(e.value)


@pytest.mark.skipif(not PDF.exists(), reason="corpus PDF not present")
def test_a_pdf_of_many_pages_is_refused_before_it_is_parsed(monkeypatch):
    monkeypatch.setattr("toa.pdf.MAX_PAGES", 2)
    with pytest.raises(PdfError) as e:
        extract_text(PDF)
    assert "limit is 2" in str(e.value)
