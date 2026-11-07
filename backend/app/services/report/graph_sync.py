"""Feed an edited SRS version back into the project's knowledge graph.

After the editor saves version n, the requirements it added, reworded or deleted relative to version n - 1
are sent to Zep as text episodes. Zep extracts entities and facts from them, and a "removed" line lets it
invalidate facts the deleted requirement had asserted. Only the delta is sent, so unchanged requirements
never create duplicate facts. Runs in a background thread; a failure is logged and never blocks the save.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from app.models.report_model import ReportManager
from app.services.report.requirements_sync import current_requirements
from app.utils.logger import get_logger
from app.utils.timestamps import utc_now_iso
from app.utils.zep_client import get_zep_client

logger = get_logger(__name__)

# Zep's episode limit is 10k characters; matches the meeting updater's margin.
MAX_EPISODE_CHARS = 9500


def requirement_delta(
    old: List[Dict[str, Any]], new: List[Dict[str, Any]]
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(added or reworded records, removed records) between two versions, keyed by req_id."""
    old_by_id = {r["req_id"]: r for r in old if r.get("req_id")}
    new_ids = {r["req_id"] for r in new if r.get("req_id")}
    changed = [
        r for r in new
        if r.get("req_id") and (r["req_id"] not in old_by_id
                                or (old_by_id[r["req_id"]].get("statement") or "") != (r.get("statement") or ""))
    ]
    removed = [r for rid, r in old_by_id.items() if rid not in new_ids]
    return changed, removed


def episode_texts(project: str, version: int, changed: List[Dict[str, Any]],
                  removed: List[Dict[str, Any]]) -> List[str]:
    """One line per requirement, packed into episodes under the size limit."""
    lines = [
        f"{project} SRS version {version} specifies requirement {r['req_id']} ({r.get('kind') or 'functional'}): "
        f"{(r.get('statement') or '').strip()}"
        for r in changed
    ] + [
        f"{project} SRS version {version} removed requirement {r['req_id']}; it no longer applies: "
        f"{(r.get('statement') or '').strip()}"
        for r in removed
    ]
    episodes: List[str] = []
    current: List[str] = []
    for line in lines:
        line = line[:MAX_EPISODE_CHARS]
        if current and len("\n".join(current)) + 1 + len(line) > MAX_EPISODE_CHARS:
            episodes.append("\n".join(current))
            current = []
        current.append(line)
    if current:
        episodes.append("\n".join(current))
    return episodes


def sync_saved_version(report_id: str, version: int, zep_client: Optional[Any] = None) -> Dict[str, Any]:
    """Send the requirement delta of ``version`` against the version before it to the report's graph."""
    state = ReportManager.get_state(report_id)
    previous = ReportManager.get_version_snapshot(report_id, version - 1)
    content = ReportManager.get_content(report_id) or {}
    if state is None or not state.graph_id or previous is None or content.get("version") != version:
        return {"sent": 0, "skipped": "no graph, no previous version, or superseded"}

    domain = content.get("domain") or ""
    changed, removed = requirement_delta(current_requirements(previous, domain), current_requirements(content, domain))
    episodes = episode_texts(content.get("title") or state.project_id or "Project", version, changed, removed)
    if not episodes:
        return {"sent": 0, "changed": 0, "removed": 0}

    client = zep_client or get_zep_client()
    sent = 0
    for text in episodes:
        try:
            # graph.add has no idempotency key, so a failed episode is logged and not retried.
            client.graph.add(
                graph_id=state.graph_id,
                type="text",
                data=text,
                created_at=utc_now_iso(),
                source_description="Agora SRS edit",
                metadata={"source": "agora_srs", "report_id": report_id, "version": version},
            )
            sent += 1
        except Exception as error:  # noqa: BLE001 - the save already succeeded; report and move on
            logger.warning("SRS v%s of %s: graph episode failed: %s", version, report_id, error)
    logger.info("SRS v%s of %s: %d/%d episodes sent (%d changed, %d removed)",
                version, report_id, sent, len(episodes), len(changed), len(removed))
    return {"sent": sent, "episodes": len(episodes), "changed": len(changed), "removed": len(removed)}


def sync_in_background(report_id: str, version: int) -> None:
    """Thread target: never raises."""
    try:
        sync_saved_version(report_id, version)
    except Exception as error:  # noqa: BLE001 - e.g. ZEP_API_KEY not configured
        logger.warning("SRS v%s of %s: graph sync skipped: %s", version, report_id, error)
