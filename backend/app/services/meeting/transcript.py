"""Read meeting utterances from the OASIS SQLite database and derive meeting state."""

from __future__ import annotations

from contextlib import closing
from dataclasses import asdict, dataclass, field
import json
import os
import re
import sqlite3
import unicodedata
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from app.services.meeting.roles import duty_holder, holds_need
from app.services.meeting.srs import SRS_ACTION_VALUES, SrsAction
from app.services.simulation_config_generator import normalize_role, role_group
from app.utils.language import rank_by_words


def normalized_statement(content: str) -> str:
    """Compare statements without lossy normalization of prices, symbols or other constraints."""
    return " ".join(unicodedata.normalize("NFKC", content).casefold().split())


_OPEN_MARKER = re.compile(r"\[\s*(?:TBD|TBR)\b[^\]]*\]", re.IGNORECASE)

MATERIAL_DISCUSSION = frozenset({
    SrsAction.ASSERT_CONSTRAINT.value, SrsAction.CHALLENGE_ASSUMPTION.value, SrsAction.ELABORATE_DETAIL.value,
})

_INFO_POST_ID = "CASE WHEN json_valid(t.info) THEN json_extract(t.info, '$.post_id') END"

# Trace rows of meeting actions with speaker and requirement; json_valid keeps one malformed row from failing the read.
_UTTERANCE_QUERY = f"""
SELECT t.rowid, t.user_id, u.name, u.user_name, t.action, t.info, p.content
FROM trace t
LEFT JOIN user u ON u.user_id = t.user_id
LEFT JOIN post p ON p.post_id = {_INFO_POST_ID}
WHERE t.rowid > ? AND t.rowid <= ? AND t.action IN ({{actions}}){{post_filter}}
ORDER BY t.rowid
LIMIT ?
"""


@dataclass(frozen=True)
class Utterance:
    """One meeting action: who said what, on which requirement."""

    rowid: int
    agent_id: int
    speaker: str
    role: str
    action: str
    content: str
    post_id: Optional[int] = None
    comment_id: Optional[int] = None
    post_content: str = ""
    evidence: str = ""
    evidence_verified: Optional[bool] = None  # None when the action needs no evidence
    agenda_topic: str = ""
    priority: str = ""
    spec_rowid: Optional[int] = None

    @property
    def unsupported(self) -> bool:
        """True when the statement's evidence is missing or was not found in what the speaker saw."""
        return self.evidence_verified is False

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a JSON-compatible dictionary."""
        return asdict(self)

    def to_line(self) -> str:
        """One-line transcript entry such as: Lan (BA) clarify_question on #2: question text."""
        target = f" on #{self.post_id}" if self.post_id is not None and self.action != SrsAction.PROPOSE_REQUIREMENT.value else ""
        flag = " [unsupported]" if self.unsupported else ""
        return f"{self.speaker} ({self.role}) {self.action}{target}{flag}: {self.content}"


def _connect(db_path: str) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)


def fetch_utterances(
    db_path: str,
    after_rowid: int = 0,
    until_rowid: Optional[int] = None,
    limit: Optional[int] = None,
    actions: Optional[Sequence[str]] = None,
    post_id: Optional[int] = None,
) -> List[Utterance]:
    """Meeting utterances with trace rowid in (after_rowid, until_rowid], oldest first, at most limit of them, optionally only these actions or one requirement."""
    if not os.path.exists(db_path):
        return []
    wanted = [action for action in SRS_ACTION_VALUES if not actions or action in actions]
    if not wanted:
        return []
    upper = until_rowid if until_rowid is not None else 2**62
    query = _UTTERANCE_QUERY.format(
        actions=", ".join("?" for _ in wanted),
        post_filter=f" AND {_INFO_POST_ID} = ?" if post_id is not None else "",
    )
    params = [after_rowid, upper, *wanted, *([post_id] if post_id is not None else []), -1 if limit is None else limit]
    with closing(_connect(db_path)) as conn:
        rows = conn.execute(query, params).fetchall()

    utterances: List[Utterance] = []
    for rowid, user_id, name, user_name, action, info_text, post_content in rows:
        try:
            info = json.loads(info_text or "{}")
        except (TypeError, ValueError):
            info = {}
        # JSON that parses but is not an object carries none of the fields a statement needs.
        if not isinstance(info, dict):
            info = {}
        verified = info.get("evidence_verified")
        utterances.append(Utterance(
            rowid=rowid,
            agent_id=user_id,
            speaker=name or f"Agent {user_id}",
            role=user_name or "",
            action=action,
            content=str(info.get("content") or ""),
            post_id=info.get("post_id"),
            comment_id=info.get("comment_id"),
            post_content=post_content or "",
            evidence=str(info.get("evidence") or ""),
            evidence_verified=bool(verified) if verified is not None else None,
            agenda_topic=str(info.get("agenda_topic") or ""),
            priority=str(info.get("priority") or ""),
            spec_rowid=info.get("spec_rowid"),
        ))
    return utterances


