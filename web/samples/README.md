# Sample document

`perrodin.txt` is *State v. Perrodin*, A169186, the State of Oregon's
answering brief in the Court of Appeals (2021), from the State of Oregon Law
Library's public brief collection. It is the same text as
`input/or-coa-perrodin.txt`, rebuilt into a Word document at run time by
`toa/build_demo_docx.py`, so a tester can try both modes without uploading
a document of their own.

One edit from the corpus copy: a page number that `pdftotext` had dropped
between the two halves of the *Webber* citation is removed, because a Word
document would never contain it and the sample should show the reviewer's
findings, not the PDF converter's.
