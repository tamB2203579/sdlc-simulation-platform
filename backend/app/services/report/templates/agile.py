"""Agile requirements template: user stories grouped by MoSCoW with Given/When/Then acceptance (Scrum Guide 2020); the agent writes every chapter."""

from __future__ import annotations

from typing import Any, Dict, List

from app.services.report.templates.base import (
    REQUIREMENT_RULES,
    RenderContext,
    Section,
    SrsTemplate,
    agent_chapter,
    blocks_check,
    by_kind,
    clean_product_summary,
    labels,
    open_items_chapter,
    render_requirement_group,
    requirements_data,
    rtm_chapter,
    verification_chapter,
)

# MoSCoW backlog ordering: priority -> (English heading, Vietnamese heading).
_BACKLOG_ORDER = {
    "en": [
        ("must", "Must-have"),
        ("should", "Should-have"),
        ("could", "Could-have"),
        ("unknown", "Unprioritized"),
    ],
    "vi": [
        ("must", "Bắt buộc"),
        ("should", "Nên có"),
        ("could", "Có thể"),
        ("unknown", "Chưa xếp ưu tiên"),
    ],
}
# The same order as a subsection schema: (priority, English heading, Vietnamese heading).
_BACKLOG_SCHEMA = [(level, en, vi) for (level, en), (_, vi) in zip(_BACKLOG_ORDER["en"], _BACKLOG_ORDER["vi"])]


def _product_overview_md(ctx: RenderContext) -> str:
    desc = clean_product_summary(ctx.project.get("summary") or "")
    if ctx.lang == "vi":
        return f"{ctx.project_name}: {desc or 'tầm nhìn sản phẩm rút ra từ các yêu cầu bên dưới.'}"
    return f"{ctx.project_name}: {desc or 'product vision derived from the requirements below.'}"


def _priority(req: Dict[str, Any]) -> str:
    return req.get("priority") or "unknown"


def _stories(ctx: RenderContext) -> List[Dict[str, Any]]:
    return by_kind(ctx.requirements, "functional")


def _non_functional_reqs(ctx: RenderContext) -> List[Dict[str, Any]]:
    return [r for kind in ("quality", "constraint", "interface", "data") for r in by_kind(ctx.requirements, kind)]


def _product_backlog_md(ctx: RenderContext) -> str:
    """Functional requirements as user stories, grouped by MoSCoW priority so the backlog is ordered."""
    lb = labels(ctx.lang)
    stories = _stories(ctx)
    if not stories:
        return lb["noneCat"]
    blocks: List[str] = []
    for level, heading in _BACKLOG_ORDER.get(ctx.lang, _BACKLOG_ORDER["en"]):
        bucket = [s for s in stories if s.get("priority", "unknown") == level]
        if bucket:
            blocks.append(f"### {heading}")
            blocks.append(render_requirement_group(bucket, story=True, lang=ctx.lang))
    return "\n\n".join(blocks)


def _non_functional_md(ctx: RenderContext) -> str:
    return render_requirement_group(_non_functional_reqs(ctx), lang=ctx.lang)


_product_overview = agent_chapter(
    "Agile Product Overview: the product vision, the problem it solves and the users it serves, in a few short "
    "paragraphs.",
    _product_overview_md,
)

_product_backlog = agent_chapter(
    "Agile Product Backlog: every functional requirement as a user story, grouped under the listed MoSCoW "
    "priorities as ### headings in that order, skipping a priority with no story. Each story is a #### block in "
    "the given user-story format with its Given/When/Then acceptance criteria. " + REQUIREMENT_RULES,
    _product_backlog_md,
    lambda ctx: requirements_data(ctx, _stories(ctx), story=True, schema=_BACKLOG_SCHEMA, classifier=_priority),
    lambda ctx: blocks_check(_stories(ctx)),
)

_non_functional = agent_chapter(
    "Agile Non-functional Requirements: the quality, constraint, interface and data requirements that apply "
    "across the backlog, each as a #### block in the given format, with an optional short lead-in. "
    + REQUIREMENT_RULES,
    _non_functional_md,
    lambda ctx: requirements_data(ctx, _non_functional_reqs(ctx)),
    lambda ctx: blocks_check(_non_functional_reqs(ctx)),
)


class AgileTemplate(SrsTemplate):
    """Agile user-story backlog layout."""

    key = "agile"
    title = "Product Requirements (Agile Backlog)"
    vi_title = "Yêu cầu sản phẩm (Agile Backlog)"

    def sections(self) -> List[Section]:
        return [
            Section("1. Product Overview", _product_overview, vi_title="1. Tổng quan sản phẩm"),
            Section("2. Product Backlog", _product_backlog, vi_title="2. Backlog sản phẩm"),
            Section("3. Non-functional Requirements", _non_functional, vi_title="3. Yêu cầu phi chức năng"),
            Section("4. Definition of Done & Acceptance", verification_chapter(
                "Agile Definition of Done & Acceptance: the team's Definition of Done in a short list, then how "
                "each backlog item is accepted, as the verification matrix."),
                vi_title="4. Định nghĩa hoàn thành & tiêu chí chấp nhận"),
            Section("5. Backlog Traceability", rtm_chapter(
                "Agile Backlog Traceability: one sentence on what is traced, then the traceability matrix."),
                vi_title="5. Truy vết backlog"),
            Section("6. Assumptions & Open Questions", open_items_chapter(
                "Agile Assumptions & Open Questions: list each unresolved item with its id, the open question or "
                "assumption and the backlog item it affects as [<id>]."),
                vi_title="6. Giả định & câu hỏi mở"),
        ]