def lookup_utterances(
    db_path: str,
    *,
    roles: Optional[Sequence[str]] = None,
    actions: Optional[Sequence[str]] = None,
    post_id: Optional[int] = None,
    query: Optional[str] = None,
    after_rowid: int = 0,
    until_rowid: Optional[int] = None,
    limit: int = 50,
    offset: int = 0,
) -> Tuple[List[Utterance], int]:
    """Utterances matching the filters, oldest first (closest first when only query words match), plus the match count before the limit."""
    utterances = fetch_utterances(
        db_path, after_rowid=after_rowid, until_rowid=until_rowid, actions=actions, post_id=post_id
    )

    role_groups = {
        group
        for group in (role_group(normalize_role(role)) for role in roles or [])
        if group
    }
    needle = (query or "").strip().casefold()

    def text(utterance: Utterance) -> str:
        return " ".join((utterance.content, utterance.evidence, utterance.post_content, utterance.speaker))

    pool = [
        u for u in utterances
        if not role_groups or role_group(normalize_role(u.role)) in role_groups
    ]
    matched = [u for u in pool if needle in text(u).casefold()] if needle else pool
    if needle and not matched:
        # The exact phrase rarely appears in a multi-word query; then any of its words may match, closest first.
        matched = rank_by_words(needle, pool, text)

    return matched[offset : offset + limit], len(matched)


def uncovered_agenda(utterances: Iterable[Utterance], agenda: Sequence[str]) -> List[str]:
    """Agenda topics that no requirement proposal has covered yet, in agenda order."""
    covered = {
        u.agenda_topic
        for u in utterances
        if u.action == SrsAction.PROPOSE_REQUIREMENT.value and u.agenda_topic
    }
    return [topic for topic in agenda if topic and topic not in covered]


@dataclass
class RequirementThread:
    """A requirement post and the utterances that answer it."""

    post_id: int
    proposal: Utterance
    replies: List[Utterance] = field(default_factory=list)

    @property
    def priority(self) -> str:
        """Requirement priority stated by the proposer (must | should | could)."""
        return self.proposal.priority or "should"

    def latest_spec_index(self) -> Optional[int]:
        """Index in replies of the latest synthesize_spec, if any."""
        for index in range(len(self.replies) - 1, -1, -1):
            if self.replies[index].action == SrsAction.SYNTHESIZE_SPEC.value:
                return index
        return None

    def is_specified(self) -> bool:
        """True when the latest specification has no material changes after it."""
        spec_index = self.latest_spec_index()
        if spec_index is None:
            return False
        seen = {
            (reply.action, normalized_statement(reply.content))
            for reply in self.replies[:spec_index]
            if not reply.unsupported
        }
        for reply in self.replies[spec_index + 1:]:
            if reply.action in MATERIAL_DISCUSSION and not reply.unsupported:
                statement = (reply.action, normalized_statement(reply.content))
                if statement[1] and statement not in seen:
                    return False
        return True

    def is_confirmed(self) -> bool:
        """A confirmation applies to its specification version, with chronological fallback for older traces."""
        spec_index = self.latest_spec_index()
        if spec_index is None or not self.is_specified():
            return False
        spec_rowid = self.replies[spec_index].rowid
        return any(
            reply.action == SrsAction.CONFIRM_SPEC.value
            and reply.spec_rowid in (None, spec_rowid)
            for reply in self.replies[spec_index + 1:]
        )

    def needs_spec(self) -> bool:
        """True when there is no specification yet, or the discussion went on after the latest one."""
        return not self.is_specified()

    def unresolved_spec_clauses(self) -> List[str]:
        """Explicit unknowns in the current specification that still need a decision."""
        index = self.latest_spec_index()
        if index is None or not self.is_specified():
            return []
        return [
            clause.strip() for clause in re.split(r"(?<=[.!?])\s+|\n+", self.replies[index].content)
            if _OPEN_MARKER.search(clause)
        ]

    def pending_questions(self) -> List[Utterance]:
        """Clarifying questions asked after the need holder's last statement on this thread, oldest first."""
        last_answer_idx = -1
        for idx, reply in enumerate(self.replies):
            if holds_need(reply.role) and not reply.unsupported and not _OPEN_MARKER.search(reply.content):
                last_answer_idx = idx
        return [
            reply for reply in self.replies[last_answer_idx + 1 :]
            if reply.action == SrsAction.CLARIFY_QUESTION.value
        ]

    def needs_customer_reply(self) -> bool:
        """True when a clarifying question was asked after the Customer's last statement on this thread."""
        return bool(self.pending_questions())

    def ready_for_spec(self) -> bool:
        """True when the thread needs a specification and the Customer has just answered on it."""
        return self.needs_spec() and bool(self.replies) and holds_need(self.replies[-1].role)

    def outside_agenda_open(self) -> bool:
        """True for an off-agenda proposal the Customer has not yet defended after a question or challenge on it."""
        if self.proposal.agenda_topic != "other":
            return False
        probed = False
        for reply in self.replies:
            if reply.action in (SrsAction.CLARIFY_QUESTION.value, SrsAction.CHALLENGE_ASSUMPTION.value):
                probed = True
            elif probed and holds_need(reply.role):
                return False
        return True

    def awaiting_clarification(self) -> bool:
        """True when the latest reply on the thread is already an unanswered clarify_question."""
        return bool(self.replies) and self.replies[-1].action == SrsAction.CLARIFY_QUESTION.value


