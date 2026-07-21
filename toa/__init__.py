"""Auto-mark legal citations in a .docx so Word can build a Table of Authorities.

Proof-of-concept pipeline:
    build_demo_docx  -- turn pdftotext output into a clean single-run .docx
    extract          -- flatten runs into a single offset-addressable string
    model            -- run eyecite, resolve short forms, build Authority rows
    classify         -- map citations to Word TOA categories
    inject           -- stamp TA fldSimple marks + a TOA field into the doc
    audit            -- write a human-readable verification report

The field encoding lives in `fields.py`, copied verbatim from the verified
spike (spikes/minimal_field.py). Do not re-invent it.
"""
