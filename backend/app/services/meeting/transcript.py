"""Read meeting utterances from the OASIS SQLite database and derive meeting state."""

from __future__ import annotations

from contextlib import closing
from dataclasses import asdict, dataclass, field
import json
import os
import sqlite3
from typing import Any, Dict, Iterable, List, Optional

from app.services.meeting.srs import SRS_ACTION_VALUES, SrsAction

_ACTION_PLACEHOLDERS = ", ".join("?" for _ in SRS_ACTION_VALUES)

# trace rows of meeting actions, with the speaker (user) and the requirement (post) they refer to.
_UTTERANCE_QUERY = f"""
SELECT t.rowid, t.user_id, u.name, u.user_name, t.action, t.info, p.content
FROM trace t
LEFT JOIN user u ON u.user_id = t.user_id
LEFT JOIN post p ON p.post_id = json_extract(t.info, '$.post_id')
WHERE t.rowid > ? AND t.rowid <= ? AND t.action IN ({_ACTION_PLACEHOLDERS})
ORDER BY t.rowid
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


def fetch_utterances(db_path: str, after_rowid: int = 0, until_rowid: Optional[int] = None) -> List[Utterance]:
    """Meeting utterances with trace rowid in (after_rowid, until_rowid], oldest first."""
    if not os.path.exists(db_path):
        return []
    upper = until_rowid if until_rowid is not None else 2**62
    with closing(_connect(db_path)) as conn:
        rows = conn.execute(_UTTERANCE_QUERY, (after_rowid, upper, *SRS_ACTION_VALUES)).fetchall()

    utterances: List[Utterance] = []
    for rowid, user_id, name, user_name, action, info_text, post_content in rows:
        try:
            info = json.loads(info_text or "{}")
        except json.JSONDecodeError:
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
        ))
    return utterances


@dataclass
class RequirementThread:
    """A requirement post and the utterances that answer it."""

    post_id: int
    proposal: Utterance
    replies: List[Utterance] = field(default_factory=list)

    def latest_spec_index(self) -> Optional[int]:
        """Index in replies of the latest synthesize_spec, if any."""
        for index in range(len(self.replies) - 1, -1, -1):
            if self.replies[index].action == SrsAction.SYNTHESIZE_SPEC.value:
                return index
        return None

    def is_specified(self) -> bool:
        """True when the thread has a specification and nothing has been said after the latest one."""
        spec_index = self.latest_spec_index()
        return spec_index is not None and spec_index == len(self.replies) - 1

    def needs_spec(self) -> bool:
        """True when there is no specification yet, or the discussion went on after the latest one."""
        return not self.is_specified()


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


def render_meeting_state(utterances: Iterable[Utterance], max_chars: int = 12000) -> str:
    """Requirement threads as plain text for an agent prompt, keeping the newest text when trimmed."""
    blocks: List[str] = []
    for thread in build_threads(utterances):
        lines = [f"Requirement #{thread.post_id} by {thread.proposal.speaker} ({thread.proposal.role}): {thread.proposal.content}"]
        lines.extend(f"  - {reply.to_line()}" for reply in thread.replies)
        blocks.append("\n".join(lines))
    text = "\n\n".join(blocks) or "No requirements have been raised yet."
    if len(text) > max_chars:
        text = "... [earlier discussion omitted]\n" + text[-max_chars:]
    return text


@dataclass(frozen=True)
class SpecCoverage:
    """How many requirement threads have an up-to-date specification."""

    requirements: int
    specified: int


def spec_coverage(utterances: Iterable[Utterance]) -> SpecCoverage:
    """Requirement threads raised so far and how many of them end with a specification."""
    threads = build_threads(utterances)
    return SpecCoverage(requirements=len(threads), specified=sum(1 for thread in threads if thread.is_specified()))
