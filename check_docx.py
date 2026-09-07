#!/usr/bin/env python
"""Pre-flight a .docx before marking it: report the things that change how you
should invoke mark_toa.py (see README 'Input format').

    .venv/bin/python check_docx.py "path/to/brief.docx"
"""
import os
import re
import sys
import zipfile

PARTS = ("document.xml", "footnotes.xml", "endnotes.xml")


def main(path):
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, FileNotFoundError):
        print(f"error: {path} is not a readable .docx "
              f"(PDF and legacy .doc are not supported)")
        return 2
    xml = "".join(z.read(n).decode("utf8", "replace") for n in z.namelist()
                  if n.endswith(PARTS))

    ta = (len([t for t in re.findall(r"<w:instrText[^>]*>(.*?)</w:instrText>",
                                     xml, re.S) if " TA " in t])
          + len([m for m in re.findall(r'w:instr="([^"]*)"', xml)
                 if " TA " in m]))
    ins, dele = xml.count("<w:ins "), xml.count("<w:del ")
    comments = xml.count("commentRangeStart")
    heading = bool(re.search(r"TABLE\s+OF\s+AUTHORITIES", xml, re.I))

    print(f"{path}\n")
    print(f"  existing TA marks : {ta}")
    print(f"  tracked changes   : {ins} insertions, {dele} deletions")
    print(f"  comments          : {comments}")
    print(f"  'TABLE OF AUTHORITIES' present : {heading}")

    flags, warn = [], []
    if ta:
        flags.append("--strip-existing-marks")
    if ins or dele:
        warn.append("accept all tracked changes in Word first")
    if comments:
        warn.append("clear all comments in Word first")
    if not heading:
        warn.append("no TOA heading found -- fields will land at the START of "
                    "the document and you must move them")

    print("\n  suggested command:")
    print(f'    .venv/bin/python mark_toa.py "{path}"'
          + ("".join(" " + f for f in flags) or ""))
    for w in warn:
        print(f"  ! {w}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(os.path.expanduser(sys.argv[1])))
