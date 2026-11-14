"""Compile a simulation's meeting into a standard SRS section by section, saving report.json after each for streaming."""

from __future__ import annotations

import os
import re
import threading
from typing import Any, Callable, List, Optional, Tuple

from app.models.project_model import ProjectManager
from app.models.report_model import ReportManager, ReportStatus
from app.models.simulation_model import SimulationManager
from app.services.meeting.run_state import RunStore
from app.services.report.identifiers import (
    assign_srs_ids,
    build_rtm,
    canonical_to_srs,
    carry_over_ids,
    derive_domain,
)
from app.services.report.requirements_sync import current_requirements
from app.services.report.templates import RenderContext, get_template
from app.services.requirements import RequirementNormalizer, RequirementSet
from app.services.requirements.normalizer import GRAPH_LINK_METHOD
from app.utils.json_store import write_json_atomic
from app.utils.language import detect_document_language, detect_language
from app.utils.llm_client import LLMClient
from app.utils.locks import KeyedLocks
from app.utils.logger import get_logger
from app.utils.timestamps import utc_now_iso

logger = get_logger(__name__)

ProgressCallback = Callable[[str, int], None]

# Standards compiling at once wait for the first one to normalize the meeting.
_requirement_locks: KeyedLocks[threading.Lock] = KeyedLocks(threading.Lock)


def _document_language(summary: str, requirements: List[dict]) -> str:
    """SRS language follows the input brief; the requirements only decide when the brief is empty.

    A long run of requirement statements used to outweigh the brief (and English
    sentences with "can"/"no" even read as Vietnamese stopwords), flipping an
    English brief to a Vietnamese document - so the brief is now authoritative.
    """
    brief = (summary or "").strip()
    if brief:
        return detect_language(brief)
    return detect_document_language("", [str(r.get("statement") or "") for r in requirements])

_SUBHEADING = re.compile(r"^###\s+(.*)$", re.MULTILINE)
def _toc_entry(title: str, anchor: str, body: str) -> dict:
    """A top-level chapter plus its ### subsections, for the outline tree."""
    children = [
        {"title": m.strip(), "anchor": _anchor(m.strip()), "level": 2}
        for m in _SUBHEADING.findall(body)
    ]
    return {"title": title, "anchor": anchor, "level": 1, "children": children}


