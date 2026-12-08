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
from app.services.meeting.run_state import RunStore
from app.services.meeting.srs import ACTION_GUIDE
from app.services.simulation_config_generator import agent_role
from app.services.simulation_continuation import simulation_brief, simulation_graph_id
from app.services.meeting.transcript import RequirementThread, Utterance, build_threads, fetch_utterances
from app.services.requirements.decisions import checked_evidence, finalize_decisions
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
    detect_language,
    normalize_text,
    project_language,
    short_title,
)
from app.utils.llm_client import LLMClient
from app.utils.timestamps import utc_now_iso

logger = logging.getLogger(__name__)

# One thread can yield many atomic items with nested fields, so the default 4096-token budget truncates the JSON.
THREAD_NORMALIZER_MAX_TOKENS = 8192

# Graph links are one Zep search per item; a few at a time keeps long meetings quick without flooding Zep.
GRAPH_LINK_WORKERS = 4
# Zep candidates per requirement, and how many an LLM may confirm as what the requirement is about.
GRAPH_LINK_CANDIDATES = 8
MAX_GRAPH_LINKS = 5
# Requirements per confirmation call: enough to save calls, few enough to keep the answer short.
GRAPH_LINK_BATCH = 12
# Reasoning models think before the short answer; 2048 tokens truncated it in practice.
GRAPH_LINK_MAX_TOKENS = 8192
# Recorded in the set's stats; a saved set linked another way is relinked when an SRS is compiled.
GRAPH_LINK_METHOD = "llm-confirmed-v1"
# Recorded in the set's stats; a saved set written before this rule, with text in another language, is redone once.
LANGUAGE_RULE = "translate-all-v1"
# Recorded in the set's stats; bump it when the statement or rationale wording changes so saved sets are redone once.
WRITING_RULE = "predicate-statement-product-need-v3"

# Only these kinds are deduplicated across threads; functional items keep their own thread even when similar.
DEDUP_KINDS = frozenset({"constraint", "quality"})
DEDUP_MAX_CANDIDATES = 40
# Reasoning models spend part of the budget before the (tiny) group list, so a 1024 cap truncates the JSON.
DEDUP_MAX_TOKENS = 4096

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


def _trim_excerpt(text: str, limit: int = 120) -> str:
    """Trim a long excerpt on a word boundary so dropped-field notes never cut mid-word."""
    cleaned = " ".join((text or "").split())
    if len(cleaned) <= limit:
        return cleaned
    clipped = cleaned[:limit].rsplit(" ", 1)[0].rstrip(",;:")
    return f"{clipped or cleaned[:limit]}..."


def _numbers(text: str) -> Tuple[str, ...]:
    return tuple(sorted(_NUMBERS.findall(text or "")))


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


# Graph nodes that only name a requirement/thread/post; linking to them says nothing about the domain.
_REFERENCE_ENTITY = re.compile(
    r"^\s*(?:[A-Z]{2,5}(?:-[A-Z]+)?-\d+|(?:requirement|req|yêu\s*cầu|thread|post)\s*#?\s*\d+|#\d+|T-\d+)\s*$",
    re.IGNORECASE,
)


def _is_reference_entity(entity: Dict[str, Any]) -> bool:
    return bool(_REFERENCE_ENTITY.match(str(entity.get("name") or "")))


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
        item.related_item_ids = [key for key in _remap_ids(item.related_item_ids, remap) if key != item.item_id]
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
            survivor.priority_source_rowids = other.priority_source_rowids
        if survivor.scope == "unspecified" and other.scope_evidence:
            survivor.scope, survivor.scope_evidence = other.scope, other.scope_evidence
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
        # Translations share no tokens, so only same-language pairs must overlap lexically.
        if detect_language(left.statement) != detect_language(right.statement):
            continue
        jaccard, _ = _lexical_similarity(left.statement, right.statement)
        if jaccard < 0.45:
            return False
    return True


_LINK_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["links"],
    "properties": {
        "links": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["requirement", "entities"],
                "properties": {
                    "requirement": {"type": "integer"},
                    "entities": {"type": "array", "items": {"type": "integer"}},
                },
            },
        }
    },
}

