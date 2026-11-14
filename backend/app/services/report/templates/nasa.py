"""NASA SRS template (SWEHB 5.09, NPR 7150.2D SWE-109) with the MIL-STD-498 CSCI layout, each chapter written by the agent."""

from __future__ import annotations

from typing import List

from app.services.report.templates.base import Section, SrsTemplate, agent_chapter


class NasaTemplate(SrsTemplate):
    """NASA SWEHB 5.09 / NPR 7150.2D (SWE-109) SRS layout."""

    key = "nasa"
    title = "Software Requirements Specification (NASA SWEHB 5.09)"
    vi_title = "Đặc tả yêu cầu phần mềm (NASA SWEHB 5.09)"

    def sections(self) -> List[Section]:
        return [
            Section("1. Introduction", agent_chapter(
                "NASA SRS §1 Introduction. Write ### 1.1 Identification and Purpose (the purpose of this document "
                "and the scope of the product), ### 1.2 Referenced Documents (the reference documents) and ### 1.3 "
                "Definitions (the product's domain terms from the glossary as '- **Term:** definition', each defined "
                "in one short sentence)."
            ), vi_title="1. Giới thiệu"),
            Section("2. System Overview", agent_chapter(
                "NASA SRS §2 System Overview: the product's purpose and goals, its users, its major capabilities "
                "and its external interfaces."
            ), vi_title="2. Tổng quan hệ thống"),
            Section("3. CSCI Requirements", agent_chapter(
                "NASA SRS §3 CSCI Requirements (MIL-STD-498). Write, in this order: ### 3.1 Required States and "
                "Modes, ### 3.2 CSCI Capability Requirements, ### 3.3 External Interface Requirements, ### 3.4 "
                "Internal Interface Requirements, ### 3.5 Internal Data Requirements, ### 3.6 Adaptation "
                "Requirements, ### 3.7 Safety Requirements, ### 3.8 Security and Privacy Requirements, ### 3.9 CSCI "
                "Environment Requirements, ### 3.10 Computer Resource Requirements, ### 3.11 Software Quality "
                "Factors, ### 3.12 Design and Implementation Constraints, ### 3.13 Personnel-Related Requirements, "
                "### 3.14 Training-Related Requirements, ### 3.15 Logistics-Related Requirements, ### 3.16 Other "
                "Requirements, ### 3.17 Packaging Requirements and ### 3.18 Precedence and Criticality of "
                "Requirements. 3.1 describes the states and modes the requirements name; 3.18 ranks the "
                "requirements by priority. Under each other subsection, place the requirements whose kind and "
                "categories belong to it; a subsection no requirement belongs to says in one line that it does not "
                "apply to this release.",
                blocks=lambda ctx: ctx.requirements,
            ), vi_title="3. Yêu cầu CSCI"),
            Section("4. Qualification Provisions", agent_chapter(
                "NASA SRS §4 Qualification Provisions: the qualification methods (test, demonstration, inspection, "
                "analysis) and how they apply, then the verification matrix.",
                matrix=True,
            ), vi_title="4. Quy định thẩm định"),
            Section("5. Requirements Traceability", agent_chapter(
                "NASA SRS §5 Requirements Traceability: what is traced, then a traceability matrix giving each "
                "requirement its category, priority and verification method in words."
            ), vi_title="5. Truy vết yêu cầu"),
            Section("6. Requirements Partitioning for Delivery", agent_chapter(
                "NASA SRS §6 Requirements Partitioning for Delivery: split the requirements into delivery "
                "increments by priority (must-have first) and say what each increment delivers."
            ), vi_title="6. Phân chia yêu cầu theo giai đoạn bàn giao"),
            Section("7. Supporting Requirements Rationale", agent_chapter(
                "NASA SRS §7 Supporting Requirements Rationale: why the requirements are needed, from their "
                "rationale, citing each requirement it explains."
            ), vi_title="7. Cơ sở của các yêu cầu"),
            Section("8. Notes: Open Work Items", agent_chapter(
                "NASA SRS §8 Notes: Open Work Items. Each unresolved TBD / TBR item with its id, what is still "
                "undecided and the requirement it affects."
            ), vi_title="8. Ghi chú: Hạng mục công việc tồn đọng"),
        ]
