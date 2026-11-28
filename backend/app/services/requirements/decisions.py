"""Evidence and unresolved decisions shared by normalization and transcript replay."""

from collections import Counter
import re
from typing import Any, Iterable

from app.services.meeting.srs import SrsAction
from app.services.meeting.transcript import RequirementThread, Utterance, build_threads, fetch_utterances
from app.services.requirements.model import CanonicalItem, OpenItem, RequirementSet, SCHEMA_VERSION

DECISION_RULE = "item-evidence-v1"
_MARKER = re.compile(r"\[\s*(TBD|TBR)(?:\s+[^\]]*)?\]", re.IGNORECASE)
_CLAUSE = re.compile(r"\n+|(?<=[.!?])\s+(?=[A-ZÀ-Ỹ])|;\s+")
_NEGATIVE = re.compile(
    r"\b(?:not confirm(?:ing|ed)?|not decided|still open|(?:cannot|can't|do not|don't) (?:agree|confirm|approve)|"
    r"disagree|unresolved|chưa chốt|chưa xác nhận|không đồng ý|không xác nhận)\b", re.IGNORECASE,
)


def checked_evidence(raw: Any, utterances: dict[int, Utterance], *, confirmation: bool = False) -> dict | None:
    if not isinstance(raw, dict) or type(raw.get("rowid")) is not int or not isinstance(raw.get("quote"), str):
        return None
    turn = utterances.get(raw["rowid"])
    quote = raw["quote"].strip()
    if not turn or not quote or quote not in turn.content:
        return None
    if confirmation and (turn.action != SrsAction.CONFIRM_SPEC.value or _MARKER.search(quote) or _NEGATIVE.search(quote)):
        return None
    return {"rowid": turn.rowid, "quote": quote, "speaker": turn.speaker, "role": turn.role}


def active_turns(thread: RequirementThread) -> list[Utterance]:
    latest = thread.latest_spec_index()
    return [thread.proposal, *thread.replies] if latest is None else thread.replies[latest:]


def transcript_open_items(thread: RequirementThread) -> list[OpenItem]:
    return [OpenItem("", match[1].upper(), clause.strip(), source_rowids=[turn.rowid], thread_id=f"T-{thread.post_id}")
            for turn in active_turns(thread) for clause in _CLAUSE.split(turn.content)
            if (match := _MARKER.search(clause))]


def _item_fields(item: CanonicalItem) -> Iterable[tuple[str, list[int]]]:
    yield item.statement, item.source_rowids
    for text in (*item.main_flow, *item.states_modes, *item.data_entities):
        yield text, item.source_rowids
    for group in (item.constraints, item.acceptance_criteria, item.exception_flows, item.interfaces):
        for record in group:
            for key, text in record.items():
                if key != "source_rowids" and isinstance(text, str):
                    yield text, record.get("source_rowids") or item.source_rowids


def item_open_items(item: CanonicalItem) -> list[OpenItem]:
    return [OpenItem("", match[1].upper(), text, item.id, list(sources), item.thread_id)
            for text, sources in _item_fields(item) if (match := _MARKER.search(text))]


def finalize_decisions(req_set: RequirementSet, threads: list[RequirementThread], *, preserve_open_list: bool = False) -> None:
    """Apply evidence-backed confirmation and number the shared open-item list."""
    opened = list(req_set.open_items)
    individual = [issue for item in req_set.items for issue in item_open_items(item)]
    if not preserve_open_list:
        opened.extend(individual)
        for thread in threads:
            opened.extend(transcript_open_items(thread))
    unique: dict[tuple, OpenItem] = {}
    for issue in opened:
        key = (issue.kind, issue.thread_id, issue.item_id, " ".join(issue.text.casefold().split()).rstrip("."))
        prior = unique.setdefault(key, issue)
        prior.source_rowids = sorted(set(prior.source_rowids) | set(issue.source_rowids))
    req_set.open_items = list(unique.values())
    for i, issue in enumerate(req_set.open_items, 1):
        issue.id = f"OI-{i}"
    by_thread = {f"T-{thread.post_id}": thread for thread in threads}
    blocked = {item_id for issue in (*req_set.open_items, *individual)
               for item_id in (issue.item_id, *issue.related_item_ids) if item_id}
    for item in req_set.items:
        thread = by_thread.get(item.thread_id)
        if thread:
            if not item.priority_source_rowids and thread.proposal.priority in {"must", "should", "could"}:
                item.priority_source_rowids = [thread.proposal.rowid]
            last = {turn.rowid: turn for turn in active_turns(thread)} if thread.is_confirmed() else {}
            item.confirmation = checked_evidence(item.confirmation, last, confirmation=True)
        if item.id in blocked:
            item.status = "open"
        elif item.confirmation:
            item.status = "confirmed"
        elif item.status == "confirmed":
            item.status = "specified"

    items = {item.id: item for item in req_set.items}
    unresolved_threads = {issue.thread_id for issue in req_set.open_items}
    review_threads = set()
    for summary in req_set.threads:
        states = {items[key].status for key in summary.item_ids if key in items}
        if summary.thread_id in unresolved_threads or "open" in states:
            summary.status = "open"
        elif states == {"confirmed"}:
            summary.status = "confirmed"
        elif summary.status == "confirmed":
            summary.status = "specified"
        if summary.status != "confirmed":
            review_threads.add(summary.thread_id)
    req_set.schema_version = SCHEMA_VERSION
    req_set.stats.update(decision_rule=DECISION_RULE, by_status=dict(Counter(item.status for item in req_set.items)),
                         open_item_count=len(req_set.open_items), threads_pending_review=len(review_threads))


def requirements_with_decisions(saved: dict, transcript_path: str) -> RequirementSet:
    requirement_set = RequirementSet.from_dict(saved)
    if requirement_set.stats.get("decision_rule") != DECISION_RULE:
        finalize_decisions(requirement_set, build_threads(fetch_utterances(transcript_path)))
    return requirement_set
