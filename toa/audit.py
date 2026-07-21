"""Write a human-readable verification report for a marked document."""

from __future__ import annotations

from collections import defaultdict

from eyecite.models import (
    FullCaseCitation,
    IdCitation,
    ShortCaseCitation,
    SupraCitation,
)

from toa.classify import CATEGORY_ORDER
from toa.model import format_long_cite, verbatim_long_cite


def _likely_truncated(long_cite: str) -> bool:
    """Heuristic: does this case long_cite look like eyecite dropped a leading
    party phrase? Flags cites that start with a lowercase word, or with a
    connector phrase that implies a missing prefix ("the " <- "Alliance for the",
    "for " <- "Ctr. for", "del " <- "Valle del", "rel. " <- "United States ex
    rel."). Surfaced for manual review, not auto-fixed."""
    if not long_cite:
        return False
    tokens = long_cite.split()
    if not tokens:
        return False
    if tokens[0][:1].islower():
        return True
    low = long_cite.lower()
    return low.startswith(("the ", "for ", "del ", "rel. "))


def write_audit(path, authorities, cites, resolved, mark_audit, full_text="",
                merges=None, excluded_dockets=None, additional_not_found=None):
    """Write a markdown audit report.

    authorities : list[Authority]
    cites       : raw eyecite citation list (document order)
    resolved    : {Resource: [occurrences]}
    mark_audit  : dict returned by inject.mark_document
    full_text   : the extracted document text (so the short-form "resolved to"
                  parent matches the actual stamped verbatim long_cite)
    merges      : list of (kept_long_cite, [dropped_pages]) from pincite merge
    excluded_dockets : docket long_cites dropped by --exclude-declaration-dockets
    additional_not_found : manually-added long_cites whose LOCATE_STRING was not
                  found in the body (added with 0 marks)
    """
    merges = merges or []
    excluded_dockets = excluded_dockets or []
    additional_not_found = additional_not_found or []
    lines: list[str] = []
    lines.append("# Table of Authorities -- Auto-Mark Audit\n")

    # ---- summary ---------------------------------------------------------
    by_cat_count: dict[str, int] = defaultdict(int)
    by_cat_occ: dict[str, int] = defaultdict(int)
    for a in authorities:
        by_cat_count[a.category_label] += 1
        by_cat_occ[a.category_label] += len(a.occurrences)

    lines.append("## Summary\n")
    lines.append(f"- Distinct authorities: **{len(authorities)}**")
    for cat in CATEGORY_ORDER:
        if by_cat_count.get(cat):
            lines.append(
                f"    - {cat}: {by_cat_count[cat]} authorities, "
                f"{by_cat_occ[cat]} occurrences"
            )
    single = mark_audit["marked"]
    crossrun = mark_audit.get("marked_crossrun", 0)
    lines.append(
        f"- TA marks stamped: **{single + crossrun}** "
        f"({single} single-run + {crossrun} cross-run)"
    )
    lines.append(
        f"- Occurrences skipped inside printed-TOA region: "
        f"**{mark_audit['skipped_toa']}**"
    )
    lines.append(
        f"- Cross-run spans recovered (now marked): "
        f"**{crossrun}**"
    )
    lines.append(
        f"- Occurrences truly unmappable (skipped): "
        f"**{mark_audit.get('skipped_unmappable', 0)}**"
    )
    if excluded_dockets:
        lines.append(
            f"- Declaration-context dockets excluded by flag: "
            f"**{len(excluded_dockets)}**"
        )
    if mark_audit.get("toa_categories"):
        cats = ", ".join(mark_audit["toa_categories"])
        lines.append(f"- TOA field categories emitted: {cats}")
    lines.append("")

    # ---- authorities by category ----------------------------------------
    lines.append("## Authorities by category\n")
    for cat in CATEGORY_ORDER:
        rows = [a for a in authorities if a.category_label == cat]
        if not rows:
            continue
        lines.append(f"### {cat} (\\c {rows[0].category_num})\n")
        for a in sorted(rows, key=lambda x: x.long_cite.lower()):
            lines.append(
                f"- **{a.long_cite}**  \n"
                f"  short: `{a.short_cite}` -- {len(a.occurrences)} occurrence(s)"
            )
        lines.append("")

    # ---- merged duplicate authorities -----------------------------------
    lines.append("## Merged duplicate authorities\n")
    if merges:
        lines.append(
            "Same case collapsed into one TOA row -- pincites (different pages), "
            "parallel reporters, or exact-WL duplicates. Dropped rows' "
            "occurrences fold into the kept row.\n"
        )
        for kept, dropped in merges:
            labels = ", ".join(str(p) for p in dropped)
            lines.append(f"- kept **{kept}** — dropped duplicate(s): {labels}")
    else:
        lines.append("- (none)")
    lines.append("")

    # ---- likely-truncated case names ------------------------------------
    truncated = [
        a for a in authorities
        if a.category_label == "Cases"
        and (getattr(a, "truncated", False) or _likely_truncated(a.long_cite))
    ]
    lines.append("## Likely-truncated names (verify/fix manually)\n")
    if truncated:
        lines.append(
            "eyecite's party detection dropped a leading phrase on these; the "
            "long cite starts mid-name. Verify against the source and fix by "
            "hand if needed.\n"
        )
        for a in sorted(truncated, key=lambda x: x.long_cite.lower()):
            lines.append(f"- **{a.long_cite}**  (short: `{a.short_cite}`)")
    else:
        lines.append("- (none flagged)")
    lines.append("")

    # ---- short-form resolutions -----------------------------------------
    lines.append("## Short-form resolutions (verify)\n")
    lines.append(
        "Every Id./supra/short-case citation, in document order, with the "
        "parent authority it resolved to.\n"
    )

    # map each occurrence citation object -> its cluster's long_cite, computed
    # the SAME way build_authorities stamps it (verbatim for cases) so the audit
    # is internally consistent with the marks in the docx
    occ_to_long: dict[int, str] = {}
    for resource, occurrences in resolved.items():
        anchor = getattr(resource, "citation", None) or occurrences[0]
        if isinstance(anchor, FullCaseCitation):
            long_cite = verbatim_long_cite(anchor, full_text) \
                or format_long_cite(anchor)
        else:
            long_cite = format_long_cite(anchor)
        for occ in occurrences:
            occ_to_long[id(occ)] = long_cite

    short_rows = 0
    for c in cites:
        if isinstance(c, (IdCitation, SupraCitation, ShortCaseCitation)):
            parent = occ_to_long.get(id(c), "(unresolved)")
            lines.append(
                f"- `{type(c).__name__}` {c.matched_text()!r} -> {parent}"
            )
            short_rows += 1
    if short_rows == 0:
        lines.append("- (none found)")
    lines.append("")
    lines.append(f"Total short-form occurrences: **{short_rows}**")

    # ---- excluded dockets (by flag) -------------------------------------
    lines.append("\n## Excluded dockets (by flag)\n")
    if excluded_dockets:
        lines.append(
            "Dropped by --exclude-declaration-dockets: every occurrence is a "
            "declaration / 'filed at' reference, not a cited authority.\n"
        )
        for cite in excluded_dockets:
            # DISTINCT plain 'excluded:' prefix (not the '- **cite**' authority
            # format) so section-scoped greps can tell them apart
            lines.append(f"- excluded: {cite}")
    else:
        lines.append("- (none)")

    # ---- manually-added authorities not found in body ------------------
    if additional_not_found:
        lines.append("\n## Manually-added authorities (not found in body)\n")
        lines.append(
            "Added from the --additional sidecar but their LOCATE_STRING was "
            "not found in the body, so they carry 0 marks (verify the locate "
            "string or add the mark by hand).\n"
        )
        for cite in additional_not_found:
            lines.append(f"- not-located: {cite}")

    # ---- truly-unmappable spans (should be empty) -----------------------
    lines.append("\n## Cross-run / unmappable spans skipped\n")
    if mark_audit["crossrun_examples"]:
        for long_cite, span in mark_audit["crossrun_examples"]:
            lines.append(f"- {long_cite} @ {span}")
    else:
        lines.append("- (none)")

    text = "\n".join(lines) + "\n"
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return text
