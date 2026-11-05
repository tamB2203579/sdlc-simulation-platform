"""NASA SRS template, following the Software Requirements Specification content of NASA SWEHB 5.09
(NPR 7150.2D, SWE-109) with the MIL-STD-498-style CSCI requirements layout.

Chapters cover the SWE-109 content items a–g: Introduction and System Overview (narrative), the CSCI
Requirements with all 18 numbered subsections (§3.1–3.18), Qualification Provisions, bidirectional
Requirements Traceability, Requirements Partitioning for phased delivery, Supporting Requirements
Rationale, and a Notes appendix of open work items. Narrative chapters are grounded prose; requirement
subsections render deterministically from the numbered requirement records, and every mandated
subsection appears even when empty (marked "not applicable") so the structure matches the standard.
"""

from __future__ import annotations

from typing import List

from app.services.report.section_map import NASA_CSCI, nasa_subsection
from app.services.report.templates.base import (
    RenderContext,
    Section,
    SrsTemplate,
    clean_product_summary,
    criticality_md,
    curated_glossary,
    labels,
    llm_narrative,
    open_items_md,
    project_grounding,
    render_subsections,
    rtm_table,
    states_modes_md,
    truncate,
    verification_matrix,
)

# Meeting priority -> delivery increment, so §6 partitions the backlog for phased delivery.
_INCREMENTS = {
    "en": [
        ("must", "Increment 1 — core (must-have)"),
        ("should", "Increment 2 — important (should-have)"),
        ("could", "Increment 3 — optional (could-have)"),
        ("unknown", "Unscheduled — priority to be decided"),
    ],
    "vi": [
        ("must", "Giai đoạn 1 — cốt lõi (bắt buộc)"),
        ("should", "Giai đoạn 2 — quan trọng (nên có)"),
        ("could", "Giai đoạn 3 — tuỳ chọn (có thể)"),
        ("unknown", "Chưa xếp lịch — ưu tiên chưa quyết"),
    ],
}


def _introduction(ctx: RenderContext) -> str:
    lb = labels(ctx.lang)
    docs = ", ".join(ctx.project.get("source_documents") or []) or "N/A"
    desc = clean_product_summary(ctx.project.get("summary") or "")
    if ctx.lang == "vi":
        fallback = f"Tài liệu này đặc tả các yêu cầu phần mềm cho {ctx.project_name}. {desc}".strip()
    else:
        fallback = f"This document specifies the software requirements for {ctx.project_name}. {desc}".strip()
    prose = llm_narrative(
        ctx,
        "Write a concise Introduction (one short paragraph): the purpose of this document and the scope of "
        "the product. State what the product is for; do not restate the brief verbatim or list every term.",
        project_grounding(ctx),
        fallback,
    )
    out = [prose, "", f"**{lb['refDocs']}:** {docs}"]
    gloss = curated_glossary(ctx.project)
    if gloss:
        out += ["", f"### {lb['definitions']}", *gloss]
    return "\n".join(out)


def _system_overview(ctx: RenderContext) -> str:
    desc = clean_product_summary(ctx.project.get("summary") or "")
    if ctx.lang == "vi":
        fallback = f"{ctx.project_name} phục vụ các bên liên quan nêu trên. {desc}".strip()
    else:
        fallback = f"{ctx.project_name} serves the stakeholders listed above. {desc}".strip()
    return llm_narrative(
        ctx,
        "Write the System Overview: product purpose and goals, its users, and the major capabilities and "
        "external interfaces, based on the capabilities listed in the grounding.",
        project_grounding(ctx),
        fallback,
    )


def _csci_requirements(ctx: RenderContext) -> str:
    """The 18 numbered CSCI requirement subsections (§3.1–3.18), empty ones kept as not applicable."""
    return render_subsections(
        ctx,
        NASA_CSCI,
        nasa_subsection,
        prefix="3",
        special={"states_modes": states_modes_md, "precedence": criticality_md},
    )


def _traceability(ctx: RenderContext) -> str:
    note = (
        "Truy vết hai chiều giữa yêu cầu và bằng chứng cuộc họp (nguồn) cùng các nút tri thức."
        if ctx.lang == "vi"
        else "Bidirectional traceability between each requirement, its meeting evidence (source) and the "
        "knowledge-graph nodes it was derived from."
    )
    return f"{note}\n\n{rtm_table(ctx)}"


def _partitioning(ctx: RenderContext) -> str:
    """Requirements partitioning for phased/incremental delivery, grouped by priority."""
    lb = labels(ctx.lang)
    groups: dict[str, List[str]] = {}
    for r in ctx.requirements:
        groups.setdefault(r.get("priority", "unknown"), []).append(r.get("req_id", "?"))
    rows = [
        f"- **{title}:** " + ", ".join(f"[{i}]" for i in groups[level])
        for level, title in _INCREMENTS.get(ctx.lang, _INCREMENTS["en"])
        if groups.get(level)
    ]
    return "\n".join(rows) if rows else lb["notApplicable"]


def _rationale(ctx: RenderContext) -> str:
    """Supporting rationale for the requirements that carry one."""
    lb = labels(ctx.lang)
    rows = [
        f"- **[{r['req_id']}]** {truncate(r['rationale'], 240)}"
        for r in ctx.requirements
        if r.get("rationale")
    ]
    return "\n".join(rows) if rows else lb["notApplicable"]


class NasaTemplate(SrsTemplate):
    """NASA SWEHB 5.09 / NPR 7150.2D (SWE-109) SRS layout."""

    key = "nasa"
    title = "Software Requirements Specification (NASA SWEHB 5.09)"

    def sections(self) -> List[Section]:
        return [
            Section("1. Introduction", _introduction),
            Section("2. System Overview", _system_overview),
            Section("3. CSCI Requirements", _csci_requirements),
            Section("4. Qualification Provisions", verification_matrix),
            Section("5. Requirements Traceability", _traceability),
            Section("6. Requirements Partitioning for Delivery", _partitioning),
            Section("7. Supporting Requirements Rationale", _rationale),
            Section("8. Notes: Open Work Items", open_items_md),
        ]