_LINK_SYSTEM_PROMPT = (
    "You link software requirements to entities of the project's knowledge graph.\n"
    "For each requirement, choose the candidate entities the requirement is actually about: the actors, "
    "data, rules, systems, places or features it names or directly concerns. Names and requirements may be "
    "in different languages; a translation or synonym counts as a match.\n"
    "Do not choose an entity only because it belongs to the same domain or appears near the topic.\n"
    f"Choose at most {MAX_GRAPH_LINKS} per requirement, most relevant first, using only the listed numbers; "
    "give an empty list when no candidate fits."
)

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


def _list_field(data: Dict[str, Any], key: str) -> List[Any]:
    """A list field of an LLM object; anything else counts as empty, since not every provider enforces the schema."""
    value = data.get(key)
    return value if isinstance(value, list) else []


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
        project = ProjectManager.get_project(project_id) if project_id else None
        graph_id = self.graph_id or simulation_graph_id(state, project)

        source_docs = [
            str(f.get("original_filename") or f.get("filename") or f.get("name") or "document")
            for f in (project.files if project else [])
        ]
        # The brief is the product description; the ontology analysis must not leak into quoted prose.
        brief = simulation_brief(state, project)
        analysis = str(project.analysis_summary or "").strip()[:600] if project else ""
        project_summary = brief or analysis
        # Every requirement is written in the project's language, whatever language a thread drifted into.
        language = project_language((ProjectManager.get_extracted_text(project_id) if project_id else "") or "", brief)

        profiles = SimulationManager.get_agents(sim_id) or []
        stakeholders = [
            {
                "role": agent_role(p) or "Participant",
                "name": participant_name(p, idx),
                "description": str(p.get("bio") or p.get("persona") or "").strip(),
            }
            for idx, p in enumerate(profiles)
        ]

        utterances = fetch_utterances(RunStore(SimulationManager.sim_dir(sim_id)).db_path)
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
                "language": language,
                "language_rule": LANGUAGE_RULE,
                "writing_rule": WRITING_RULE,
            }
            return req_set

        thread_results: List[Tuple[ThreadSummary, List[CanonicalItem], List[OpenItem], Dict[str, int]]] = []
        max_workers = min(4, len(threads))
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_thread = {
                executor.submit(self._normalize_thread, thread, language): thread for thread in threads
            }
            for future in as_completed(future_to_thread):
                thread_results.append(future.result())

        if all(result[3].get("llm_errors", 0) for result in thread_results):
            raise RuntimeError("Cannot normalize requirements: all LLM calls failed.")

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
        doc_language = language
        all_items, remap, dedup_stats = self._dedup(all_items, doc_language)
        totals.update(dedup_stats)
        if remap:
            all_open_items = _remap_open_items(all_open_items, remap)
            for summary in all_threads:
                summary.item_ids = _remap_ids(summary.item_ids, remap)

        # Graph node links and glossary, limited to entities the statement is actually about.
        glossary_map = self._link_to_graph(all_items, graph_id, totals)
        req_set.project.glossary = list(glossary_map.values())
        req_set.threads = all_threads
        req_set.items = all_items

        req_set.open_items = all_open_items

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
            "language_rule": LANGUAGE_RULE,
            "writing_rule": WRITING_RULE,
            **totals,
        }
        finalize_decisions(req_set, threads)
        return req_set

    def relink(self, req_set: RequirementSet, graph_id: Optional[str]) -> RequirementSet:
        """Redo only the graph links and glossary of a saved set: ids, statements and threads stay as they are."""
        totals: Dict[str, Any] = {}
        req_set.project.glossary = list(self._link_to_graph(req_set.items, graph_id, totals).values())
        req_set.stats = {**req_set.stats, **totals}
        return req_set

    def _link_to_graph(
        self, items: List[CanonicalItem], graph_id: Optional[str], totals: Dict[str, Any]
    ) -> Dict[str, Dict[str, Any]]:
        """Fill each item's graph_node_ids and return the glossary of the entities linked, in item order."""
        glossary_map: Dict[str, Dict[str, Any]] = {}
        if self.zep_client is None or not graph_id:
            return glossary_map
        with ThreadPoolExecutor(max_workers=GRAPH_LINK_WORKERS) as executor:
            futures = [
                executor.submit(
                    hybrid_search, self.zep_client, graph_id, item.statement,
                    edge_limit=0, node_limit=GRAPH_LINK_CANDIDATES, parallel=False,
                )
                for item in items
            ]
        link_failures = 0
        candidates: List[List[Dict[str, Any]]] = []
        for item, future in zip(items, futures):
            try:
                result = future.result()
            except Exception as exc:
                link_failures += 1
                logger.warning("Graph search failed for item %s: %s", item.id, exc)
                candidates.append([])
                continue
            candidates.append(
                [e for e in result.entities if e.get("uuid") and not _is_reference_entity(e)][:GRAPH_LINK_CANDIDATES]
            )
        chosen = self._confirm_graph_links(items, candidates, totals)
        # Read in item order so the glossary does not depend on which search finished first.
        for item, matched in zip(items, chosen):
            item.graph_node_ids = [e["uuid"] for e in matched]
            for e in matched:
                uid = e["uuid"]
                if uid not in glossary_map:
                    glossary_map[uid] = {"uuid": uid, "name": e.get("name", ""), "summary": e.get("summary", "")}
        totals["graph_link_failures"] = link_failures
        totals["graph_link_method"] = GRAPH_LINK_METHOD
        return glossary_map

    def _confirm_graph_links(
        self,
        items: List[CanonicalItem],
        candidates: List[List[Dict[str, Any]]],
        totals: Dict[str, Any],
    ) -> List[List[Dict[str, Any]]]:
        """Candidate entities each requirement is about, confirmed by the LLM in batches; a failed batch falls back to a name check."""
        chosen: List[List[Dict[str, Any]]] = [[] for _ in items]
        batches = [
            [index for index in range(start, min(start + GRAPH_LINK_BATCH, len(items))) if candidates[index]]
            for start in range(0, len(items), GRAPH_LINK_BATCH)
        ]
        batches = [batch for batch in batches if batch]
        totals["graph_link_fallbacks"] = 0

        def lexical(index: int) -> List[Dict[str, Any]]:
            statement = items[index].statement
            return [e for e in candidates[index] if _entity_matches_statement(e, statement)][:MAX_GRAPH_LINKS]

        def confirm(batch: List[int]) -> Dict[int, List[Dict[str, Any]]]:
            listing = "\n\n".join(
                f"Requirement {position}: {items[index].statement[:300]}\n"
                + "\n".join(
                    f"  {number}. {str(e.get('name') or '')[:80]}"
                    + (f" — {str(e.get('summary') or '')[:120]}" if e.get("summary") else "")
                    for number, e in enumerate(candidates[index])
                )
                for position, index in enumerate(batch)
            )
            result = self.llm_client.chat_json_with_retry(
                messages=[
                    {"role": "system", "content": _LINK_SYSTEM_PROMPT},
                    {"role": "user", "content": listing},
                ],
                json_schema=_LINK_SCHEMA,
                schema_name="requirement_graph_links",
                temperature=0.1,
                max_tokens=GRAPH_LINK_MAX_TOKENS,
            )
            links = result.get("links")
            if not isinstance(links, list):
                raise ValueError("graph link response has no links list")
            picked: Dict[int, List[Dict[str, Any]]] = {index: [] for index in batch}
            for link in links:
                if not isinstance(link, dict) or not isinstance(link.get("requirement"), int):
                    continue
                position = link["requirement"]
                if not 0 <= position < len(batch):
                    continue
                index = batch[position]
                numbers = [n for n in _list_field(link, "entities") if isinstance(n, int) and not isinstance(n, bool)]
                entities = [candidates[index][n] for n in dict.fromkeys(numbers) if 0 <= n < len(candidates[index])]
                picked[index] = entities[:MAX_GRAPH_LINKS]
            return picked

        with ThreadPoolExecutor(max_workers=GRAPH_LINK_WORKERS) as executor:
            futures = [(batch, executor.submit(confirm, batch)) for batch in batches]
        for batch, future in futures:
            try:
                picked = future.result()
            except Exception as exc:
                logger.warning("Graph link confirmation failed; using the name check for %d items: %s", len(batch), exc)
                totals["graph_link_fallbacks"] += 1
                picked = {index: lexical(index) for index in batch}
            for index, entities in picked.items():
                chosen[index] = entities
        return chosen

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
                jaccard, ratio = _lexical_similarity(first.statement, second.statement)
                if ratio >= 0.92 or jaccard >= 0.86:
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
            "For example 'all personal data' and 'offline order records' are different scopes; "
            "creating and cancelling the same record are different obligations.\n"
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
            raw_ids = [value for value in _list_field(group, "ids") if isinstance(value, int) and not isinstance(value, bool)]
            indices = [candidates[value] for value in raw_ids if 0 <= value < len(candidates)]
            indices = list(dict.fromkeys(indices))
            if not _valid_llm_group(indices, items):
                continue
            for index in indices[1:]:
                if union.union(indices[0], index):
                    merged += 1
        return merged

    def _normalize_thread(
        self, thread: RequirementThread, language: Optional[str] = None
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
        # Without a project language, judge only what was said: Vietnamese speaker names must not count.
        thread_language = language or detect_language("\n".join(u.content for u in thread_utterances))
        action_legend = "\n".join(
            f"- {action}: {ACTION_GUIDE[action]}"
            for action in dict.fromkeys(u.action for u in thread_utterances)
            if action in ACTION_GUIDE
        )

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
            f"5. Write everything in {LANGUAGE_NAMES[thread_language]}, translating from the transcript when it "
            "uses another language: this includes quoted UI messages, labels, error texts and enumerated values. Keep exact evidence quotes in their original language.\n"
            "6. Do not split notifications into separate requirements: loading notices, error messages, timeout "
            "warnings, empty states and retry prompts belong in the acceptance_criteria or exception_flows of the "
            "feature that owns them.\n"
            "7. Write each statement as a bare predicate: no leading 'The system'/'Hệ thống', and no 'shall'/'phải' "
            "(the report adds the modal).\n"
            "8. The title is a 3-6 word noun phrase naming the capability, in the same language, with no id and no "
            "trailing punctuation.\n"
            "9. Describe the product only: never name participants, their discussion roles (business analyst, "
            "domain expert), the meeting, this thread or #numbers. Actors are product users or external systems.\n"
            "10. Record explicit item-level confirmation using an exact affirmative quote from the latest review after the latest specification. A partial confirmation covers only the stated portions. Leave confirmation null when ambiguous.\n"
            "11. Record every still-open decision, explicit TBD/TBR, and reservation in the latest review in open_items "
            "without reviving questions already answered. Consolidate closely related sub-questions on the same "
            "requirement or topic into one concise, self-contained open item (typically 1-2 per requirement or shared "
            "thread concern) instead of splitting every minor detail into its own entry. Do not repeat a shared "
            "thread-level unknown across multiple items; record it once with item_index null. Write every open item "
            "as a complete standalone statement or question naming the feature or scope it applies to (never a "
            "truncated fragment such as 'The handling is [TBD]' or conversational phrasing such as 'Please leave...' "
            "or 'Can you confirm...'). Link to the relevant item by its one-based index when it applies to one item.\n"
            "12. Separate required or optional product scope from delivery priority. Only assign scope from an explicit statement in the thread and return the exact source quote. Use unspecified when scope is unclear.\n"
        )
        user_message = (
            f"Requirement Thread #{post_id}\n"
            f"Agenda Topic: {thread.proposal.agenda_topic or 'other'}\n"
            f"Stated Priority: {thread_priority}\n"
            f"Thread Status: {thread_status}\n\n"
            + (f"Actions:\n{action_legend}\n\n" if action_legend else "")
            + f"Transcript:\n{thread_transcript}\n"
        )

        def fallback_result() -> Tuple[ThreadSummary, List[CanonicalItem], List[OpenItem], Dict[str, int]]:
            """One functional item from the latest spec or proposal, so the thread is never lost."""
            stats["fallbacks"] += 1
            fallback_item = CanonicalItem(
                id=f"REQ-{post_id}.1",
                thread_id=f"T-{post_id}",
                status="specified" if thread_status == "confirmed" else thread_status,
                kind="functional",
                statement=latest_utterance.content,
                title=short_title(latest_utterance.content),
                categories=["operational_state"],
                rationale=thread.proposal.content if latest_utterance != thread.proposal else "",
                actors=[],  # the proposer is a meeting participant, not a product actor
                priority=stated_priority or "unknown",
                priority_source_rowids=[thread.proposal.rowid] if stated_priority else [],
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

        raw_items: List[Dict[str, Any]] = []
        raw_open_items: List[Any] = []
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
            raw_items = [item for item in _list_field(res, "items") if isinstance(item, dict)]
            raw_open_items = _list_field(res, "open_items")
            if not raw_items:
                is_fallback = True
        except Exception as exc:
            stats["llm_errors"] = 1
            logger.warning("LLM normalization failed for thread #%s: %s", post_id, exc)
            is_fallback = True

        if is_fallback or not raw_items:
            return fallback_result()

        # Deterministic validation and coercion
        item_counter = 0
        item_ids_by_index = {}
        evidence_turns = {turn.rowid: turn for turn in thread_utterances}
        for raw_index, raw in enumerate(raw_items, 1):
            statement = str(raw.get("statement") or "").strip()
            if not statement:
                continue

            raw_source_rowids = [r for r in _list_field(raw, "source_rowids") if isinstance(r, int) and not isinstance(r, bool)]
            valid_sources = [r for r in raw_source_rowids if r in valid_rowids]

            # If item has no valid rowid sources in this thread, drop it and record as TBD open item
            if not valid_sources:
                stats["dropped_fields"] += 1
                open_items.append(
                    OpenItem(
                        id="",
                        kind="TBD",
                        text=f"Item dropped for lacking grounded source rowids in thread #{post_id}: '{_trim_excerpt(statement)}'",
                        item_id=None,
                        source_rowids=raw_source_rowids,
                    )
                )
                continue

            item_counter += 1
            item_id = f"REQ-{post_id}.{item_counter}"
            item_ids_by_index[raw_index] = item_id

            # Validate nested fields with source_rowids
            constraints: List[Dict[str, Any]] = []
            for c in _list_field(raw, "constraints"):
                if not isinstance(c, dict):
                    continue
                c_sources = [r for r in _list_field(c, "source_rowids") if isinstance(r, int) and not isinstance(r, bool) and r in valid_rowids]
                c_text = str(c.get("text") or "").strip()
                if not c_sources:
                    stats["dropped_fields"] += 1
                    open_items.append(
                        OpenItem(
                            id="",
                            kind="TBD",
                            text=f"Constraint dropped for missing sources: '{_trim_excerpt(c_text)}'",
                            item_id=item_id,
                        )
                    )
                elif c_text:
                    constraints.append({"text": c_text, "source_rowids": c_sources})

            acceptance_criteria: List[Dict[str, Any]] = []
            for ac in _list_field(raw, "acceptance_criteria"):
                if not isinstance(ac, dict):
                    continue
                ac_sources = [r for r in _list_field(ac, "source_rowids") if isinstance(r, int) and not isinstance(r, bool) and r in valid_rowids]
                given = str(ac.get("given") or "").strip()
                when = str(ac.get("when") or "").strip()
                then = str(ac.get("then") or "").strip()
                if not ac_sources:
                    stats["dropped_fields"] += 1
                    open_items.append(
                        OpenItem(
                            id="",
                            kind="TBD",
                            text=f"Acceptance criterion dropped for missing sources: Given {_trim_excerpt(given, 90)}",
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
            for ef in _list_field(raw, "exception_flows"):
                if not isinstance(ef, dict):
                    continue
                ef_sources = [r for r in _list_field(ef, "source_rowids") if isinstance(r, int) and not isinstance(r, bool) and r in valid_rowids]
                cond = str(ef.get("condition") or "").strip()
                beh = str(ef.get("behaviour") or "").strip()
                if not ef_sources:
                    stats["dropped_fields"] += 1
                    open_items.append(
                        OpenItem(
                            id="",
                            kind="TBD",
                            text=f"Exception flow dropped for missing sources: '{_trim_excerpt(cond, 80)} -> {_trim_excerpt(beh, 80)}'",
                            item_id=item_id,
                        )
                    )
                elif cond or beh:
                    exception_flows.append({"condition": cond, "behaviour": beh, "source_rowids": ef_sources})

            interfaces: List[Dict[str, Any]] = []
            for iface in _list_field(raw, "interfaces"):
                if not isinstance(iface, dict):
                    continue
                if_sources = [r for r in _list_field(iface, "source_rowids") if isinstance(r, int) and not isinstance(r, bool) and r in valid_rowids]
                name = str(iface.get("name") or "").strip()
                purpose = str(iface.get("purpose") or "").strip()
                if not if_sources:
                    stats["dropped_fields"] += 1
                    open_items.append(
                        OpenItem(
                            id="",
                            kind="TBD",
                            text=f"Interface dropped for missing sources: '{_trim_excerpt(name, 80)}'",
                            item_id=item_id,
                        )
                    )
                elif name:
                    interfaces.append({"name": name, "purpose": purpose, "source_rowids": if_sources})

            kind = str(raw.get("kind") or "").lower().strip()
            if kind not in VALID_KINDS:
                kind = "functional"

            # The proposer's stated priority is a fact of the meeting; the LLM only fills it in when none was stated.
            priority = str(raw.get("priority") or "").lower().strip()
            if stated_priority:
                priority = stated_priority
            elif priority not in VALID_PRIORITIES:
                priority = "unknown"

            verif = str(raw.get("verification_method") or "").lower().strip()
            if verif not in VALID_VERIFICATION_METHODS:
                verif = "test" if acceptance_criteria else "inspection"

            categories = [
                str(c).lower().strip()
                for c in _list_field(raw, "categories")
                if str(c).lower().strip() in FIXED_CATEGORIES
            ]

            item = CanonicalItem(
                id=item_id,
                thread_id=f"T-{post_id}",
                status="specified" if thread_status == "confirmed" else thread_status,
                kind=kind,
                statement=statement,
                title=_clean_title(raw.get("title"), statement),
                categories=categories,
                rationale=str(raw.get("rationale") or "").strip() or thread.proposal.content,
                actors=[str(a).strip() for a in _list_field(raw, "actors") if str(a).strip()],
                priority=priority,
                priority_source_rowids=[thread.proposal.rowid] if stated_priority else [],
                states_modes=[str(s).strip() for s in _list_field(raw, "states_modes") if str(s).strip()],
                main_flow=[str(step).strip() for step in _list_field(raw, "main_flow") if str(step).strip()],
                exception_flows=exception_flows,
                interfaces=interfaces,
                data_entities=[str(d).strip() for d in _list_field(raw, "data_entities") if str(d).strip()],
                constraints=constraints,
                acceptance_criteria=acceptance_criteria,
                verification_method=verif,
                source_rowids=valid_sources,
                confirmation=checked_evidence(raw.get("confirmation"), evidence_turns, confirmation=True),
            )
            scope = raw.get("scope")
            if scope in ("required", "optional"):
                item.scope_evidence = checked_evidence(raw.get("scope_evidence"), evidence_turns)
                if item.scope_evidence:
                    item.scope = scope
            canonical_items.append(item)

        if not canonical_items:
            # If all items were invalid or dropped, trigger fallback to ensure thread is preserved
            return fallback_result()

        for raw in raw_open_items:
            evidence = checked_evidence(raw, evidence_turns)
            if not evidence or raw.get("kind") not in ("TBD", "TBR"):
                continue
            text = raw.get("text")
            if isinstance(text, str) and text.strip():
                index = raw.get("item_index")
                item_id = item_ids_by_index.get(index) if type(index) is int else None
                open_items.append(OpenItem("", raw["kind"], text.strip(), item_id, [evidence["rowid"]], f"T-{post_id}"))
        for issue in open_items:
            issue.thread_id = issue.thread_id or f"T-{post_id}"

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
