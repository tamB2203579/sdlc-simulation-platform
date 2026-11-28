"""Select the next turn from the current requirements and agenda."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from app.services.meeting.roles import holds_need
from app.services.meeting.srs import Phase, SrsAction
from app.services.meeting.transcript import RequirementThread


@dataclass(frozen=True)
class MeetingWork:
    reason: str
    phase: Phase
    actions: tuple[SrsAction, ...]
    post_id: int | None = None
    topic: str = ""
    revision: int = 0
    optional: bool = False

    @property
    def key(self) -> tuple[str, int | None, str, int]:
        return self.reason, self.post_id, self.topic, self.revision


# A failed assignment can be revisited in a later round, within the same version.
MAX_ASSIGNMENT_ATTEMPTS = 2


def turn_candidates(
    threads: Sequence[RequirementThread],
    uncovered: Sequence[str],
    considered: set[tuple[str, int | None, str, int]],
    agenda_turn_taken: bool,
    available_phases: set[Phase],
) -> list[MeetingWork]:
    """Prioritize blocking answers, ensure the agenda moves, then advance each requirement."""
    ordered = sorted(threads, key=lambda thread: (
        {"must": 0, "should": 1, "could": 2}.get(thread.priority, 1),
        not thread.replies,
        thread.replies[-1].rowid if thread.replies else thread.proposal.rowid,
        thread.post_id,
    ))
    answers: list[MeetingWork] = []
    next_steps: list[MeetingWork] = []
    for thread in ordered:
        questions = thread.pending_questions()
        if questions:
            answers.append(MeetingWork(
                "answer_question", Phase.CUSTOMER, (SrsAction.ELABORATE_DETAIL,),
                thread.post_id, revision=questions[-1].rowid,
            ))
            continue
        if thread.is_confirmed():
            continue
        revision = thread.replies[-1].rowid if thread.replies else thread.proposal.rowid
        if thread.is_specified():
            spec_index = thread.latest_spec_index()
            assert spec_index is not None
            next_steps.append(MeetingWork(
                "review_specification", Phase.CUSTOMER,
                (SrsAction.CONFIRM_SPEC, SrsAction.ELABORATE_DETAIL),
                thread.post_id, revision=thread.replies[spec_index].rowid,
            ))
            continue
        # The BA can ask one initial question, or raise one concrete expert challenge with the Customer.
        latest = thread.replies[-1] if thread.replies else None
        if latest is None or (latest.action == SrsAction.CHALLENGE_ASSUMPTION.value and not latest.unsupported):
            clarify = MeetingWork(
                "clarify_requirement", Phase.BA, (SrsAction.CLARIFY_QUESTION,),
                thread.post_id, revision=revision, optional=True,
            )
            if Phase.BA in available_phases and clarify.key not in considered:
                next_steps.append(clarify)
                continue
        need_revision = max(
            (reply.rowid for reply in thread.replies
             if reply.action == SrsAction.ELABORATE_DETAIL.value and holds_need(reply.role)),
            default=thread.proposal.rowid,
        )
        expert = MeetingWork(
            "assess_constraints", Phase.DOMAIN_EXPERT,
            (SrsAction.ASSERT_CONSTRAINT, SrsAction.CHALLENGE_ASSUMPTION, SrsAction.ELABORATE_DETAIL),
            thread.post_id, revision=need_revision, optional=True,
        )
        if Phase.DOMAIN_EXPERT in available_phases and expert.key not in considered:
            next_steps.append(expert)
            continue
        # Off-agenda proposals need an explicit response from the need holder before synthesis.
        if thread.outside_agenda_open():
            outside = MeetingWork(
                "validate_scope", Phase.BA, (SrsAction.CLARIFY_QUESTION,),
                thread.post_id, revision=revision,
            )
            next_steps.append(outside)
            continue
        next_steps.append(MeetingWork(
            "write_specification", Phase.BA, (SrsAction.SYNTHESIZE_SPEC,),
            thread.post_id, revision=revision,
        ))
    agenda_work = [
        MeetingWork("open_topic", Phase.CUSTOMER, (SrsAction.PROPOSE_REQUIREMENT,), topic=topic)
        for topic in (uncovered or (["other"] if not threads else []))
    ]
    if agenda_turn_taken:
        return [*answers, *next_steps, *agenda_work]
    return [*answers, *agenda_work, *next_steps]


def open_meeting_work(
    threads: Sequence[RequirementThread], uncovered: Sequence[str],
) -> list[dict]:
    """Outstanding decisions when discussion stops, including the original question text."""
    open_work: list[dict] = [{"reason": "uncovered_topic", "topic": topic} for topic in uncovered]
    if not threads and not uncovered:
        open_work.append({"reason": "no_requirements"})
    for thread in threads:
        questions = thread.pending_questions()
        if questions:
            open_work.extend(
                {"reason": "unanswered_question", "post_id": thread.post_id, "question": question.content}
                for question in questions
            )
        open_work.extend(
            {"reason": "unresolved_specification", "post_id": thread.post_id, "question": clause}
            for clause in thread.unresolved_spec_clauses()
        )
        if thread.needs_spec():
            open_work.append({"reason": "missing_specification", "post_id": thread.post_id})
        elif not thread.is_confirmed():
            open_work.append({"reason": "unconfirmed_specification", "post_id": thread.post_id})
    return open_work
