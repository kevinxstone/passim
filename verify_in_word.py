#!/usr/bin/env python
"""Build the Table of Authorities in real Microsoft Word and check the result.

This is the half of the verification that `verify_marked.py` cannot do. Word is
the only thing that can answer "does the table actually build?" -- LibreOffice
has no Table of Authorities index type at all (LEARNINGS L11) -- but Word for
Mac is scriptable, so the answer can be collected without a human pressing F9.

    python verify_in_word.py out/brief-marked.docx [...]

For each file it opens the document, updates every TOA field, reads the built
table back out, and closes WITHOUT saving. Exit status is non-zero if any table
failed to build.

Requires Microsoft Word (Mac). Two permission gates, both one-off:

  * macOS asks once for permission to control Word;
  * Word itself sandboxes script-initiated opens and shows a modal "Grant File
    Access" sheet the first time a script asks for a given file. That sheet
    blocks indefinitely, so this script times out at 75s rather than waiting --
    approve the sheet, or open the file in Word by hand once, then re-run.

By default Word is left running with the documents open (see the note on
_SCRIPT). Pass --quit to close Word cleanly afterwards: every open document is
marked saved first (nothing is written to disk), which is what lets `quit`
succeed. Use it on repeated runs -- documents that are never closed accumulate
until Word has to be force-quit. A file that is already open in Word is refused
rather than scored stale -- close it and re-run.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys

# "No table of authorities entries found." is what Word renders when it has
# marks it will not index -- the LEARNINGS L1 failure mode.
NOT_FOUND = "No table of authorities entries found"
PLACEHOLDER = ">>> click + fn+F9 to build <<<"

# Word (16.112) exposes no `close` for documents, and `quit` is refused while a
# document is dirty, so the document is left open and merely marked saved --
# that stops Word prompting later. Nothing is ever written back to disk.
#
# A document that is ALREADY open is NOT reused: Word would update the copy it
# read earlier, not the file now on disk, and report a stale result (it did --
# a regenerated file with one TOA field was scored as two). Instead the script
# reports it and the caller closes it (or quits Word) and re-runs; the sandbox
# grant survives, so the fresh open shows no sheet.
_SCRIPT = '''
on run argv
    set inPath to item 1 of argv
    set wanted to item 2 of argv
    with timeout of 75 seconds
    tell application "Microsoft Word"
        set display alerts to alerts none
        repeat with od in (get every document)
            if (name of od) is wanted then return "@@ALREADY-OPEN@@"
        end repeat
        set d to open file name inPath
        set out to ""
        repeat with t in (get tables of authorities of d)
            update t
        end repeat
        repeat with t in (get tables of authorities of d)
            set out to out & (content of (text object of t)) & "\\n@@@\\n"
        end repeat
        try
            set saved of d to true
        end try
        return out
    end tell
    end timeout
end run
'''


_QUIT = '''
with timeout of 60 seconds
tell application "Microsoft Word"
    set display alerts to alerts none
    repeat with od in (get every document)
        try
            set saved of od to true
        end try
    end repeat
    quit saving no
end tell
end timeout
'''


def quit_word() -> bool:
    """Quit Word without writing anything. `quit` is refused while any document
    is dirty (L12), so every document is marked saved first."""
    p = subprocess.run(["osascript", "-"], input=_QUIT, capture_output=True,
                       text=True, timeout=90)
    return p.returncode == 0


def build_in_word(path):
    """Return the list of built TOA bodies, one per TOA field.

    Deliberately fails FAST. Word sandboxes script-initiated opens: the first
    time a script asks for a file Word has not seen, it puts up a modal "Grant
    File Access" sheet and blocks until someone clicks it. That is unbounded,
    so a long timeout here does not wait out a slow update -- it wedges Word
    for the whole duration. 75 seconds is comfortably longer than the update on
    the largest document in the corpus and short enough to hand control back.
    """
    p = subprocess.run(["osascript", "-", os.path.abspath(path),
                        os.path.basename(path)],
                       input=_SCRIPT, capture_output=True, text=True,
                       timeout=100)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.strip() or "osascript failed")
    if "@@ALREADY-OPEN@@" in p.stdout:
        raise RuntimeError(
            f"{os.path.basename(path)} is already open in Word -- the result "
            f"would reflect that in-memory copy, not the file on disk. Close "
            f"it (or quit Word) and re-run.")
    return [b for b in p.stdout.split("@@@") if b.strip()]


def verify(path):
    print(f"\n{os.path.basename(path)}")
    try:
        tables = build_in_word(path)
    except subprocess.TimeoutExpired:
        print("  FAIL  timed out -- Word is most likely showing a 'Grant File "
              "Access' sheet.\n        Approve it (or open the file in Word "
              "once by hand), then re-run.")
        return False
    except Exception as exc:                      # noqa: BLE001 - report, don't raise
        msg = str(exc)
        if "-1712" in msg:
            msg += ("\n        (AppleEvent timed out -- usually the same "
                    "'Grant File Access' sheet. Approve it and re-run.)")
        print(f"  FAIL  Word could not build the table: {msg}")
        return False

    ok = bool(tables)
    if not tables:
        print("  FAIL  no table of authorities field in the document")
    total = 0
    for i, body in enumerate(tables, 1):
        # each entry is "<cite>\t<pages>"; the category heading has no tab
        entries = [ln for ln in body.replace("\r", "\n").split("\n") if "\t" in ln]
        # Word may return one long run rather than lines; fall back to counting tabs
        n = len(entries) or body.count("\t")
        total += n
        bad = NOT_FOUND in body or PLACEHOLDER in body
        state = "FAIL" if (bad or not n) else "PASS"
        note = (f"  ({NOT_FOUND!r} -- Word is ignoring the marks, see L1)"
                if NOT_FOUND in body else
                "  (still the placeholder -- the field did not update)"
                if PLACEHOLDER in body else "" if n else "  (empty)")
        head = " ".join(body.split())[:44]
        print(f"  {state}  table {i}: {n} entries   {head}...{note}")
        ok &= not bad and bool(n)
    print(f"  {total} entries built in total")
    return ok


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Build the Table of Authorities in real "
                                 "Word and check the result.")
    ap.add_argument("files", nargs="*", help="marked .docx files")
    ap.add_argument("--quit", action="store_true",
                    help="quit Word cleanly afterwards (marks documents saved first; "
                         "writes nothing). Recommended on repeated runs")
    args = ap.parse_args(argv)
    if not args.files:
        print(__doc__)
        return 2
    results = [verify(os.path.expanduser(a)) for a in args.files]
    print("\n" + ("Word built every table -- end-to-end verified"
                  if all(results) else "FAILURES above"))
    if args.quit:
        print("Word quit cleanly" if quit_word()
              else "could not quit Word -- quit it by hand (nothing was saved)")
    else:
        print("(documents are left open in Word, unmodified on disk; "
              "use --quit to close it)")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
