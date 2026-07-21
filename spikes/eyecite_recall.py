"""B0 spike: quantify eyecite recall on the real sample brief.

Runs eyecite over the brief text TWICE -- once including the printed
front-matter Table of Authorities region, once with it excluded -- to
(a) prove the double-count problem is real and (b) check the printed
TOA target counts reflect body citations.

Usage: python spikes/eyecite_recall.py input/brief.txt
Writes: spikes/eyecite_report.md
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

from eyecite import get_citations, resolve_citations
from eyecite.models import (
    FullCaseCitation,
    FullJournalCitation,
    FullLawCitation,
    IdCitation,
    ShortCaseCitation,
    SupraCitation,
)

# The printed front-matter TOA sits between the "TABLE OF AUTHORITIES"
# heading and the "INTRODUCTION" heading. Everything before INTRODUCTION is
# front matter (caption + TOC + printed TOA) -- no argument-body citations
# live there, so "body" = text from INTRODUCTION onward.
BODY_ANCHOR = "INTRODUCTION"


def split_front_matter(text: str) -> tuple[str, str]:
    """Return (full_text, body_text). body_text starts at the *second*
    occurrence of INTRODUCTION (the heading in the body, not the TOC line)."""
    idx = text.find(BODY_ANCHOR)
    # first hit is the TOC entry; find the next one (the real heading)
    second = text.find(BODY_ANCHOR, idx + len(BODY_ANCHOR))
    body_start = second if second != -1 else idx
    return text, text[body_start:]


def classify(cite) -> str:
    """Map an eyecite citation object to a coarse TOA category label."""
    if isinstance(cite, FullCaseCitation):
        return "Cases"
    if isinstance(cite, FullLawCitation):
        # sub-classify statutes vs regulations vs constitutional by reporter
        reporter = (cite.groups.get("reporter") or "").upper()
        raw = cite.matched_text().upper()
        if "C.F.R" in reporter or "C.F.R" in raw:
            return "Regulations"
        if "CONST" in reporter or "CONST" in raw:
            return "Constitutional"
        if "R." in raw and ("FED" in raw or "CIV" in raw or "CRIM" in raw):
            return "Rules"
        return "Statutes"
    if isinstance(cite, FullJournalCitation):
        return "Other Authorities"
    return "Other/Unknown"


def summarize(label: str, text: str) -> dict:
    cites = get_citations(text)
    resolved = resolve_citations(cites)

    type_counts = Counter(type(c).__name__ for c in cites)

    # distinct authorities = resolved Resource keys, categorized by their
    # anchoring full citation (first occurrence in the cluster)
    cat_counts: Counter = Counter()
    for resource, occurrences in resolved.items():
        anchor = occurrences[0]
        cat_counts[classify(anchor)] += 1

    short_forms = [
        (type(c).__name__, c.matched_text())
        for c in cites
        if isinstance(c, (IdCitation, SupraCitation, ShortCaseCitation))
    ]

    return {
        "label": label,
        "total_occurrences": len(cites),
        "distinct_authorities": len(resolved),
        "type_counts": dict(type_counts),
        "cat_counts": dict(cat_counts),
        "short_forms": short_forms,
        "resolved": resolved,
    }


def md_report(full: dict, body: dict) -> str:
    lines: list[str] = []
    lines.append("# B0 Spike: eyecite recall on sample brief\n")
    lines.append("Sample: MJMA Dkt 61 Motion for Preliminary Injunction "
                 "(D. Or., 9th Cir. federal).\n")
    lines.append("Printed TOA (ground truth): **49 Cases / 1 Statute / "
                 "2 Other Authorities / 1 Regulation = 53 authorities**.\n")

    lines.append("## Full text (INCLUDES printed TOA region)\n")
    lines.append(f"- Total citation occurrences: **{full['total_occurrences']}**")
    lines.append(f"- Distinct authorities after resolution: "
                 f"**{full['distinct_authorities']}**")
    lines.append(f"- By category: `{full['cat_counts']}`")
    lines.append(f"- By eyecite type: `{full['type_counts']}`\n")

    lines.append("## Body only (EXCLUDES front-matter TOC + printed TOA)\n")
    lines.append(f"- Total citation occurrences: **{body['total_occurrences']}**")
    lines.append(f"- Distinct authorities after resolution: "
                 f"**{body['distinct_authorities']}**")
    lines.append(f"- By category: `{body['cat_counts']}`")
    lines.append(f"- By eyecite type: `{body['type_counts']}`\n")

    delta = full["distinct_authorities"] - body["distinct_authorities"]
    lines.append("## Double-count check\n")
    lines.append(f"- Including the printed TOA adds **{delta}** phantom "
                 f"distinct-authority rows (citations parsed from inside the "
                 f"reference table itself). Confirms B4 must exclude that region.\n")

    lines.append("## Short-form occurrences (manual spot-check needed)\n")
    lines.append(f"- Body short/id/supra count: **{len(body['short_forms'])}**")
    lines.append("- Sample (first 15):")
    for tname, txt in body["short_forms"][:15]:
        lines.append(f"    - `{tname}`: {txt!r}")
    lines.append("")

    lines.append("## Distinct body authorities (resolved) -- first 60\n")
    for i, (resource, occ) in enumerate(body["resolved"].items()):
        if i >= 60:
            lines.append(f"    ... and {body['distinct_authorities'] - 60} more")
            break
        anchor = occ[0]
        lines.append(f"    - [{classify(anchor)}] {anchor.matched_text()!r} "
                     f"({len(occ)} occ)")
    return "\n".join(lines)


def main() -> None:
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("input/brief.txt")
    text = src.read_text(encoding="utf-8", errors="replace")
    full_text, body_text = split_front_matter(text)

    full = summarize("full", full_text)
    body = summarize("body", body_text)

    report = md_report(full, body)
    out = Path(__file__).parent / "eyecite_report.md"
    out.write_text(report, encoding="utf-8")

    # console summary
    print(f"FULL: {full['total_occurrences']} occ, "
          f"{full['distinct_authorities']} authorities, {full['cat_counts']}")
    print(f"BODY: {body['total_occurrences']} occ, "
          f"{body['distinct_authorities']} authorities, {body['cat_counts']}")
    print(f"Report written to {out}")


if __name__ == "__main__":
    main()
