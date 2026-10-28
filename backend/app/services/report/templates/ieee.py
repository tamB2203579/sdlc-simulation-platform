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
    llm_narrative,
    open_items_md,
    project_grounding,
    render_requirement_group,
    rtm_table,
)


def _introduction(ctx: RenderContext) -> str:
    docs = ", ".join(ctx.project.get("source_documents") or []) or "N/A"
    fallback = (
        f"This document specifies the software requirements for {ctx.project_name}. "
        f"{ctx.project.get('summary') or ''}".strip()
    )
    prose = llm_narrative(
        ctx,
        "Write IEEE 830 Section 1 Introduction: purpose, scope, definitions/acronyms, and an overview "
        "of the document.",
        project_grounding(ctx),
        fallback,
    )
    return f"{prose}\n\n**Reference documents:** {docs}"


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
    blocks = [
        "### External Interface Requirements",
        render_requirement_group(by_kind(ctx.requirements, "interface")),
        "### Functional Requirements",
        render_requirement_group(by_kind(ctx.requirements, "functional")),
        "### Data Requirements",
        render_requirement_group(by_kind(ctx.requirements, "data")),
        "### Performance & Quality Attributes",
        render_requirement_group(by_kind(ctx.requirements, "quality")),
        "### Design Constraints",
        render_requirement_group(by_kind(ctx.requirements, "constraint")),
    ]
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
