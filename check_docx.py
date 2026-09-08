#!/usr/bin/env python
"""Pre-flight a .docx before marking it: report the things that change how you
should invoke mark_toa.py (see README 'Input format').

    .venv/bin/python check_docx.py "path/to/brief.docx"

The inspection itself lives in toa/preflight.py, so the web upload form applies
exactly these rules rather than a second copy of them that can drift.
"""
import os
import sys

from toa.preflight import inspect


def main(path):
    pf = inspect(path)
    if not pf.ok:
        print(f"error: {path} is {pf.error}")
        return 2

    print(f"{path}\n")
    print(f"  existing TA marks : {pf.ta_marks}")
    print(f"  tracked changes   : {pf.insertions} insertions, {pf.deletions} deletions")
    print(f"  comments          : {pf.comments}")
    print(f"  'TABLE OF AUTHORITIES' present : {pf.heading}")
    print(f"  compatibilityMode {pf.compat_mode or '?'} "
          f"({'authored in Word' if pf.word_authored else 'python-docx / older'})")

    print("\n  suggested command:")
    print(f'    .venv/bin/python mark_toa.py "{path}"'
          + (" --strip-existing-marks" if pf.strip_existing else ""))
    for w in pf.warnings:
        print(f"  ! {w}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(os.path.expanduser(sys.argv[1])))
