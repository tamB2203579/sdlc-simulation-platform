"""IEEE SRS template (IEEE 830 / ISO-IEC-IEEE 29148): the chapters of the standard, each written by the agent."""

from __future__ import annotations

from typing import List

from app.services.report.templates.base import Section, SrsTemplate, agent_chapter


class IeeeTemplate(SrsTemplate):
    """IEEE 830 / ISO-IEC-IEEE 29148 SRS layout."""

    key = "ieee"
    title = "Software Requirements Specification (IEEE 830 / 29148)"
    vi_title = "Đặc tả yêu cầu phần mềm (IEEE 830 / 29148)"

    def sections(self) -> List[Section]:
        return [
            Section("1. Introduction", agent_chapter(
                "IEEE 830 §1 Introduction. Write ### 1.1 Purpose, ### 1.2 Scope, ### 1.3 Definitions, Acronyms "
                "and Abbreviations (the product's domain terms from the glossary as '- **Term:** definition', each "
                "defined in one short sentence), ### 1.4 References (the reference documents) and ### 1.5 Overview "
                "(how the rest of this specification is organised)."
            ), vi_title="1. Giới thiệu"),
            Section("2. Overall Description", agent_chapter(
                "IEEE 830 §2 Overall Description. Write ### 2.1 Product Perspective, ### 2.2 Product Functions, "
                "### 2.3 User Characteristics, ### 2.4 Constraints and ### 2.5 Assumptions and Dependencies."
            ), vi_title="2. Mô tả tổng quan"),
            Section("3. Specific Requirements", agent_chapter(
                "IEEE 830 §3 Specific Requirements. Write ### 3.1 External Interface Requirements, ### 3.2 "
                "Functional Requirements, ### 3.3 Performance Requirements, ### 3.4 Design Constraints, ### 3.5 "
                "Software System Attributes and ### 3.6 Data Requirements, in that order. Under each "
                "subsection, place the requirements whose kind and categories belong to it; a subsection no "
                "requirement belongs to says in one line that it does not apply to this release.",
                blocks=lambda ctx: ctx.requirements,
            ), vi_title="3. Yêu cầu cụ thể"),
            Section("4. Verification", agent_chapter(
                "IEEE 830 §4 Verification: how the requirements will be verified, then the verification matrix.",
                matrix=True,
            ), vi_title="4. Kiểm chứng"),
            Section("5. Requirements Traceability", agent_chapter(
                "IEEE 830 §5 Requirements Traceability: what is traced, then a traceability matrix giving each "
                "requirement its category, priority and verification method in words."
            ), vi_title="5. Truy vết yêu cầu"),
            Section("6. Appendix: Open Items", agent_chapter(
                "IEEE 830 Appendix: Open Items. Each unresolved TBD / TBR item with its id, what is still undecided "
                "and the requirement it affects."
            ), vi_title="6. Phụ lục: Hạng mục tồn đọng"),
        ]
