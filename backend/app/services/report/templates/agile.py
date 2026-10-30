"""Agile requirements template: a lightweight, user-story-oriented backlog.

Product Overview, User Stories (functional requirements as stories), Non-functional Requirements,
Acceptance & Definition of Done, and Backlog Traceability + open questions.
"""

from __future__ import annotations

from typing import List

from app.services.report.templates.base import (
    RenderContext,
    Section,
    SrsTemplate,
    by_kind,
    clean_product_summary,
    llm_narrative,
    open_items_md,
    project_grounding,
    render_requirement_group,
    rtm_table,
    verification_matrix,
)


def _product_overview(ctx: RenderContext) -> str:
    desc = clean_product_summary(ctx.project.get("summary") or "")
    fallback = f"{ctx.project_name}: {desc or 'product vision derived from the requirements below.'}"
    return llm_narrative(
        ctx,
        "Write a short Product Overview for an Agile backlog: the product vision and the stakeholders "
        "(personas) it serves.",
        project_grounding(ctx),
        fallback,
    )


def _user_stories(ctx: RenderContext) -> str:
    return render_requirement_group(by_kind(ctx.requirements, "functional"), story=True, lang=ctx.lang)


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
            Section("2. User Stories", _user_stories),
            Section("3. Non-functional Requirements", _non_functional),
            Section("4. Acceptance & Definition of Done", verification_matrix),
            Section("5. Backlog Traceability", rtm_table),
            Section("6. Open Questions", open_items_md),
        ]
