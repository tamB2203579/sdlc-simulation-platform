"""Agile requirements template (Scrum Guide 2020): a user-story backlog by MoSCoW priority, each chapter written by the agent."""

from __future__ import annotations

from typing import List

from app.services.report.templates.base import Section, SrsTemplate, agent_chapter


class AgileTemplate(SrsTemplate):
    """Agile user-story backlog layout."""

    key = "agile"
    title = "Product Requirements (Agile Backlog)"
    vi_title = "Yêu cầu sản phẩm (Agile Backlog)"

    def sections(self) -> List[Section]:
        return [
            Section("1. Product Overview", agent_chapter(
                "Agile Product Overview: the product vision, the problem it solves and the users it serves."
            ), vi_title="1. Tổng quan sản phẩm"),
            Section("2. Product Backlog", agent_chapter(
                "Agile Product Backlog: the functional requirements as user stories, placed under ### Must-have, "
                "### Should-have, ### Could-have and ### Unprioritized by their priority, in that order, leaving out "
                "a group with no story.",
                blocks=lambda ctx: [r for r in ctx.requirements if r.get("kind") == "functional"],
                story=True,
            ), vi_title="2. Backlog sản phẩm"),
            Section("3. Non-functional Requirements", agent_chapter(
                "Agile Non-functional Requirements: the quality, constraint, interface and data requirements that "
                "apply across the whole backlog, placed in an order that reads well.",
                blocks=lambda ctx: [r for r in ctx.requirements if r.get("kind") != "functional"],
            ), vi_title="3. Yêu cầu phi chức năng"),
            Section("4. Definition of Done & Acceptance", agent_chapter(
                "Agile Definition of Done & Acceptance: the team's Definition of Done, then how each backlog item "
                "is accepted, as the verification matrix.",
                matrix=True,
            ), vi_title="4. Định nghĩa hoàn thành & tiêu chí chấp nhận"),
            Section("5. Backlog Traceability", agent_chapter(
                "Agile Backlog Traceability: what is traced, then a traceability matrix giving each backlog item its "
                "category, priority and verification method in words."
            ), vi_title="5. Truy vết backlog"),
            Section("6. Assumptions & Open Questions", agent_chapter(
                "Agile Assumptions & Open Questions: each unresolved item with its id, the open question or "
                "assumption and the backlog item it affects."
            ), vi_title="6. Giả định & câu hỏi mở"),
        ]
