"""Normalize meeting threads into canonical, standard-neutral requirements."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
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
from app.utils.llm_client import LLMClient
from app.utils.timestamps import utc_now_iso

logger = logging.getLogger(__name__)

# One thread can yield many atomic items with nested fields, so the default 4096-token budget truncates the JSON.
THREAD_NORMALIZER_MAX_TOKENS = 8192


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


class RequirementNormalizer:
    """Normalizes unstructured meeting utterances into an atomic canonical requirement set."""

    def __init__(
        self,
        llm_client: Optional[LLMClient] = None,
        zep_client: Any = None,
        graph_id: Optional[str] = None,
    ) -> None:
        self.llm_client = llm_client or LLMClient()
        self.zep_client = zep_client
        self.graph_id = graph_id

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
        summary_parts = [
            str(project.simulation_requirement or "").strip() if project else "",
            str(project.analysis_summary or "").strip() if project else "",
        ]
        project_summary = " ".join(p for p in summary_parts if p).strip()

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

        # Graph node links and glossary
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
                    item.graph_node_ids = [e["uuid"] for e in result.entities if e.get("uuid")]
                    for e in result.entities:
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
            **totals,
        }
        return req_set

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
            "5. Write in the language of the thread transcript (e.g., Vietnamese or English).\n"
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
