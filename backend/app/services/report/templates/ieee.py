"""IEEE SRS template (IEEE 830 / ISO-IEC-IEEE 29148); the agent writes every chapter, mandated subsections appear even when empty."""

from __future__ import annotations

from typing import List

from app.services.report.section_map import IEEE_SPECIFIC, ieee_subsection
from app.services.report.templates.base import (
    REQUIREMENT_RULES,
    RenderContext,
    Section,
    SrsTemplate,
    agent_chapter,
    blocks_check,
    introduction_data,
    introduction_md,
    open_items_chapter,
    render_subsections,
    requirements_data,
    rtm_chapter,
    verification_chapter,
)


def _overall_description_md(ctx: RenderContext) -> str:
    if ctx.lang == "vi":
        return (
            f"{ctx.project_name} phục vụ người dùng của sản phẩm. Chức năng, đặc điểm người dùng, ràng buộc "
            "và giả định được nêu trong các yêu cầu bên dưới."
        )
    return (
        f"{ctx.project_name} serves the users of the product. Its functions, user characteristics, "
        "constraints and assumptions are set out in the requirements that follow."
    )


def _specific_requirements_md(ctx: RenderContext) -> str:
    """The IEEE §3 Specific Requirements subsections (§3.1–3.6), empty ones kept as not applicable."""
    return render_subsections(ctx, IEEE_SPECIFIC, ieee_subsection, prefix="3")


_introduction = agent_chapter(
    "IEEE 830 §1 Introduction. Write ### 1.1 Purpose, ### 1.2 Scope, ### 1.3 Definitions, Acronyms and "
    "Abbreviations (the glossary terms as a list of '- **Term:** definition'), ### 1.4 References (the reference "
    "documents) and ### 1.5 Overview (how the rest of this specification is organised).",
    introduction_md,
    introduction_data,
)

_overall_description = agent_chapter(
    "IEEE 830 §2 Overall Description. Write ### 2.1 Product Perspective, ### 2.2 Product Functions, "
    "### 2.3 User Characteristics, ### 2.4 Constraints and ### 2.5 Assumptions and Dependencies.",
    _overall_description_md,
)

_specific_requirements = agent_chapter(
    "IEEE 830 §3 Specific Requirements. Write the listed subsections as numbered ### headings, in order. Under "
    "each, an optional one-sentence lead-in, then every requirement whose section it is, as a #### block in the "
    "given format. List the subsections without any requirement together in one final line as not applicable. "
    + REQUIREMENT_RULES,
    _specific_requirements_md,
    lambda ctx: requirements_data(ctx, ctx.requirements, schema=IEEE_SPECIFIC, classifier=ieee_subsection, prefix="3"),
    lambda ctx: blocks_check(ctx.requirements),
)


class IeeeTemplate(SrsTemplate):
    """IEEE 830 / ISO-IEC-IEEE 29148 SRS layout."""

    key = "ieee"
    title = "Software Requirements Specification (IEEE 830 / 29148)"
    vi_title = "Đặc tả yêu cầu phần mềm (IEEE 830 / 29148)"

    def sections(self) -> List[Section]:
        return [
            Section("1. Introduction", _introduction, vi_title="1. Giới thiệu"),
            Section("2. Overall Description", _overall_description, vi_title="2. Mô tả tổng quan"),
            Section("3. Specific Requirements", _specific_requirements, vi_title="3. Yêu cầu cụ thể"),
            Section("4. Verification", verification_chapter(
                "IEEE 830 §4 Verification: one sentence on how the requirements will be verified, then the "
                "verification matrix."), vi_title="4. Kiểm chứng"),
            Section("5. Requirements Traceability", rtm_chapter(
                "IEEE 830 §5 Requirements Traceability: one sentence on what is traced, then the traceability "
                "matrix."), vi_title="5. Truy vết yêu cầu"),
            Section("6. Appendix: Open Items", open_items_chapter(
                "IEEE 830 Appendix: Open Items. List each unresolved TBD / TBR item with its id, what is still "
                "undecided and the requirement it affects as [<id>]."), vi_title="6. Phụ lục: Hạng mục tồn đọng"),
        ]
