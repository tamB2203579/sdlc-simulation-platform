"""Agile requirements template: a lightweight, user-story-oriented backlog (Scrum Guide 2020).

Product Overview (vision + personas), a Product Backlog whose user stories are grouped by MoSCoW
priority, release-level Non-functional Requirements, Definition of Done & Acceptance, Backlog
Traceability, and Assumptions & Open Questions. Functional requirements render as
"As a / I want / so that" stories with their Given/When/Then acceptance criteria.
"""

from __future__ import annotations

from typing import List

from app.services.report.templates.base import (
    RenderContext,
    Section,
    SrsTemplate,
    by_kind,
    clean_product_summary,
    labels,
    llm_narrative,
    open_items_md,
    project_grounding,
    render_requirement_group,
    rtm_table,
    verification_matrix,
)

# MoSCoW backlog ordering: priority -> (English heading, Vietnamese heading).
_BACKLOG_ORDER = {
    "en": [
        ("must", "Must-have"),
        ("should", "Should-have"),
        ("could", "Could-have"),
        ("unknown", "Unprioritized"),
    ],
    "vi": [
        ("must", "Bắt buộc"),
        ("should", "Nên có"),
        ("could", "Có thể"),
        ("unknown", "Chưa xếp ưu tiên"),
    ],
}


def _product_overview(ctx: RenderContext) -> str:
    desc = clean_product_summary(ctx.project.get("summary") or "")
    if ctx.lang == "vi":
        fallback = f"{ctx.project_name}: {desc or 'tầm nhìn sản phẩm rút ra từ các yêu cầu bên dưới.'}"
    else:
        fallback = f"{ctx.project_name}: {desc or 'product vision derived from the requirements below.'}"
    return llm_narrative(
        ctx,
        "Write a short Product Overview for an Agile backlog: the product vision and the stakeholders "
        "(personas) it serves.",
        project_grounding(ctx),
        fallback,
    )


def _product_backlog(ctx: RenderContext) -> str:
    """Functional requirements as user stories, grouped by MoSCoW priority so the backlog is ordered."""
    lb = labels(ctx.lang)
    stories = by_kind(ctx.requirements, "functional")
    if not stories:
        return lb["noneCat"]
    blocks: List[str] = []
    for level, heading in _BACKLOG_ORDER.get(ctx.lang, _BACKLOG_ORDER["en"]):
        bucket = [s for s in stories if s.get("priority", "unknown") == level]
        if bucket:
            blocks.append(f"### {heading}")
            blocks.append(render_requirement_group(bucket, story=True, lang=ctx.lang))
    return "\n\n".join(blocks)


def _non_functional(ctx: RenderContext) -> str:
    nfr = (
        by_kind(ctx.requirements, "quality")
        + by_kind(ctx.requirements, "constraint")
        + by_kind(ctx.requirements, "interface")
        + by_kind(ctx.requirements, "data")
    )
    return render_requirement_group(nfr, lang=ctx.lang)


class AgileTemplate(SrsTemplate):
    """Agile user-story backlog layout."""

    key = "agile"
    title = "Product Requirements (Agile Backlog)"

    def sections(self) -> List[Section]:
        return [
            Section("1. Product Overview", _product_overview),
            Section("2. Product Backlog", _product_backlog),
            Section("3. Non-functional Requirements", _non_functional),
            Section("4. Definition of Done & Acceptance", verification_matrix),
            Section("5. Backlog Traceability", rtm_table),
            Section("6. Assumptions & Open Questions", open_items_md),
        ]
