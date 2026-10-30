"""Normalize meeting threads into canonical, standard-neutral requirements."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from difflib import SequenceMatcher
from itertools import combinations
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from app.models.project_model import ProjectManager
from app.models.simulation_model import SimulationManager
from app.services.graph_search import hybrid_search
from app.services.meeting.roles import participant_name
from app.services.simulation_config_generator import agent_role
from app.services.meeting.transcript import RequirementThread, Utterance, build_threads, fetch_utterances
from app.services.requirements.model import (
    FIXED_CATEGORIES,
    VALID_KINDS,
    VALID_PRIORITIES,
    VALID_VERIFICATION_METHODS,
    CanonicalItem,
    OpenItem,
    ProjectMeta,
    RequirementSet,
    ThreadSummary,
    thread_normalizer_schema,
)
from app.utils.language import (
    LANGUAGE_NAMES,
    content_tokens,
    detect_document_language,
    detect_language,
    normalize_text,
    short_title,
)
from app.utils.llm_client import LLMClient
from app.utils.timestamps import utc_now_iso

logger = logging.getLogger(__name__)

# One thread can yield many atomic items with nested fields, so the default 4096-token budget truncates the JSON.
THREAD_NORMALIZER_MAX_TOKENS = 8192

# Only these kinds are deduplicated across threads; functional items keep their own thread even when similar.
DEDUP_KINDS = frozenset({"constraint", "quality"})
DEDUP_MAX_CANDIDATES = 40
# Reasoning models spend part of the budget before the (tiny) group list, so a 1024 cap truncates the JSON.
DEDUP_MAX_TOKENS = 4096

_STANDARD_PATTERNS = (
    ("pci-dss", re.compile(r"pci[\s-]*dss", re.IGNORECASE)),
    ("aes-256", re.compile(r"aes[\s-]*256", re.IGNORECASE)),
    ("gdpr", re.compile(r"\bgdpr\b", re.IGNORECASE)),
    ("iso-27001", re.compile(r"iso[\s/]*27001", re.IGNORECASE)),
    ("decree-13", re.compile(r"(nghị\s*định|nghi\s*dinh|decree)\s*13", re.IGNORECASE)),
)
# Explicit phrases: splitting a whitespace string turns "at rest" into the meaningless tokens
# "at" and "rest", which then match every statement and defeat scope comparison.
_SCOPE_TERMS = frozenset(
    {
        "offline", "ngoai tuyen", "at rest", "luu tru", "refund", "hoan tien", "owner",
        "chu san", "staff", "nhan vien", "mobile", "di dong", "web", "desktop", "local",
        "device", "thiet bi",
    }
)
_SCOPE_PHRASES = tuple(term for term in _SCOPE_TERMS if " " in term)
_SCOPE_WORDS = _SCOPE_TERMS - set(_SCOPE_PHRASES)
_NEGATION = re.compile(r"\b(?:khong|not|never|no)\b")
_NUMBERS = re.compile(r"\d+(?:[.,]\d+)?%?")
_LEADING_SUBJECT = re.compile(
    r"^(?:the\s+(?:system|application|app|platform)|hệ\s+thống|he\s+thong|ứng\s+dụng|ung\s+dung|"
    r"nền\s+tảng|nen\s+tang)\s+(?:shall|must|should|will|can|phải|phai|cần|can|sẽ|se)\s+",
    re.IGNORECASE,
)
_TITLE_TRAILING = re.compile(r"[\s.…:;,]+$")


def _thread_status(thread: RequirementThread) -> str:
    """Map thread state to confirmed | specified | open."""
    if thread.is_confirmed():
        return "confirmed"
    if thread.is_specified():
        return "specified"
    return "open"


def _latest_spec_or_proposal(thread: RequirementThread) -> Tuple[Utterance, Optional[int]]:
    """Return the latest synthesize_spec utterance and its rowid, or the opening proposal."""
    idx = thread.latest_spec_index()
    if idx is not None and 0 <= idx < len(thread.replies):
        spec = thread.replies[idx]
        return spec, spec.rowid
    return thread.proposal, None


def _clean_title(raw: Any, statement: str) -> str:
    """A short, clean heading: prefer the LLM title, fall back to the statement; never adds an ellipsis."""
    title = _TITLE_TRAILING.sub("", " ".join(str(raw or "").split()))
    if not title:
        return short_title(statement)
    if len(title) > 90 or len(title.split()) > 8:
        title = " ".join(title.split()[:8])
    return title


def _numbers(text: str) -> Tuple[str, ...]:
    return tuple(sorted(_NUMBERS.findall(text or "")))


def _standards(text: str) -> frozenset:
    # Regulations are often typed with a non-breaking hyphen (PCI‑DSS, AES‑256), so fold dashes first.
    folded = re.sub(r"[\u2010-\u2015\u2212]", "-", text or "")
    return frozenset(name for name, pattern in _STANDARD_PATTERNS if pattern.search(folded))


def _scope_terms(text: str) -> frozenset:
    """Restrictive scope markers ("offline", "at rest", "ngoài tuyến") a statement is limited to.

    Multi-word terms are matched against the normalized text: token-level comparison alone would drop
    "at rest" (two stopwords) and let a scoped requirement merge with a general one. A negated marker
    ("does not store", "không lưu trữ") says nothing about scope, so it is ignored.
    """
    normalized = normalize_text(text)
    tokens = set(normalized.split())
    terms = {word for word in _SCOPE_WORDS if word in tokens}
    for phrase in _SCOPE_PHRASES:
        start = normalized.find(phrase)
        while start != -1:
            if not _NEGATION.search(normalized[max(0, start - 20):start]):
                terms.add(phrase)
                break
            start = normalized.find(phrase, start + 1)
    return frozenset(terms)


def _norm_statement(text: str) -> str:
    """Statement form for lexical comparison: no subject/modal, deaccented, punctuation removed."""
    cleaned = _LEADING_SUBJECT.sub("", " ".join((text or "").split()))
    return normalize_text(cleaned)


def _lexical_similarity(left: str, right: str) -> Tuple[float, float]:
    """(Jaccard of content tokens, SequenceMatcher ratio) for two statements."""
    left_tokens, right_tokens = content_tokens(left), content_tokens(right)
    union = left_tokens | right_tokens
    jaccard = len(left_tokens & right_tokens) / len(union) if union else 0.0
    left_norm, right_norm = _norm_statement(left), _norm_statement(right)
    ratio = 0.0
    if left_norm and right_norm:
        shorter, longer = sorted((len(left_norm), len(right_norm)))
        if longer and shorter / longer > 0.6:
            ratio = SequenceMatcher(None, left_norm, right_norm).ratio()
    return jaccard, ratio


def _entity_matches_statement(entity: Dict[str, Any], statement: str) -> bool:
    """True when the graph entity names a concept the statement actually talks about."""
    name = str(entity.get("name") or "")
    summary = str(entity.get("summary") or "")
    statement_norm = normalize_text(statement)
    name_norm = normalize_text(name)
    if name_norm and name_norm in statement_norm:
        return True
    name_tokens = content_tokens(name)
    if name_tokens:
        return bool(name_tokens & content_tokens(statement))
    # Generic names ("System") only count when the summary clearly overlaps the statement.
    return len(content_tokens(summary) & content_tokens(statement)) >= 2


def _remap_ids(ids: List[str], remap: Dict[str, str]) -> List[str]:
    """Replace merged-away ids with their survivor, keeping order and dropping duplicates."""
    return list(dict.fromkeys(remap.get(item_id, item_id) for item_id in ids))


def _remap_open_items(items: List[OpenItem], remap: Dict[str, str]) -> List[OpenItem]:
    for item in items:
        if item.item_id:
            item.item_id = remap.get(item.item_id, item.item_id)
    return items


def _merge_nested(target: List[Dict[str, Any]], extra: List[Dict[str, Any]], key: Tuple[str, ...]) -> None:
    """Union nested records by their content key, merging their source rowids."""
    by_key = {tuple(str(entry.get(k, "")) for k in key): entry for entry in target}
    for entry in extra:
        entry_key = tuple(str(entry.get(k, "")) for k in key)
        existing = by_key.get(entry_key)
        if existing is None:
            by_key[entry_key] = dict(entry)
            target.append(by_key[entry_key])
        else:
            existing["source_rowids"] = sorted(set(existing.get("source_rowids") or []) | set(entry.get("source_rowids") or []))


def _merge_items(members: List[CanonicalItem], doc_language: str) -> CanonicalItem:
    """Merge duplicate canonical items into the earliest one, keeping the document-language wording."""
    survivor = members[0]
    display = next(
        (member for member in members if detect_language(member.statement) == doc_language),
        survivor,
    )
    survivor.statement = display.statement
    survivor.title = display.title or short_title(display.statement)

    priority_rank = {"must": 3, "should": 2, "could": 1, "unknown": 0}
    for other in members[1:]:
        survivor.source_rowids = sorted(set(survivor.source_rowids) | set(other.source_rowids))
        survivor.categories = list(dict.fromkeys([*survivor.categories, *other.categories]))
        survivor.actors = list(dict.fromkeys([*survivor.actors, *other.actors]))
        survivor.states_modes = list(dict.fromkeys([*survivor.states_modes, *other.states_modes]))
        survivor.main_flow = list(dict.fromkeys([*survivor.main_flow, *other.main_flow]))
        survivor.data_entities = list(dict.fromkeys([*survivor.data_entities, *other.data_entities]))
        survivor.graph_node_ids = list(dict.fromkeys([*survivor.graph_node_ids, *other.graph_node_ids]))
        survivor.related_thread_ids = list(
            dict.fromkeys(
                [
                    *survivor.related_thread_ids,
                    *other.related_thread_ids,
                    other.thread_id,
                ]
            )
        )
        _merge_nested(survivor.constraints, other.constraints, ("text",))
        _merge_nested(survivor.acceptance_criteria, other.acceptance_criteria, ("given", "when", "then"))
        _merge_nested(survivor.exception_flows, other.exception_flows, ("condition", "behaviour"))
        _merge_nested(survivor.interfaces, other.interfaces, ("name",))
        if priority_rank.get(other.priority, 0) > priority_rank.get(survivor.priority, 0):
            survivor.priority = other.priority
        if other.verification_method == "test":
            survivor.verification_method = "test"

    survivor.related_thread_ids = [tid for tid in survivor.related_thread_ids if tid != survivor.thread_id]
    if survivor.rationale == "":
        survivor.rationale = next((member.rationale for member in members if member.rationale), "")
    return survivor


def _valid_llm_group(indices: List[int], items: List[CanonicalItem]) -> bool:
    """Guardrail: an LLM group only merges same-kind statements with the same scope and standard."""
    if not 2 <= len(indices) <= 4:
        return False
    members = [items[index] for index in indices]
    kinds = {member.kind for member in members}
    if len(kinds) != 1 or next(iter(kinds)) not in DEDUP_KINDS:
        return False
    for left, right in combinations(members, 2):
        if _numbers(left.statement) != _numbers(right.statement):
            return False
        if _scope_terms(left.statement) != _scope_terms(right.statement):
            return False
        left_standards, right_standards = _standards(left.statement), _standards(right.statement)
        if left_standards and left_standards == right_standards:
            continue
        jaccard, _ = _lexical_similarity(left.statement, right.statement)
        if jaccard >= 0.45:
            continue
        return False
    return True


_DEDUP_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["groups"],
    "properties": {
        "groups": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["ids", "reason"],
                "properties": {
                    "ids": {"type": "array", "items": {"type": "integer"}},
                    "reason": {"type": "string"},
                },
            },
        }
    },
}


class _UnionFind:
    """Union-find that keeps the earliest index as the root, so the earliest item survives a merge."""

    def __init__(self, size: int) -> None:
        self._parent = list(range(size))

    def find(self, index: int) -> int:
        while self._parent[index] != index:
            self._parent[index] = self._parent[self._parent[index]]
            index = self._parent[index]
        return index

    def union(self, left: int, right: int) -> bool:
        root_left, root_right = self.find(left), self.find(right)
        if root_left == root_right:
            return False
        if root_left > root_right:
            root_left, root_right = root_right, root_left
        self._parent[root_right] = root_left
        return True


class RequirementNormalizer:
    """Normalizes unstructured meeting utterances into an atomic canonical requirement set."""

    def __init__(
        self,
        llm_client: Optional[LLMClient] = None,
        zep_client: Any = None,
        graph_id: Optional[str] = None,
        dedup_llm: bool = True,
    ) -> None:
        self.llm_client = llm_client or LLMClient()
        self.zep_client = zep_client
        self.graph_id = graph_id
        self.dedup_llm = dedup_llm

    def normalize(self, sim_id: str) -> RequirementSet:
        """Read meeting artifacts and project metadata, extract atomic canonical items, and link to graph."""
        state = SimulationManager.get_simulation(sim_id)
        project_id = state.project_id if state else ""
        graph_id = self.graph_id or (state.graph_id if state else None)
        project = ProjectManager.get_project(project_id) if project_id else None

        source_docs = [
            str(f.get("original_filename") or f.get("filename") or f.get("name") or "document")
            for f in (project.files if project else [])
        ]
        # The user's brief is the product description; the ontology analysis is a technical artifact and
        # must not be concatenated into prose that the report quotes back.
        brief = str(project.simulation_requirement or "").strip() if project else ""
        analysis = str(project.analysis_summary or "").strip()[:600] if project else ""
        project_summary = brief or analysis

        profiles = SimulationManager.get_agents(sim_id) or []
        stakeholders = [
            {
                "role": agent_role(p) or "Participant",
                "name": participant_name(p, idx),
                "description": str(p.get("bio") or p.get("persona") or "").strip(),
            }
            for idx, p in enumerate(profiles)
        ]

        sim_dir = SimulationManager.sim_dir(sim_id)
        db_path = f"{sim_dir}/meeting.db"
        utterances = fetch_utterances(db_path)
        threads = build_threads(utterances)

        req_set = RequirementSet(
            simulation_id=sim_id,
            project_id=project_id,
            generated_at=utc_now_iso(),
            model=getattr(self.llm_client, "model", "") or "default",
            project=ProjectMeta(
                summary=project_summary,
                stakeholders=stakeholders,
                source_documents=source_docs,
                glossary=[],
            ),
        )

        if not threads:
            req_set.stats = {
                "total_items": 0,
                "by_kind": {},
                "by_status": {},
                "dropped_fields": 0,
                "fallbacks": 0,
                "dedup_lexical_merged": 0,
                "dedup_llm_merged": 0,
                "dedup_llm_skipped": False,
                "language": detect_document_language(project_summary),
            }
            return req_set

        # Normalize threads in parallel
        thread_results: List[Tuple[ThreadSummary, List[CanonicalItem], List[OpenItem], Dict[str, int]]] = []
        max_workers = min(4, len(threads))
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_thread = {
                executor.submit(self._normalize_thread, thread): thread for thread in threads
            }
            for future in as_completed(future_to_thread):
                thread_results.append(future.result())

        # Sort results deterministically by post_id
        thread_results.sort(key=lambda item: item[0].post_id)

        all_items: List[CanonicalItem] = []
        all_open_items: List[OpenItem] = []
        all_threads: List[ThreadSummary] = []
        totals = {"dropped_fields": 0, "fallbacks": 0}

        for summary, items, open_items, stats in thread_results:
            all_threads.append(summary)
            all_items.extend(items)
            all_open_items.extend(open_items)
            for k in totals:
                totals[k] += stats.get(k, 0)

        # De-duplicate cross-thread restatements before graph linking, so merged items cost one search.
        doc_language = detect_document_language(project_summary, [item.statement for item in all_items])
        all_items, remap, dedup_stats = self._dedup(all_items, doc_language)
        totals.update(dedup_stats)
        if remap:
            all_open_items = _remap_open_items(all_open_items, remap)
            for summary in all_threads:
                summary.item_ids = _remap_ids(summary.item_ids, remap)

        # Graph node links and glossary, limited to entities the statement actually mentions.
        glossary_map: Dict[str, Dict[str, Any]] = {}
        if self.zep_client is not None and graph_id:
            for item in all_items:
                try:
                    result = hybrid_search(
                        self.zep_client,
                        graph_id,
                        item.statement,
                        edge_limit=0,
                        node_limit=3,
                        parallel=False,
                    )
                    matched = [e for e in result.entities if _entity_matches_statement(e, item.statement)][:3]
                    item.graph_node_ids = [e["uuid"] for e in matched if e.get("uuid")]
                    for e in matched:
                        uid = e.get("uuid")
                        if uid and uid not in glossary_map:
                            glossary_map[uid] = {
                                "uuid": uid,
                                "name": e.get("name", ""),
                                "summary": e.get("summary", ""),
                            }
                except Exception as exc:
                    logger.debug("Graph search failed for item %s: %s", item.id, exc)

        req_set.project.glossary = list(glossary_map.values())
        req_set.threads = all_threads
        req_set.items = all_items

        # Number open items deterministically: OI-1, OI-2, ...
        for idx, oi in enumerate(all_open_items, start=1):
            oi.id = f"OI-{idx}"
        req_set.open_items = all_open_items

        # Compile final statistics
        by_kind: Dict[str, int] = {}
        by_status: Dict[str, int] = {}
        for item in all_items:
            by_kind[item.kind] = by_kind.get(item.kind, 0) + 1
            by_status[item.status] = by_status.get(item.status, 0) + 1

        req_set.stats = {
            "total_items": len(all_items),
            "by_kind": by_kind,
            "by_status": by_status,
            "language": doc_language,
            **totals,
        }
        return req_set

    def _dedup(
        self, items: List[CanonicalItem], doc_language: str
    ) -> Tuple[List[CanonicalItem], Dict[str, str], Dict[str, Any]]:
        """Merge cross-thread restatements: a deterministic lexical pass, then one guarded LLM pass."""
        stats: Dict[str, Any] = {
            "dedup_lexical_merged": 0,
            "dedup_llm_merged": 0,
            "dedup_llm_skipped": False,
        }
        if len(items) < 2:
            return items, {}, stats

        union = _UnionFind(len(items))
        stats["dedup_lexical_merged"] = self._lexical_duplicates(items, union)
        if self.dedup_llm:
            stats["dedup_llm_merged"] = self._llm_duplicates(items, union, stats)

        groups: Dict[int, List[int]] = {}
        for index in range(len(items)):
            groups.setdefault(union.find(index), []).append(index)

        survivors: List[CanonicalItem] = []
        remap: Dict[str, str] = {}
        for root in sorted(groups):
            members = [items[index] for index in groups[root]]
            merged = members[0] if len(members) == 1 else _merge_items(members, doc_language)
            survivors.append(merged)
            for member in members:
                if member.id != merged.id:
                    remap[member.id] = merged.id
        return survivors, remap, stats

    def _lexical_duplicates(self, items: List[CanonicalItem], union: _UnionFind) -> int:
        """Union near-identical statements of the same kind and language."""
        merged = 0
        buckets: Dict[Tuple[str, str], List[int]] = {}
        for index, item in enumerate(items):
            buckets.setdefault((item.kind, detect_language(item.statement)), []).append(index)
        for indices in buckets.values():
            for left, right in combinations(indices, 2):
                if union.find(left) == union.find(right):
                    continue
                first, second = items[left], items[right]
                if _numbers(first.statement) != _numbers(second.statement):
                    continue
                if _scope_terms(first.statement) != _scope_terms(second.statement):
                    continue
                standards = _standards(first.statement)
                if standards != _standards(second.statement):
                    continue
                jaccard, ratio = _lexical_similarity(first.statement, second.statement)
                # Under one named regulation, a statement that repeats most of the other's vocabulary
                # is a restatement, even when its wording or measured detail differs.
                left_tokens, right_tokens = content_tokens(first.statement), content_tokens(second.statement)
                containment = (
                    len(left_tokens & right_tokens) / min(len(left_tokens), len(right_tokens))
                    if left_tokens and right_tokens
                    else 0.0
                )
                if ratio >= 0.92 or jaccard >= 0.86 or (standards and containment >= 0.7):
                    if union.union(left, right):
                        merged += 1
        return merged

    def _llm_duplicates(self, items: List[CanonicalItem], union: _UnionFind, stats: Dict[str, Any]) -> int:
        """One LLM call grouping cross-language duplicates among constraints and quality requirements."""
        candidates = [index for index, item in enumerate(items) if item.kind in DEDUP_KINDS][:DEDUP_MAX_CANDIDATES]
        if len(candidates) < 2:
            return 0

        listing = "\n".join(
            f"[{position}] ({items[index].kind}) {items[index].statement[:240]}"
            for position, index in enumerate(candidates)
        )
        system_prompt = (
            "You group requirement statements that impose the SAME obligation on the SAME scope.\n"
            "Merge only when two statements are translations, paraphrases or restatements of one obligation.\n"
            "Never merge when the data set, channel, mode, actor, condition or measured limit differs.\n"
            "For example 'all personal data' and 'offline booking records' are different scopes; "
            "'payment' and 'refund' are different obligations.\n"
            "Never merge a broad policy with a narrower rule. Use only the ids listed; omit groups of fewer than two."
        )
        try:
            result = self.llm_client.chat_json_with_retry(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"Statements:\n{listing}"},
                ],
                json_schema=_DEDUP_SCHEMA,
                schema_name="requirement_dedup",
                temperature=0.1,
                max_tokens=DEDUP_MAX_TOKENS,
            )
        except Exception as exc:
            logger.warning("Requirement dedup LLM call failed; keeping lexical merge only: %s", exc)
            stats["dedup_llm_skipped"] = True
            return 0

        merged = 0
        for group in result.get("groups") or []:
            if not isinstance(group, dict):
                continue
            raw_ids = [value for value in (group.get("ids") or []) if isinstance(value, int)]
            indices = [candidates[value] for value in raw_ids if 0 <= value < len(candidates)]
            indices = list(dict.fromkeys(indices))
            if not _valid_llm_group(indices, items):
                continue
            for index in indices[1:]:
                if union.union(indices[0], index):
                    merged += 1
        return merged

    def _normalize_thread(
        self, thread: RequirementThread
    ) -> Tuple[ThreadSummary, List[CanonicalItem], List[OpenItem], Dict[str, int]]:
        """Normalize one thread into atomic items with deterministic validation."""
        post_id = thread.post_id
        thread_status = _thread_status(thread)
        latest_utterance, spec_rowid = _latest_spec_or_proposal(thread)
        proposal_title = (thread.proposal.content[:60] + "...") if len(thread.proposal.content) > 60 else thread.proposal.content

        # A meeting recorded before priority was captured has none; items then stay "unknown" instead of inventing one.
        stated_priority = thread.proposal.priority if thread.proposal.priority in ("must", "should", "could") else ""
        thread_priority = stated_priority or "should"

        thread_utterances: List[Utterance] = [thread.proposal, *thread.replies]
        valid_rowids = {u.rowid for u in thread_utterances}
        thread_transcript = "\n".join(
            f"[#{u.rowid}] {u.speaker} ({u.role}) {u.action}: {u.content}"
            for u in thread_utterances
        )
        thread_language = detect_language(thread_transcript)

        stats = {"dropped_fields": 0, "fallbacks": 0}
        open_items: List[OpenItem] = []
        canonical_items: List[CanonicalItem] = []

        system_prompt = (
            "You are a requirements analyst normalizing an agreed requirements thread into atomic canonical items.\n"
            "Rules:\n"
            "1. Split the thread's specifications into single, verifiable statements.\n"
            "2. Ground every statement and detail strictly in what participants said in this thread. Never invent facts.\n"
            "3. Every statement, constraint, criterion, interface, and exception flow MUST cite the [#rowid] from this thread that supports it in source_rowids.\n"
            "4. Do not include figures, laws or business rules that are not in the thread text; write them as [TBD].\n"
            f"5. Write in {LANGUAGE_NAMES[thread_language]}.\n"
            "6. Do not split notifications into separate requirements: loading notices, error messages, timeout "
            "warnings, empty states and retry prompts belong in the acceptance_criteria or exception_flows of the "
            "feature that owns them.\n"
            "7. Write each statement as a bare predicate: no leading 'The system'/'Hệ thống', and no 'shall'/'phải' "
            "(the report adds the modal).\n"
            "8. The title is a 3-6 word noun phrase naming the capability, in the same language, with no id and no "
            "trailing punctuation.\n"
        )
        user_message = (
            f"Requirement Thread #{post_id}\n"
            f"Agenda Topic: {thread.proposal.agenda_topic or 'other'}\n"
            f"Stated Priority: {thread_priority}\n\n"
            f"Transcript:\n{thread_transcript}\n"
        )

        raw_items: List[Dict[str, Any]] = []
        is_fallback = False
        try:
            res = self.llm_client.chat_json_with_retry(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_message},
                ],
                json_schema=thread_normalizer_schema(),
                schema_name="thread_items",
                max_tokens=THREAD_NORMALIZER_MAX_TOKENS,
            )
            raw_items = list(res.get("items") or [])
            if not raw_items:
                is_fallback = True
        except Exception as exc:
            logger.warning("LLM normalization failed for thread #%s: %s", post_id, exc)
            is_fallback = True

        if is_fallback or not raw_items:
            # Deterministic fallback per plan: one functional item using latest spec (or proposal)
            stats["fallbacks"] += 1
            fallback_item = CanonicalItem(
                id=f"REQ-{post_id}.1",
                thread_id=f"T-{post_id}",
                status=thread_status,
                kind="functional",
                statement=latest_utterance.content,
                title=short_title(latest_utterance.content),
                categories=["operational_state"],
                rationale=thread.proposal.content if latest_utterance != thread.proposal else "",
                actors=[thread.proposal.speaker],
                priority=stated_priority or "unknown",
                source_rowids=[latest_utterance.rowid],
                verification_method="inspection",
            )
            canonical_items.append(fallback_item)
            summary = ThreadSummary(
                thread_id=f"T-{post_id}",
                post_id=post_id,
                title=proposal_title,
                agenda_topic=thread.proposal.agenda_topic or "other",
                priority=thread_priority,
                proposer=thread.proposal.speaker,
                status=thread_status,
                spec_rowid=spec_rowid,
                item_ids=[fallback_item.id],
                normalization="fallback",
            )
            return summary, canonical_items, open_items, stats

        # Deterministic validation and coercion
        item_counter = 0
        for raw in raw_items:
            statement = str(raw.get("statement") or "").strip()
            if not statement:
                continue

            raw_source_rowids = [r for r in (raw.get("source_rowids") or []) if isinstance(r, int)]
            valid_sources = [r for r in raw_source_rowids if r in valid_rowids]

            # If item has no valid rowid sources in this thread, drop it and record as TBD open item
            if not valid_sources:
                stats["dropped_fields"] += 1
                open_items.append(
                    OpenItem(
                        id="",
                        kind="TBD",
                        text=f"Item dropped for lacking grounded source rowids in thread #{post_id}: '{statement[:80]}'",
                        item_id=None,
                        source_rowids=raw_source_rowids,
                    )
                )
                continue

            item_counter += 1
            item_id = f"REQ-{post_id}.{item_counter}"

            # Validate nested fields with source_rowids
            constraints: List[Dict[str, Any]] = []
            for c in raw.get("constraints") or []:
                if not isinstance(c, dict):
                    continue
                c_sources = [r for r in (c.get("source_rowids") or []) if isinstance(r, int) and r in valid_rowids]
                c_text = str(c.get("text") or "").strip()
                if not c_sources:
                    stats["dropped_fields"] += 1
                    open_items.append(
                        OpenItem(
                            id="",
                            kind="TBD",
                            text=f"Constraint dropped for missing sources: '{c_text[:80]}'",
                            item_id=item_id,
                        )
                    )
                elif c_text:
                    constraints.append({"text": c_text, "source_rowids": c_sources})

            acceptance_criteria: List[Dict[str, Any]] = []
            for ac in raw.get("acceptance_criteria") or []:
                if not isinstance(ac, dict):
                    continue
                ac_sources = [r for r in (ac.get("source_rowids") or []) if isinstance(r, int) and r in valid_rowids]
                given = str(ac.get("given") or "").strip()
                when = str(ac.get("when") or "").strip()
                then = str(ac.get("then") or "").strip()
                if not ac_sources:
                    stats["dropped_fields"] += 1
                    open_items.append(
                        OpenItem(
                            id="",
                            kind="TBD",
                            text=f"Acceptance criterion dropped for missing sources: Given {given[:30]}",
                            item_id=item_id,
                        )
                    )
                elif given or when or then:
                    acceptance_criteria.append({
                        "given": given,
                        "when": when,
                        "then": then,
                        "source_rowids": ac_sources,
                    })

            exception_flows: List[Dict[str, Any]] = []
            for ef in raw.get("exception_flows") or []:
                if not isinstance(ef, dict):
                    continue
                ef_sources = [r for r in (ef.get("source_rowids") or []) if isinstance(r, int) and r in valid_rowids]
                cond = str(ef.get("condition") or "").strip()
                beh = str(ef.get("behaviour") or "").strip()
                if not ef_sources:
                    stats["dropped_fields"] += 1
                    open_items.append(
                        OpenItem(
                            id="",
                            kind="TBD",
                            text=f"Exception flow dropped for missing sources: '{cond[:60]} -> {beh[:60]}'",
                            item_id=item_id,
                        )
                    )
                elif cond or beh:
                    exception_flows.append({"condition": cond, "behaviour": beh, "source_rowids": ef_sources})

            interfaces: List[Dict[str, Any]] = []
            for iface in raw.get("interfaces") or []:
                if not isinstance(iface, dict):
                    continue
                if_sources = [r for r in (iface.get("source_rowids") or []) if isinstance(r, int) and r in valid_rowids]
                name = str(iface.get("name") or "").strip()
                purpose = str(iface.get("purpose") or "").strip()
                if not if_sources:
                    stats["dropped_fields"] += 1
                    open_items.append(
                        OpenItem(
                            id="",
                            kind="TBD",
                            text=f"Interface dropped for missing sources: '{name[:60]}'",
                            item_id=item_id,
                        )
                    )
                elif name:
                    interfaces.append({"name": name, "purpose": purpose, "source_rowids": if_sources})

            # Coerce enums
            kind = str(raw.get("kind") or "").lower().strip()
            if kind not in VALID_KINDS:
                kind = "functional"

            priority = str(raw.get("priority") or "").lower().strip()
            if priority not in VALID_PRIORITIES or priority == "unknown":
                priority = stated_priority or "unknown"

            verif = str(raw.get("verification_method") or "").lower().strip()
            if verif not in VALID_VERIFICATION_METHODS:
                verif = "test" if acceptance_criteria else "inspection"

            categories = [
                str(c).lower().strip()
                for c in (raw.get("categories") or [])
                if str(c).lower().strip() in FIXED_CATEGORIES
            ]

            item = CanonicalItem(
                id=item_id,
                thread_id=f"T-{post_id}",
                status=thread_status,
                kind=kind,
                statement=statement,
                title=_clean_title(raw.get("title"), statement),
                categories=categories,
                rationale=str(raw.get("rationale") or "").strip() or thread.proposal.content,
                actors=[str(a).strip() for a in (raw.get("actors") or []) if str(a).strip()],
                priority=priority,
                states_modes=[str(s).strip() for s in (raw.get("states_modes") or []) if str(s).strip()],
                main_flow=[str(step).strip() for step in (raw.get("main_flow") or []) if str(step).strip()],
                exception_flows=exception_flows,
                interfaces=interfaces,
                data_entities=[str(d).strip() for d in (raw.get("data_entities") or []) if str(d).strip()],
                constraints=constraints,
                acceptance_criteria=acceptance_criteria,
                verification_method=verif,
                source_rowids=valid_sources,
            )
            canonical_items.append(item)

        if not canonical_items:
            # If all items were invalid or dropped, trigger fallback to ensure thread is preserved
            stats["fallbacks"] += 1
            fallback_item = CanonicalItem(
                id=f"REQ-{post_id}.1",
                thread_id=f"T-{post_id}",
                status=thread_status,
                kind="functional",
                statement=latest_utterance.content,
                title=short_title(latest_utterance.content),
                categories=["operational_state"],
                rationale=thread.proposal.content if latest_utterance != thread.proposal else "",
                actors=[thread.proposal.speaker],
                priority=stated_priority or "unknown",
                source_rowids=[latest_utterance.rowid],
                verification_method="inspection",
            )
            canonical_items.append(fallback_item)
            summary = ThreadSummary(
                thread_id=f"T-{post_id}",
                post_id=post_id,
                title=proposal_title,
                agenda_topic=thread.proposal.agenda_topic or "other",
                priority=thread_priority,
                proposer=thread.proposal.speaker,
                status=thread_status,
                spec_rowid=spec_rowid,
                item_ids=[fallback_item.id],
                normalization="fallback",
            )
            return summary, canonical_items, open_items, stats

        summary = ThreadSummary(
            thread_id=f"T-{post_id}",
            post_id=post_id,
            title=proposal_title,
            agenda_topic=thread.proposal.agenda_topic or "other",
            priority=thread_priority,
            proposer=thread.proposal.speaker,
            status=thread_status,
            spec_rowid=spec_rowid,
            item_ids=[item.id for item in canonical_items],
            normalization="ok",
        )
        return summary, canonical_items, open_items, stats
