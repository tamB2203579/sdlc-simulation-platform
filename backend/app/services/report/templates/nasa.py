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
    clean_product_summary,
    curated_glossary,
    labels,
    llm_narrative,
    open_items_md,
    project_grounding,
    render_requirement_group,
    rtm_table,
    verification_matrix,
)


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
    g = labels(ctx.lang)["groups"]
    blocks: List[str] = []
    for kind in ("functional", "interface", "data", "quality", "constraint"):
        blocks.append(f"### {g[kind]}")
        blocks.append(render_requirement_group(by_kind(ctx.requirements, kind), lang=ctx.lang))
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
