"""NASA SRS template, following the content of NASA-HDBK SWE-109 / NPR 7150.2D.

Six chapters: Introduction, System Overview, CSCI Requirements, Qualification Provisions,
Requirements Traceability (bidirectional, SWE-052), and an appendix of rationale + open work items.
Narrative chapters are grounded prose; requirement chapters are rendered deterministically with SHALL
statements, verification methods, criticality and traceability.
"""

from __future__ import annotations

from typing import List

from app.services.report.templates.base import (
    RenderContext,
    Section,
    SrsTemplate,
    by_kind,
    curated_glossary,
    llm_narrative,
    open_items_md,
    project_grounding,
    render_requirement_group,
    rtm_table,
    verification_matrix,
)


def _introduction(ctx: RenderContext) -> str:
    docs = ", ".join(ctx.project.get("source_documents") or []) or "N/A"
    fallback = (
        f"This Software Requirements Specification defines the requirements for {ctx.project_name}. "
        f"{ctx.project.get('summary') or ''}".strip()
    )
    prose = llm_narrative(
        ctx,
        "Write a concise Introduction (one short paragraph): the purpose of this SRS and the scope of "
        "the system. State what the system is for; do not restate the brief verbatim or list every term.",
        project_grounding(ctx),
        fallback,
    )
    out = [prose, "", f"**Reference documents:** {docs}"]
    gloss = curated_glossary(ctx.project)
    if gloss:
        out += ["", "### Definitions & Key Terms", *gloss]
    return "\n".join(out)


def _system_overview(ctx: RenderContext) -> str:
    fallback = (
        f"{ctx.project_name} supports the stakeholders listed below. "
        "Major components and interfaces are derived from the requirements that follow."
    )
    return llm_narrative(
        ctx,
        "Write the System Overview: product purpose and goals, background (users, assumptions, "
        "constraints, dependencies), and the major components and their interfaces.",
        project_grounding(ctx),
        fallback,
    )


def _csci_requirements(ctx: RenderContext) -> str:
    blocks = [
        "### Functional Requirements",
        render_requirement_group(by_kind(ctx.requirements, "functional")),
        "### External & Internal Interface Requirements",
        render_requirement_group(by_kind(ctx.requirements, "interface")),
        "### Internal Data Requirements",
        render_requirement_group(by_kind(ctx.requirements, "data")),
        "### Performance, Safety, Security & Quality Requirements",
        render_requirement_group(by_kind(ctx.requirements, "quality")),
        "### Design & Implementation Constraints",
        render_requirement_group(by_kind(ctx.requirements, "constraint")),
    ]
    return "\n\n".join(blocks)


class NasaTemplate(SrsTemplate):
    """NASA SWE-109 SRS layout."""

    key = "nasa"
    title = "Software Requirements Specification (NASA SWE-109)"

    def sections(self) -> List[Section]:
        return [
            Section("1. Introduction", _introduction),
            Section("2. System Overview", _system_overview),
            Section("3. CSCI Requirements", _csci_requirements),
            Section("4. Qualification Provisions", verification_matrix),
            Section("5. Requirements Traceability", rtm_table),
            Section("6. Appendix: Open Work Items", open_items_md),
        ]
