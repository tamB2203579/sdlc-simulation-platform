"""Publish decision metadata recovered from a saved meeting without model calls."""

from __future__ import annotations

import re
from typing import Any

from app.models.report_model import ReportManager, ReportStatus
from app.models.simulation_model import SimulationManager
from app.services.meeting.run_state import RunStore
from app.services.meeting.transcript import build_threads, fetch_utterances
from app.services.report.generator import outline_from_markdown
from app.services.report.identifiers import assign_srs_ids
from app.services.report.templates import RenderContext, get_template
from app.services.report.templates.base import render_open_items
from app.services.report.versions import VersionConflict, _freeze_version
from app.services.requirements.decisions import checked_evidence, finalize_decisions, transcript_open_items
from app.services.requirements.model import OpenItem, RequirementSet
from app.utils.json_store import write_json_atomic
from app.utils.language import content_tokens
from app.utils.timestamps import utc_now_iso


def _legacy_appendix(text: str, records: list[dict], threads: list) -> list[OpenItem]:
    """Recover named open questions from a rendered appendix, with sourced requirements."""
    by_id = {row["req_id"]: row for row in records}
    by_thread = {f"T-{thread.post_id}": transcript_open_items(thread) for thread in threads}
    issues = []
    for line in text.splitlines():
        match = re.match(r"^- \*\*(.+?)\*\*\s+[—–-]\s+(.+)$", line)
        if not match:
            continue
        targets = list(dict.fromkeys(re.findall(r"\[([A-Z]+-\d+)\]", match[1])))
        if not targets or any(key not in by_id for key in targets):
            continue
        primary, *others = (by_id[key] for key in targets)
        title = re.sub(r"(?:\[[A-Z]+-\d+\][, ]*)+", "", match[1]).strip()
        text = f"{title} — {match[2]}" if title else match[2]
        related = [primary, *others]
        candidates = [issue for row in related for issue in by_thread.get(row["thread_id"], [])]
        terms = content_tokens(text)
        support = max(candidates, key=lambda issue: len(terms & content_tokens(issue.text)), default=None)
        rows = support.source_rowids if support and terms & content_tokens(support.text) else primary.get("source_rowids", [])
        issues.append(OpenItem("", "TBD", text, primary["canonical_id"], rows, primary["thread_id"],
                               [row["canonical_id"] for row in others]))
    return issues


def reconcile_saved_report(report_id: str, expected_version: int, evidence: dict[str, Any], *, apply: bool = False) -> dict:
    """Prepare or publish a correction. Overrides require exact quotes from the item's own thread."""
    state = ReportManager.get_state(report_id)
    if state is None:
        raise ValueError("Report not found")
    with SimulationManager.sim_lock(state.simulation_id), ReportManager.report_lock(report_id):
        state = ReportManager.get_state(report_id)
        if state is None or state.status != ReportStatus.COMPLETED:
            raise ValueError("Expected a completed SRS")
        if state.version != expected_version:
            raise VersionConflict(state.version)
        original = ReportManager.get_content(report_id) or {}
        if original.get("source") != "compiled":
            raise ValueError("Reconciliation requires an original compiled SRS")
        store = RunStore(SimulationManager.sim_dir(state.simulation_id))
        saved = store.load_requirements()
        turns = fetch_utterances(store.db_path)
        if not saved or not turns:
            raise ValueError("Saved requirements and transcript are required")
        normalized = RequirementSet.from_dict(saved)
        items = {item.id: item for item in normalized.items}
        for item_id, fields in evidence.items():
            item = items[item_id]
            same_thread = {turn.rowid: turn for turn in turns if f"T-{turn.post_id}" == item.thread_id}
            if "confirmation" in fields:
                item.confirmation = checked_evidence(fields["confirmation"], same_thread, confirmation=True)
                if not item.confirmation:
                    raise ValueError(f"Invalid confirmation evidence for {item_id}")
            if "scope" in fields:
                item.scope_evidence = checked_evidence(fields.get("scope_evidence"), same_thread)
                if not item.scope_evidence or fields["scope"] not in ("required", "optional"):
                    raise ValueError(f"Invalid scope evidence for {item_id}")
                item.scope = fields["scope"]
        threads = build_threads(turns)
        lang = normalized.stats.get("language", "en")
        heading = get_template(state.standard).sections()[-1].title_for(lang)
        text = original["markdown_content"]
        appendix = re.search(rf"^## {re.escape(heading)}[ \t]*$", text, re.MULTILINE)
        if not appendix:
            raise ValueError("The canonical appendix heading is missing")
        legacy = _legacy_appendix(text[appendix.end():], original["requirements"], threads)
        if legacy:
            normalized.open_items.extend(legacy)
            normalized.stats["open_items_recovered_from_version"] = state.version
        finalize_decisions(normalized, threads, preserve_open_list=bool(legacy))
        extracted = {row["canonical_id"]: row for row in assign_srs_ids(normalized)}
        requirements = []
        for old in original.get("requirements", []):
            row = extracted[old["canonical_id"]]
            fields = ("status", "confirmation", "scope", "scope_evidence", "priority_source_rowids")
            requirements.append({**old, **{field: row[field] for field in fields}})
        srs_ids = {row["canonical_id"]: row["req_id"] for row in requirements}
        issues = [{**issue.to_dict(), "req_id": srs_ids.get(issue.item_id),
                   "related_req_ids": [srs_ids[key] for key in issue.related_item_ids if key in srs_ids]}
                  for issue in normalized.open_items]
        ctx = RenderContext(project_name="", domain=original.get("domain", ""), standard=state.standard,
                            project={}, requirements=requirements, rtm=[], open_items=issues, lang=lang, llm=None)
        intro = text[:appendix.end()]
        for req in requirements:
            if req["scope"] == "unspecified":
                continue
            label = ("Phạm vi sản phẩm: bắt buộc" if req["scope"] == "required" else "Phạm vi sản phẩm: tùy chọn") if lang == "vi" else f"Product scope: {req['scope']}"
            pattern = rf"(^#### \[{re.escape(req['req_id'])}\].*$)"
            intro = re.sub(pattern, lambda match: f"{match[1]}\n\n- **{label}**", intro, count=1, flags=re.MULTILINE)
        rendered = f"{intro}\n\n{render_open_items(ctx)}\n"
        revision = {**original, "version": state.version + 1, "source": "reconciled",
                    "markdown_content": rendered, "sections": outline_from_markdown(rendered, original.get("sections")),
                    "requirements": requirements, "open_items": issues, "canonical_open_items": True, "updated_at": utc_now_iso()}
        if apply:
            _freeze_version(state, original)
            ReportManager.save_content(report_id, revision)
            state.version = revision["version"]
            ReportManager.save_state(state)
            store.save_requirements(normalized.to_dict())
            write_json_atomic(f"{ReportManager.report_dir(report_id)}/requirement_set.json", normalized.to_dict())
        return {"version": revision["version"], "open_items": len(issues), "by_status": normalized.stats["by_status"],
                "requirements": requirements, "applied": apply}