def _anchor(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "section"


_HEADING = re.compile(r"^(#{2,3})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^\s*(```|~~~)")


def outline_from_markdown(markdown: str, previous: Optional[List[dict]] = None) -> List[dict]:
    """Rebuild the outline tree (## chapters, ### subsections) from edited markdown, keeping known anchors."""
    known = {entry.get("title"): entry.get("anchor") for entry in previous or [] if entry.get("anchor")}
    toc: List[dict] = []
    in_fence = False
    for line in markdown.splitlines():
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        match = None if in_fence else _HEADING.match(line)
        if not match:
            continue
        title = match.group(2).strip()
        if len(match.group(1)) == 2:
            toc.append({"title": title, "anchor": known.get(title) or _anchor(title), "level": 1, "children": []})
        elif toc:
            toc[-1]["children"].append({"title": title, "anchor": _anchor(title), "level": 2})
    return toc


def _meeting_requirements(simulation_id: str, llm_client: Any, zep_client: Any, graph_id: Optional[str]) -> RequirementSet:
    """The meeting's one requirement set, normalized once so every standard and the agent share its ids."""
    store = RunStore(SimulationManager.sim_dir(simulation_id))
    with _requirement_locks.get(simulation_id):
        saved = store.load_requirements()
        zep = zep_client
        if zep is None and graph_id:
            try:
                from app.utils.zep_client import get_zep_client

                zep = get_zep_client()
            except Exception as exc:  # noqa: BLE001 - graph links are optional
                logger.warning("Zep unavailable, requirements will have no graph links: %s", exc)
        normalizer = RequirementNormalizer(llm_client=llm_client, zep_client=zep, graph_id=graph_id)
        if saved is not None:
            req_set = RequirementSet.from_dict(saved)
            # Linked by an older method: refresh only the graph links, so ids and statements stay put.
            if zep is not None and graph_id and req_set.stats.get("graph_link_method") != GRAPH_LINK_METHOD:
                try:
                    req_set = normalizer.relink(req_set, graph_id)
                    store.save_requirements(req_set.to_dict())
                except Exception as exc:  # noqa: BLE001 - the old links are still usable
                    logger.warning("Relinking requirements to the graph failed; keeping the saved links: %s", exc)
            return req_set

        req_set = normalizer.normalize(simulation_id)
        store.save_requirements(req_set.to_dict())
        return req_set


def _previous_ids(report_id: str, version: int) -> Tuple[List[dict], List[str]]:
    """Requirement records and issued ids of the latest version a recompile supersedes."""
    older = [n for n in ReportManager.list_version_snapshots(report_id) if n < version]
    previous = ReportManager.get_version_snapshot(report_id, older[-1]) if older else None
    if not previous:
        return [], []
    return current_requirements(previous, previous.get("domain") or ""), previous.get("issued_req_ids") or []


def generate_and_save_report(
    report_id: str,
    progress_callback: Optional[ProgressCallback] = None,
    llm_client: Any = None,
    zep_client: Any = None,
) -> dict:
    """Generate the SRS for a report and stream it into report.json; mark the report completed/failed."""
    state = ReportManager.get_state(report_id)
    if state is None:
        raise ValueError(f"Report not found: {report_id}")

    def report(message: str, progress: int) -> None:
        state.current_stage = message
        state.progress = max(0, min(100, progress))
        ReportManager.save_state(state)
        if progress_callback:
            progress_callback(message, progress)

    try:
        # Without a client the narrative chapters, product context and glossary fall back to plain text.
        llm_client = llm_client or LLMClient()
        sim = SimulationManager.get_simulation(state.simulation_id)
        project = ProjectManager.get_project(state.project_id) if state.project_id else None
        project_name = project.name if project else state.project_id
        graph_id = state.graph_id or (sim.graph_id if sim else None)

        report("Analyzing meeting results...", 8)
        req_set = _meeting_requirements(state.simulation_id, llm_client, zep_client, graph_id)
        write_json_atomic(
            os.path.join(ReportManager.report_dir(report_id), "requirement_set.json"),
            req_set.to_dict(),
        )

        report("Assigning requirement identifiers...", 20)
        domain = derive_domain(project_name, req_set.project.summary)
        requirements = assign_srs_ids(req_set)
        issued = carry_over_ids(requirements, *_previous_ids(report_id, state.version))
        rtm = build_rtm(requirements)
        srs_of = canonical_to_srs(requirements)
        open_items = [{**oi.to_dict(), "req_id": srs_of.get(oi.item_id)} for oi in req_set.open_items]

        template = get_template(state.standard)
        lang = _document_language(req_set.project.summary, requirements)
        ctx = RenderContext(
            project_name=project_name,
            domain=domain,
            standard=state.standard,
            project=req_set.project.to_dict(),
            requirements=requirements,
            rtm=rtm,
            open_items=open_items,
            lang=lang,
            llm=llm_client,
        )

        title = f"{template.title_for(lang)} — {project_name}"
        parts: List[str] = [f"# {title}\n"]
        toc: List[dict] = []
        sections = template.sections()
        span = 95 - 25  # progress window reserved for rendering
        for idx, section in enumerate(sections):
            report(f"Writing: {section.title}", 25 + int(span * idx / max(1, len(sections))))
            body = section.render(ctx)
            heading = section.title_for(lang)
            parts.append(f"## {heading}\n\n{body}")
            toc.append(_toc_entry(heading, section.anchor, body))
            content = {
                "report_id": report_id,
                "simulation_id": state.simulation_id,
                "project_id": state.project_id,
                "graph_id": graph_id,
                "standard": state.standard,
                "domain": domain,
                "title": title,
                "markdown_content": "\n\n".join(parts),
                "sections": list(toc),
                "requirements": requirements,
                "issued_req_ids": sorted(issued),
                "rtm": rtm,
                "open_items": open_items,
                "generated_at": req_set.generated_at,
                "version": state.version,
                "source": "compiled",
                "updated_at": utc_now_iso(),
            }
            ReportManager.save_content(report_id, content)

        state.status = ReportStatus.COMPLETED
        report("Completed.", 100)
        logger.info("Report %s generated: %d requirements, standard=%s", report_id, len(requirements), state.standard)
        return content
    except Exception as exc:  # noqa: BLE001 - surface failure to state + caller
        logger.exception("Report generation failed for %s", report_id)
        latest = ReportManager.get_state(report_id) or state
        latest.status = ReportStatus.FAILED
        latest.error = str(exc)
        latest.current_stage = "failed"
        ReportManager.save_state(latest)
        raise