def build_threads(utterances: Iterable[Utterance]) -> List[RequirementThread]:
    """Group utterances into requirement threads in proposal order."""
    threads: Dict[int, RequirementThread] = {}
    for utterance in utterances:
        if utterance.post_id is None:
            continue
        if utterance.action == SrsAction.PROPOSE_REQUIREMENT.value:
            threads.setdefault(utterance.post_id, RequirementThread(utterance.post_id, utterance))
        elif utterance.post_id in threads:
            threads[utterance.post_id].replies.append(utterance)
    return list(threads.values())


def _thread_state(thread: RequirementThread) -> str:
    if thread.is_confirmed():
        return "confirmed"
    need_holder = duty_holder("holds_need")
    if thread.is_specified():
        return f"specification awaiting the {need_holder}'s confirmation"
    if thread.pending_questions():
        return f"question waiting for the {need_holder}"
    if thread.ready_for_spec():
        return f"the {need_holder} has answered; ready for a specification"
    if thread.latest_spec_index() is not None:
        return "specification outdated by later discussion"
    return "no specification yet"


def last_reply_post(threads: Iterable[RequirementThread], agent_id: int) -> Optional[int]:
    """The requirement this agent last replied to, specifications aside."""
    replies = [
        (reply.rowid, thread.post_id)
        for thread in threads
        for reply in thread.replies
        if reply.agent_id == agent_id and reply.action != SrsAction.SYNTHESIZE_SPEC.value
    ]
    return max(replies)[1] if replies else None


def render_board(
    threads: Sequence[RequirementThread], agent_id: Optional[int] = None, quiet_rounds: int = 0, uncovered: int = 0
) -> str:
    """Where each requirement stands, for agents to choose their own next move."""
    lines = [f"- #{thread.post_id}: {_thread_state(thread)} ({len(thread.replies)} replies)" for thread in threads]
    last = last_reply_post(threads, agent_id) if agent_id is not None else None
    if last is not None:
        lines.append(f"You last spoke on #{last}; only return to it with something new.")
    if quiet_rounds >= 2 and uncovered:
        lines.append(f"No new requirement for {quiet_rounds} rounds while {uncovered} agenda topics are uncovered.")
    return "\n".join(lines)


def render_meeting_state(utterances: Iterable[Utterance], max_chars: int = 80000) -> str:
    """Requirement threads as plain text for an agent prompt, keeping the newest text when trimmed."""
    blocks: List[str] = []
    for thread in build_threads(utterances):
        tag = " [outside agenda]" if thread.outside_agenda_open() else ""
        lines = [
            f"Requirement #{thread.post_id} by {thread.proposal.speaker} ({thread.proposal.role}){tag}: "
            f"{thread.proposal.content}"
        ]
        # Only older specifications are replaced; a spec is not trusted to sum up the discussion it answers.
        spec_index = thread.latest_spec_index()
        lines.extend(
            f"  - {reply.speaker} ({reply.role}) wrote an earlier specification, replaced by a later one"
            if reply.action == SrsAction.SYNTHESIZE_SPEC.value and index != spec_index
            else f"  - {reply.to_line()}"
            for index, reply in enumerate(thread.replies)
        )
        blocks.append("\n".join(lines))
    text = "\n\n".join(blocks) or "No requirements have been raised yet."
    if len(text) > max_chars:
        text = "... [earlier discussion omitted]\n" + text[-max_chars:]
    return text


@dataclass(frozen=True)
class SpecCoverage:
    """How many requirement threads have an up-to-date specification and how many are confirmed."""

    requirements: int
    specified: int
    confirmed: int = 0


def spec_coverage(utterances: Iterable[Utterance]) -> SpecCoverage:
    """Requirement threads raised so far, how many end with a specification, and how many are confirmed."""
    threads = build_threads(utterances)
    return SpecCoverage(
        requirements=len(threads),
        specified=sum(1 for thread in threads if thread.is_specified()),
        confirmed=sum(1 for thread in threads if thread.is_confirmed()),
    )
