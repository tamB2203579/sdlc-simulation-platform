"""Evidence and unresolved decisions shared by normalization and transcript replay."""

from collections import Counter
import re
from typing import Any, Iterable

from app.services.meeting.srs import SrsAction
from app.services.meeting.transcript import RequirementThread, Utterance, build_threads, fetch_utterances
from app.services.requirements.model import CanonicalItem, OpenItem, RequirementSet, SCHEMA_VERSION

DECISION_RULE = "item-evidence-v2"
_MARKER = re.compile(r"\[\s*(TBD|TBR)(?:\s+[^\]]*)?\]", re.IGNORECASE)
_SENTENCE = re.compile(r"\n+|(?<=[.!?])\s+")
_NEGATIVE = re.compile(
    r"\b(?:not confirm(?:ing|ed)?|not decided|still open|(?:cannot|can't|do not|don't) (?:agree|confirm|approve)|"
    r"disagree|unresolved|chưa chốt|chưa xác nhận|không đồng ý|không xác nhận)\b", re.IGNORECASE,
)
_GENERIC_OPEN_PREFIX = re.compile(
    r"^(?:the\s+handling|handling|it\s+is|this\s+is|these\s+are|they\s+are|\[(?:tbd|tbr)\b)",
    re.IGNORECASE,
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


def _clean_sentence(text: str) -> str:
    return " ".join((text or "").split()).strip()


def _with_item_context(item: CanonicalItem, text: str) -> str:
    cleaned = _clean_sentence(text)
    if not cleaned:
        return ""
    title = _clean_sentence(item.title)
    if not title or title.casefold() in cleaned.casefold():
        return cleaned
    if _GENERIC_OPEN_PREFIX.match(cleaned) or len(cleaned.split()) < 5:
        separator = " — " if ":" in cleaned else ": "
        return f"{title}{separator}{cleaned}"
    return cleaned


def _norm_open_text(text: str) -> str:
    return _clean_sentence(text).casefold().rstrip(".?")


def _sentences_with_marker(turn: Utterance, thread_id: str) -> list[OpenItem]:
    items: list[OpenItem] = []
    for sentence in _SENTENCE.split(turn.content or ""):
        cleaned = _clean_sentence(sentence)
        if not cleaned:
            continue
        match = _MARKER.search(cleaned)
        if match:
            items.append(OpenItem("", match[1].upper(), cleaned, source_rowids=[turn.rowid], thread_id=thread_id))
    return items


def transcript_open_items(thread: RequirementThread) -> list[OpenItem]:
    """Extract full-sentence TBD/TBR items from the thread's latest spec, or else the latest marked active turn."""
    thread_id = f"T-{thread.post_id}"
    active = active_turns(thread)
    spec_turns = [turn for turn in active if turn.action == SrsAction.SYNTHESIZE_SPEC.value]
    spec_items = [issue for turn in spec_turns for issue in _sentences_with_marker(turn, thread_id)]
    if spec_items:
        return spec_items
    for turn in reversed(active):
        turn_items = _sentences_with_marker(turn, thread_id)
        if turn_items:
            return turn_items
    return []


def _format_acceptance_criterion(record: dict[str, Any]) -> str:
    parts = []
    for label, key in (("Given", "given"), ("When", "when"), ("Then", "then")):
        value = _clean_sentence(str(record.get(key) or ""))
        if not value:
            continue
        if value.casefold().startswith(f"{label.casefold()} "):
            parts.append(value)
        else:
            parts.append(f"{label} {value}")
    return "; ".join(parts)


def _item_fields(item: CanonicalItem) -> Iterable[tuple[str, list[int]]]:
    yield _with_item_context(item, item.statement), item.source_rowids
    for text in (*item.main_flow, *item.states_modes, *item.data_entities):
        yield _with_item_context(item, text), item.source_rowids
    for record in item.constraints:
        text = _clean_sentence(str(record.get("text") or ""))
        if text:
            yield _with_item_context(item, text), record.get("source_rowids") or item.source_rowids
    for record in item.exception_flows:
        cond = _clean_sentence(str(record.get("condition") or ""))
        beh = _clean_sentence(str(record.get("behaviour") or ""))
        combined = f"{cond}: {beh}" if cond and beh else (cond or beh)
        if combined:
            yield _with_item_context(item, combined), record.get("source_rowids") or item.source_rowids
    for record in item.acceptance_criteria:
        combined = _format_acceptance_criterion(record)
        if combined:
            yield _with_item_context(item, combined), record.get("source_rowids") or item.source_rowids
    for record in item.interfaces:
        name = _clean_sentence(str(record.get("name") or ""))
        purpose = _clean_sentence(str(record.get("purpose") or ""))
        combined = f"{name}: {purpose}" if name and purpose else (name or purpose)
        if combined:
            yield _with_item_context(item, combined), record.get("source_rowids") or item.source_rowids


def item_open_items(item: CanonicalItem) -> list[OpenItem]:
    return [OpenItem("", match[1].upper(), text, item.id, list(sources), item.thread_id)
            for text, sources in _item_fields(item) if text and (match := _MARKER.search(text))]


def finalize_decisions(req_set: RequirementSet, threads: list[RequirementThread], *, preserve_open_list: bool = False) -> None:
    """Apply evidence-backed confirmation and number the shared open-item list."""
    opened = list(req_set.open_items)
    individual = [issue for item in req_set.items for issue in item_open_items(item)]
    transcript_issues = [issue for thread in threads for issue in transcript_open_items(thread)]
    if not preserve_open_list:
        covered_items = {
            item_id for issue in opened for item_id in (issue.item_id, *issue.related_item_ids) if item_id
        }
        for issue in individual:
            if issue.item_id not in covered_items:
                opened.append(issue)
        covered_threads = {issue.thread_id for issue in opened if issue.thread_id}
        for issue in transcript_issues:
            if issue.thread_id not in covered_threads:
                opened.append(issue)
    unique: dict[tuple, OpenItem] = {}
    for issue in opened:
        issue.text = _clean_sentence(issue.text)
        if not issue.text:
            continue
        key = (issue.kind, issue.thread_id, _norm_open_text(issue.text))
        prior = unique.get(key)
        if prior is None:
            unique[key] = issue
            continue
        prior.source_rowids = sorted(set(prior.source_rowids) | set(issue.source_rowids))
        extra_ids = [item_id for item_id in (issue.item_id, *issue.related_item_ids) if item_id]
        for item_id in extra_ids:
            if not prior.item_id:
                prior.item_id = item_id
            elif item_id != prior.item_id and item_id not in prior.related_item_ids:
                prior.related_item_ids.append(item_id)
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
    unresolved_threads = {
        issue.thread_id for issue in (*req_set.open_items, *transcript_issues) if issue.thread_id
    }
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
