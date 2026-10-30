"""IEEE SRS template, following the classic IEEE 830 / ISO-IEC-IEEE 29148 outline.

Introduction, Overall Description, Specific Requirements, Traceability, and an appendix of open items.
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
)


def _introduction(ctx: RenderContext) -> str:
    docs = ", ".join(ctx.project.get("source_documents") or []) or "N/A"
    desc = clean_product_summary(ctx.project.get("summary") or "")
    fallback = f"This document specifies the software requirements for {ctx.project_name}. {desc}".strip()
    prose = llm_narrative(
        ctx,
        "Write IEEE 830 Section 1 Introduction: purpose, scope and an overview of the product.",
        project_grounding(ctx),
        fallback,
    )
    return f"{prose}\n\n**{labels(ctx.lang)['refDocs']}:** {docs}"


def _overall_description(ctx: RenderContext) -> str:
    fallback = (
        f"{ctx.project_name} serves the stakeholders listed in the project background. Its functions, "
        "user characteristics, constraints and assumptions derive from the requirements that follow."
    )
    return llm_narrative(
        ctx,
        "Write IEEE 830 Section 2 Overall Description: product perspective, product functions, user "
        "characteristics, constraints, and assumptions & dependencies.",
        project_grounding(ctx),
        fallback,
    )


def _specific_requirements(ctx: RenderContext) -> str:
    g = labels(ctx.lang)["groups"]
    blocks: List[str] = []
    for kind in ("interface", "functional", "data", "quality", "constraint"):
        blocks.append(f"### {g[kind]}")
        blocks.append(render_requirement_group(by_kind(ctx.requirements, kind), lang=ctx.lang))
    return "\n\n".join(blocks)


class IeeeTemplate(SrsTemplate):
    """IEEE 830 / 29148 SRS layout."""

    key = "ieee"
    title = "Software Requirements Specification (IEEE 830 / 29148)"

    def sections(self) -> List[Section]:
        return [
            Section("1. Introduction", _introduction),
            Section("2. Overall Description", _overall_description),
            Section("3. Specific Requirements", _specific_requirements),
            Section("4. Requirements Traceability", rtm_table),
            Section("5. Appendix: Open Items", open_items_md),
        ]
