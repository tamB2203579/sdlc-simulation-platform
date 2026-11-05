"""IEEE SRS template, following the IEEE 830 / ISO-IEC-IEEE 29148 outline.

Introduction (purpose, scope, definitions), Overall Description, Specific Requirements with its
numbered subsections (external interfaces, functional, performance, design constraints, software
system attributes, data), Verification, Traceability and an appendix of open items. Mandated
subsections always appear, marked "not applicable" when the meeting produced no such requirement.
"""

from __future__ import annotations

from typing import List

from app.services.report.section_map import IEEE_SPECIFIC, ieee_subsection
from app.services.report.templates.base import (
    RenderContext,
    Section,
    SrsTemplate,
    clean_product_summary,
    curated_glossary,
    labels,
    llm_narrative,
    open_items_md,
    project_grounding,
    render_subsections,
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
        "Write IEEE 830 Section 1 Introduction: purpose, scope and an overview of the product.",
        project_grounding(ctx),
        fallback,
    )
    out = [prose, "", f"**{lb['refDocs']}:** {docs}"]
    gloss = curated_glossary(ctx.project)
    if gloss:
        out += ["", f"### {lb['definitions']}", *gloss]
    return "\n".join(out)


def _overall_description(ctx: RenderContext) -> str:
    if ctx.lang == "vi":
        fallback = (
            f"{ctx.project_name} phục vụ các bên liên quan nêu trong bối cảnh dự án. Chức năng, đặc điểm "
            "người dùng, ràng buộc và giả định bắt nguồn từ các yêu cầu bên dưới."
        )
    else:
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
    """The IEEE §3 Specific Requirements subsections (§3.1–3.6), empty ones kept as not applicable."""
    return render_subsections(ctx, IEEE_SPECIFIC, ieee_subsection, prefix="3")


class IeeeTemplate(SrsTemplate):
    """IEEE 830 / ISO-IEC-IEEE 29148 SRS layout."""

    key = "ieee"
    title = "Software Requirements Specification (IEEE 830 / 29148)"

    def sections(self) -> List[Section]:
        return [
            Section("1. Introduction", _introduction),
            Section("2. Overall Description", _overall_description),
            Section("3. Specific Requirements", _specific_requirements),
            Section("4. Verification", verification_matrix),
            Section("5. Requirements Traceability", rtm_table),
            Section("6. Appendix: Open Items", open_items_md),
        ]
