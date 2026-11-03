"""Generate visual design models (Mermaid) from a compiled SRS: use-case, architecture, sequence.

Each request adds a new diagram, since two requests may ask for different things, and is produced by the LLM, grounded strictly on the report's requirement records, and stored
with the ``[SRS-...]`` ids it covers (``linked_req_ids``) so the report UI can cross-link diagrams and
requirements. The Mermaid source is the source of truth; the ``.drawio``/``.svg``/``.png`` renders are
filled in when the user saves the diagram in the embedded Draw.io editor, or exported.
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Dict, List, Optional

from app.models.report_model import ReportManager
from app.utils.llm_client import LLMClient
from app.utils.logger import get_logger
from app.utils.timestamps import utc_now_iso

logger = get_logger(__name__)

DIAGRAM_TYPES = ("use_case", "architecture", "sequence")

# Mermaid dialect + authoring guidance per diagram type.
# PlantUML renders proper UML use-case diagrams (stick-figure actors, ovals, system boundary);
# Mermaid has no use-case diagram type, so the use_case view uses PlantUML and the others use Mermaid.
_SPEC: Dict[str, Dict[str, str]] = {
    "use_case": {
        "title": "Use Case Diagram",
        "format": "plantuml",
        "header": "@startuml",
        "instruction": (
            "Produce a CLEAN, readable UML use-case diagram in PlantUML — not an exhaustive dump.\n"
            "Scope rules:\n"
            "- Actors are ONLY entities OUTSIDE the system: human user roles (Patient, Doctor, Receptionist, "
            "Pharmacist, Administrator) and genuine third-party products the team does not build (a payment "
            "provider, an email/SMS gateway, an external identity provider).\n"
            "- If a name describes a function THE SYSTEM ITSELF performs — notifying, reminding, validating tokens, "
            "authenticating, scheduling, booking, checking, logging/audit, a UI, or anything ending in 'Service' "
            "that is built as part of this product — it is an INTERNAL component, NOT an actor. OMIT it entirely "
            "(do not draw it). When unsure, leave it out.\n"
            "- Show only the PRIMARY, user-goal-level use cases (aim for about 8-15). Fold low-level steps, "
            "error/exception handling, retries and alternate flows into the main use case they belong to; do not "
            "create a use case per requirement.\n"
            "Syntax order:\n"
            "1. Put 'left to right direction' on its own line directly below @startuml, never on the same line.\n"
            "2. Declare every actor FIRST, OUTSIDE any rectangle: actor \"Patient\" as Patient.\n"
            "3. Open the boundary and put ONLY use cases inside: rectangle \"System Name\" { usecase \"Book "
            "Appointment\" as UC1 ... }.\n"
            "4. Associate actor to use case with a PLAIN line, NO arrowhead. The order sets the side of the "
            "diagram: write a human actor first so it stays on the left (Patient -- UC1), and write a third-party "
            "system last so it goes on the right (UC1 -- PaymentGateway).\n"
            "5. include: base ..> included : <<include>>. extend: extension ..> base : <<extend>>. "
            "Use include/extend sparingly for the few that matter. Do not also link an actor to a use case it "
            "reaches through <<include>>. End with @enduml."
        ),
    },
    "architecture": {
        "title": "System Architecture",
        "format": "mermaid",
        "header": "flowchart TB",
        "instruction": (
            "Produce a system architecture view as a Mermaid 'flowchart TB': major components/modules as nodes, "
            "external systems and interfaces as separate nodes, and data stores as cylinder nodes [( )]. Label "
            "edges with the interaction. Derive components from the requirements, their interfaces and data entities."
        ),
    },
    "sequence": {
        "title": "Sequence Diagram",
        "format": "mermaid",
        "header": "sequenceDiagram",
        "instruction": (
            "Produce a Mermaid 'sequenceDiagram' for the single most important functional flow. Participants are "
            "the actors plus the system components they talk to; messages follow the requirement's main flow, with "
            "key exception flows shown via 'alt'. Keep it to one coherent scenario."
        ),
    },
}

_MERMAID_RULES = (
    "Follow these Mermaid syntax rules EXACTLY, or the diagram will not render:\n"
    "1. Node ids are short, alphanumeric/underscore only (UC001, SvcAuth, Patient). No spaces or "
    "punctuation in an id.\n"
    '2. Put every display label in double quotes inside the shape: ID["Label (any text)"]. '
    "Parentheses, colons and spaces are allowed ONLY inside the quotes.\n"
    '3. Give actors and services an id + quoted label too (SchedulerUI["Scheduler UI"]); never write a '
    "bare quoted name as a node.\n"
    '4. Edge labels use the pipe form only: A -->|"label"| B  (dashed: A -.->|"include"| B). '
    "NEVER write 'A --> B : label'.\n"
    "5. Use the plain ASCII hyphen '-' only; never a unicode dash."
)

_STARTUML_LINE = re.compile(r"^@startuml\b[^\n]*")
_DIRECTION_LINE = re.compile(r"^[ \t]*(?:left to right|top to bottom) direction[ \t]*\n", re.MULTILINE)

_PLANTUML_RULES = (
    "Follow PlantUML syntax: the diagram starts with @startuml and ends with @enduml. Declare actors and "
    "use cases with simple ASCII aliases (actor \"Patient\" as Patient; usecase \"Book Appointment\" as UC1). "
    "Actors are declared OUTSIDE the rectangle; only use cases go inside it. Actor-to-use-case links use a "
    "plain line '--' (no arrowhead); reserve '..>' for include/extend only. "
    "Use only ASCII characters (plain hyphen '-'). Do not include skinparam or colors."
)


def _left_to_right(source: str) -> str:
    """PlantUML source with the direction on its own line below @startuml, since text on that line is ignored."""
    if not _STARTUML_LINE.match(source):
        return source
    body = _DIRECTION_LINE.sub("", _STARTUML_LINE.sub("", source, count=1))
    return "@startuml\nleft to right direction" + body


def _diagram_schema(req_ids: List[str]) -> Dict[str, Any]:
    """Structured-output schema for one diagram: title, mermaid source, covered requirement ids."""
    linked_items: Dict[str, Any] = {"type": "string"}
    if req_ids:
        linked_items["enum"] = req_ids
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["title", "mermaid", "linked_req_ids"],
        "properties": {
            "title": {"type": "string", "description": "Short diagram title."},
            "mermaid": {"type": "string", "description": "The diagram source code in the requested language (Mermaid or PlantUML)."},
            "linked_req_ids": {
                "type": "array",
                "items": linked_items,
                "description": "The [SRS-...] requirement ids this diagram depicts.",
            },
        },
    }


def _grounding(requirements: List[Dict[str, Any]], diagram_type: str) -> str:
    """Compact, grounded description of the requirements for the LLM to draw from."""
    lines: List[str] = []
    for r in requirements:
        bits = [f"{r['req_id']} ({r.get('kind')}): {r.get('statement', '')}"]
        if r.get("actors"):
            bits.append(f"actors={', '.join(r['actors'])}")
        if diagram_type != "use_case":
            if r.get("interfaces"):
                bits.append("interfaces=" + ", ".join(i.get("name", "") for i in r["interfaces"]))
            if r.get("data_entities"):
                bits.append(f"data={', '.join(r['data_entities'])}")
        if diagram_type == "sequence" and r.get("main_flow"):
            bits.append("flow=" + " -> ".join(r["main_flow"]))
        lines.append("- " + " | ".join(bits))
    return "\n".join(lines) or "No requirements available."


def _fallback_linked_ids(requirements: List[Dict[str, Any]], diagram_type: str) -> List[str]:
    """Default coverage when the model gives none: functional ids (use-case/sequence) else all."""
    if diagram_type == "architecture":
        return [r["req_id"] for r in requirements]
    functional = [r["req_id"] for r in requirements if r.get("kind") == "functional"]
    return functional or [r["req_id"] for r in requirements]


class DiagramGenerationError(RuntimeError):
    """The LLM produced no usable diagram, so nothing was added."""


MAX_DIAGRAM_FIELD_CHARS = 10_000_000
_DIAGRAM_TEXT_FIELDS = ("mermaid", "drawio_xml", "svg", "png", "title")


def diagram_patch_error(data: Dict[str, Any]) -> Optional[str]:
    """The first invalid field in an edit of a saved diagram, or None."""
    for key in _DIAGRAM_TEXT_FIELDS:
        if key in data:
            if not isinstance(data[key], str):
                return f"{key} must be a string"
            if len(data[key]) > MAX_DIAGRAM_FIELD_CHARS:
                return f"{key} is too large"
    if "linked_req_ids" in data:
        linked = data["linked_req_ids"]
        if not isinstance(linked, list) or not all(isinstance(item, str) for item in linked):
            return "linked_req_ids must be a list of strings"
    return None


def generate_diagram(
    report_id: str,
    diagram_type: str,
    llm_client: Any = None,
) -> Dict[str, Any]:
    """Generate one diagram of a type and add it beside the existing ones; raises DiagramGenerationError on failure."""
    if diagram_type not in DIAGRAM_TYPES:
        raise ValueError(f"Unknown diagram type: {diagram_type}")

    content = ReportManager.get_content(report_id)
    if not content:
        raise ValueError("Report has no compiled content yet")

    requirements = content.get("requirements") or []
    req_ids = [r["req_id"] for r in requirements]
    spec = _SPEC[diagram_type]
    fmt = spec["format"]
    llm = llm_client or LLMClient()

    rules = _PLANTUML_RULES if fmt == "plantuml" else _MERMAID_RULES
    system = (
        f"You are a software design modeler. Output ONE valid {fmt.upper()} diagram grounded only in the given "
        "requirements; do not invent components, actors or systems not implied by them. "
        f"The diagram MUST start with '{spec['header']}'.\n" + rules
    )
    user = (
        f"{spec['instruction']}\n\n"
        f"Project: {content.get('title', '')}\n\n"
        f"# Requirements\n{_grounding(requirements, diagram_type)}"
    )

    title = spec["title"]
    source = ""
    linked_ids: List[str] = []
    try:
        res = llm.chat_json(
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            json_schema=_diagram_schema(req_ids),
            schema_name="diagram",
            max_tokens=12288,  # headroom for reasoning models + large diagrams (avoid truncation)
        )
        source = str(res.get("mermaid") or "").strip()
        title = str(res.get("title") or spec["title"]).strip() or spec["title"]
        linked_ids = [rid for rid in (res.get("linked_req_ids") or []) if rid in req_ids]
    except Exception as exc:  # noqa: BLE001 - the task reports it and the existing diagrams stay as they are
        logger.warning("Diagram generation failed for %s/%s: %s", report_id, diagram_type, exc)
        raise DiagramGenerationError("The model could not generate this diagram. Try again.") from exc

    if not source:
        raise DiagramGenerationError("The model returned an empty diagram. Try again.")
    if diagram_type == "use_case":
        source = _left_to_right(source)
    if not linked_ids:
        linked_ids = _fallback_linked_ids(requirements, diagram_type)

    record = {
        "diagram_id": f"diag_{uuid.uuid4().hex[:12]}",
        "report_id": report_id,
        "type": diagram_type,
        "format": fmt,
        "title": title,
        "mermaid": source,
        "drawio_xml": "",
        "svg": "",
        "png": "",
        "linked_req_ids": linked_ids,
        "model": getattr(llm, "model", "") or "default",
        "created_at": utc_now_iso(),
        "updated_at": utc_now_iso(),
    }

    with ReportManager.report_lock(report_id):
        diagrams = ReportManager.get_diagrams(report_id)
        diagrams.append(record)
        diagrams.sort(key=lambda d: DIAGRAM_TYPES.index(d["type"]) if d.get("type") in DIAGRAM_TYPES else 99)
        ReportManager.save_diagrams(report_id, diagrams)
    return record


def generate_and_save_diagram(
    report_id: str,
    diagram_type: str,
    progress_callback: Optional[Any] = None,
    llm_client: Any = None,
) -> Dict[str, Any]:
    """Task-friendly wrapper around generate_diagram with coarse progress reporting."""
    if progress_callback:
        progress_callback(f"Generating {diagram_type} diagram...", 20)
    record = generate_diagram(report_id, diagram_type, llm_client=llm_client)
    if progress_callback:
        progress_callback("Diagram ready.", 100)
    return record
