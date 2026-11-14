"""NASA SRS template (SWEHB 5.09, NPR 7150.2D SWE-109) with MIL-STD-498 CSCI layout; the agent writes every chapter, mandated subsections always appear."""

from __future__ import annotations

from typing import List

from app.services.report.section_map import NASA_CSCI, nasa_subsection
from app.services.report.templates.base import (
    REQUIREMENT_RULES,
    RenderContext,
    Section,
    SrsTemplate,
    agent_chapter,
    blocks_check,
    clean_product_summary,
    criticality_md,
    introduction_data,
    introduction_md,
    labels,
    mentions_check,
    open_items_chapter,
    render_subsections,
    requirements_data,
    rtm_chapter,
    rtm_table,
    states_modes_md,
    truncate,
    verification_chapter,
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


def _system_overview_md(ctx: RenderContext) -> str:
    desc = clean_product_summary(ctx.project.get("summary") or "")
    if ctx.lang == "vi":
        return f"{ctx.project_name} phục vụ người dùng của sản phẩm. {desc}".strip()
    return f"{ctx.project_name} serves the users of the product. {desc}".strip()


def _csci_requirements_md(ctx: RenderContext) -> str:
    """The 18 numbered CSCI requirement subsections (§3.1–3.18), empty ones kept as not applicable."""
    return render_subsections(
        ctx,
        NASA_CSCI,
        nasa_subsection,
        prefix="3",
        special={"states_modes": states_modes_md, "precedence": criticality_md},
    )


def _traceability_md(ctx: RenderContext) -> str:
    note = (
        "Truy vết từng yêu cầu tới danh mục, mức ưu tiên và phương pháp kiểm chứng của nó."
        if ctx.lang == "vi"
        else "Traceability of each requirement to its category, priority and verification method."
    )
    return f"{note}\n\n{rtm_table(ctx)}"


def _partitioning_md(ctx: RenderContext) -> str:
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


def _partitioning_data(ctx: RenderContext) -> str:
    increments = "; ".join(f"{level} = {title}" for level, title in _INCREMENTS.get(ctx.lang, _INCREMENTS["en"]))
    rows = "\n".join(f"- [{r['req_id']}] {r.get('priority', 'unknown')}: {truncate(r.get('statement', ''), 120)}"
                     for r in ctx.requirements) or "(no requirements)"
    return f"Delivery increments by priority: {increments}\n\nRequirements:\n{rows}"


def _with_rationale(ctx: RenderContext) -> List[dict]:
    return [r for r in ctx.requirements if r.get("rationale")]


def _rationale_md(ctx: RenderContext) -> str:
    """Supporting rationale for the requirements that carry one."""
    rows = [f"- **[{r['req_id']}]** {truncate(r['rationale'], 240)}" for r in _with_rationale(ctx)]
    return "\n".join(rows) if rows else labels(ctx.lang)["notApplicable"]


def _rationale_data(ctx: RenderContext) -> str:
    rows = "\n".join(f"- [{r['req_id']}] {r.get('statement', '')} | rationale: {r['rationale']}"
                     for r in _with_rationale(ctx)) or "(no requirement carries a rationale: say so)"
    return f"Requirements with their rationale:\n{rows}"


_introduction = agent_chapter(
    "NASA SRS §1 Introduction. Write ### 1.1 Identification and Purpose (the purpose of this document and the "
    "scope of the product, in one short paragraph), ### 1.2 Referenced Documents (the reference documents) and "
    "### 1.3 Definitions (the glossary terms as a list of '- **Term:** definition').",
    introduction_md,
    introduction_data,
)

_system_overview = agent_chapter(
    "NASA SRS §2 System Overview: the product's purpose and goals, its users, its major capabilities and its "
    "external interfaces, based on the capabilities in the grounding.",
    _system_overview_md,
)

_csci_requirements = agent_chapter(
    "NASA SRS §3 CSCI Requirements (MIL-STD-498). Write all 18 listed subsections as numbered ### headings, in "
    "order. 3.1 lists the distinct states and modes the records name in states_modes. 3.18 groups the requirement "
    "ids, written as [<id>], by priority: must = critical, should = major, could = minor, unknown = TBD. Every other "
    "subsection has an optional one-sentence lead-in, then every requirement whose section it is, as a #### block "
    "in the given format; when it has none, write one line saying it is not applicable (TBD). " + REQUIREMENT_RULES,
    _csci_requirements_md,
    lambda ctx: requirements_data(ctx, ctx.requirements, schema=NASA_CSCI, classifier=nasa_subsection, prefix="3"),
    lambda ctx: blocks_check(ctx.requirements),
)

_partitioning = agent_chapter(
    "NASA SRS §6 Requirements Partitioning for Delivery: assign every requirement, as [<id>], to the delivery "
    "increment of its priority, one list per increment that has requirements, with one sentence on what each "
    "increment delivers.",
    _partitioning_md,
    _partitioning_data,
    lambda ctx: mentions_check([r["req_id"] for r in ctx.requirements]),
)

_rationale = agent_chapter(
    "NASA SRS §7 Supporting Requirements Rationale: for each requirement given, one list item starting with "
    "**[<id>]** that explains why it is needed, from its rationale.",
    _rationale_md,
    _rationale_data,
    lambda ctx: mentions_check([r["req_id"] for r in _with_rationale(ctx)]),
)


class NasaTemplate(SrsTemplate):
    """NASA SWEHB 5.09 / NPR 7150.2D (SWE-109) SRS layout."""

    key = "nasa"
    title = "Software Requirements Specification (NASA SWEHB 5.09)"
    vi_title = "Đặc tả yêu cầu phần mềm (NASA SWEHB 5.09)"

    def sections(self) -> List[Section]:
        return [
            Section("1. Introduction", _introduction, vi_title="1. Giới thiệu"),
            Section("2. System Overview", _system_overview, vi_title="2. Tổng quan hệ thống"),
            Section("3. CSCI Requirements", _csci_requirements, vi_title="3. Yêu cầu CSCI"),
            Section("4. Qualification Provisions", verification_chapter(
                "NASA SRS §4 Qualification Provisions: one sentence on the qualification methods (test, "
                "demonstration, inspection, analysis), then the verification matrix."),
                vi_title="4. Quy định thẩm định"),
            Section("5. Requirements Traceability", rtm_chapter(
                "NASA SRS §5 Requirements Traceability: one sentence on what is traced, then the traceability "
                "matrix.", _traceability_md), vi_title="5. Truy vết yêu cầu"),
            Section("6. Requirements Partitioning for Delivery", _partitioning,
                    vi_title="6. Phân chia yêu cầu theo giai đoạn bàn giao"),
            Section("7. Supporting Requirements Rationale", _rationale, vi_title="7. Cơ sở của các yêu cầu"),
            Section("8. Notes: Open Work Items", open_items_chapter(
                "NASA SRS §8 Notes: Open Work Items. List each unresolved TBD / TBR item with its id, what is "
                "still undecided and the requirement it affects as [<id>]."),
                vi_title="8. Ghi chú: Hạng mục công việc tồn đọng"),
        ]
