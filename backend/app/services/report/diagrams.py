"""Generate visual design models from a compiled SRS: use-case, architecture, sequence, class, activity,
state, component, deployment and ER diagrams.

Each request adds a new diagram, since two requests may ask for different things, and is produced by the LLM, grounded strictly on the report's requirement records, and stored
with the ``[FR-...]``-style requirement ids it covers (``linked_req_ids``) so the report UI can cross-link diagrams and
requirements. The Mermaid source is the source of truth; the ``.drawio``/``.svg``/``.png`` renders are
filled in when the user saves the diagram in the embedded Draw.io editor, or exported.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import uuid
from typing import Any, Dict, List, Optional

import httpx
from playwright.sync_api import Error as PlaywrightError, sync_playwright

from app.models.report_model import ReportManager, ReportStatus
from app.services.report.requirements_sync import current_requirements
from app.utils.llm_client import LLMClient
from app.utils.logger import get_logger
from app.utils.timestamps import utc_now_iso

logger = get_logger(__name__)

DIAGRAM_TYPES = (
    "use_case", "architecture", "sequence",
    "class", "activity", "state", "component", "deployment", "er",
)

# Authoring guidance per diagram type. use_case and the new UML views (class, activity, state, component,
# deployment, ER) render as PlantUML; architecture and sequence stay Mermaid. The per-type `instruction`
# strings are distilled from the PlantUML authoring guide at github.com/SpillwaveSolutions/plantuml (MIT).
_SPEC: Dict[str, Dict[str, str]] = {
    "use_case": {
        "title": "Use Case Diagram",
        "format": "plantuml",
        "header": "@startuml",
        "instruction": (
            "Produce a CLEAN, readable UML use-case diagram in PlantUML — not an exhaustive dump.\n"
            "Scope rules:\n"
            "- Actors are ONLY entities OUTSIDE the system: human user roles named in the requirements (e.g. Member, Staff, "
            "Administrator) and genuine third-party products the team does not build (an external "
            "service provider, an email/SMS gateway, an external identity provider).\n"
            "- If a name describes a function THE SYSTEM ITSELF performs — notifying, reminding, validating tokens, "
            "authenticating, scheduling, checking, logging/audit, a UI, or anything ending in 'Service' "
            "that is built as part of this product — it is an INTERNAL component, NOT an actor. OMIT it entirely "
            "(do not draw it). When unsure, leave it out.\n"
            "- Show only the PRIMARY, user-goal-level use cases (aim for about 8-15). Fold low-level steps, "
            "error/exception handling, retries and alternate flows into the main use case they belong to; do not "
            "create a use case per requirement.\n"
            "Syntax order:\n"
            "1. Put 'left to right direction' on its own line directly below @startuml, never on the same line.\n"
            "2. Declare every actor FIRST, OUTSIDE any rectangle: actor \"Member\" as Member.\n"
            "3. Open the boundary and put ONLY use cases inside: rectangle \"System Name\" { usecase \"Submit "
            "Request\" as UC1 ... }.\n"
            "4. Associate actor to use case with a PLAIN line, NO arrowhead. The order sets the side of the "
            "diagram: write a human actor first so it stays on the left (Member -- UC1), and write a third-party "
            "system last so it goes on the right (UC1 -- ExternalProvider).\n"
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
    "class": {
        "title": "Class Diagram",
        "format": "plantuml",
        "header": "@startuml",
        "instruction": (
            "Produce a UML class diagram in PlantUML of the main domain classes implied by the requirements.\n"
            "- Declare classes with 'class Name { ... }'; list key attributes and methods with visibility "
            "(+ public, - private, # protected, ~ package).\n"
            "- Show relationships: inheritance 'A <|-- B', composition 'A *-- B', aggregation 'A o-- B', plain "
            "association 'A -- B', dependency 'A ..> B'; add multiplicities (\"1\", \"*\") where the requirements "
            "imply them.\n"
            "- Derive classes from the data entities and functional requirements; do not invent fields not implied. "
            "End with @enduml."
        ),
    },
    "activity": {
        "title": "Activity Diagram",
        "format": "plantuml",
        "header": "@startuml",
        "instruction": (
            "Produce a UML activity diagram in PlantUML for the main business workflow implied by the requirements.\n"
            "- Use 'start' and 'stop'; actions as ':Do something;'.\n"
            "- Decisions as 'if (condition?) then (yes) ... else (no) ... endif'; loops as 'repeat ... repeat while "
            "(condition?)' or 'while (condition?) ... endwhile'.\n"
            "- Model ONE coherent end-to-end flow (the primary functional requirement's main flow); keep it "
            "readable. End with @enduml."
        ),
    },
    "state": {
        "title": "State Diagram",
        "format": "plantuml",
        "header": "@startuml",
        "instruction": (
            "Produce a UML state diagram in PlantUML for the lifecycle of the main stateful object implied by the "
            "requirements.\n"
            "- Use '[*]' for the start and end; transitions as 'StateA --> StateB : event()'.\n"
            "- Optionally add entry/do/exit actions and composite states where the requirements imply them.\n"
            "- Derive the states from the requirements' states/modes; model one object's lifecycle, kept readable. "
            "End with @enduml."
        ),
    },
    "component": {
        "title": "Component Diagram",
        "format": "plantuml",
        "header": "@startuml",
        "instruction": (
            "Produce a UML component diagram in PlantUML of the system's major components and their dependencies.\n"
            "- Components as '[Name]' or 'component \"Name\" as Alias'; interfaces as 'interface \"Name\" as X'; "
            "group related components with 'package'.\n"
            "- Connect with '-' for a wired interface and '..>' for a dependency, labelled with the interaction "
            "(HTTP/REST, SQL, gRPC).\n"
            "- Derive components from the requirements, their interfaces and data; include only what the "
            "requirements imply. End with @enduml."
        ),
    },
    "deployment": {
        "title": "Deployment Diagram",
        "format": "plantuml",
        "header": "@startuml",
        "instruction": (
            "Produce a UML deployment diagram in PlantUML showing how the system is deployed onto nodes.\n"
            "- Use 'node', 'database', 'cloud', and 'artifact'/'component' placed inside nodes.\n"
            "- Connect nodes with '-->' labelled by protocol (HTTPS, JDBC, AMQP).\n"
            "- Derive nodes and artifacts from the requirements' interfaces, external systems and data stores; do "
            "not invent infrastructure the requirements do not imply. End with @enduml."
        ),
    },
    "er": {
        "title": "Entity-Relationship Diagram",
        "format": "plantuml",
        "header": "@startuml",
        "instruction": (
            "Produce an Entity-Relationship diagram in PlantUML for the data model implied by the requirements.\n"
            "- Define entities with 'entity Name { *id : TYPE <<PK>> -- field : TYPE #other_id : TYPE <<FK>> }'; "
            "mark primary keys with '*' and <<PK>>, foreign keys with '#' and <<FK>>, and put the '--' separator "
            "between the keys and the other fields.\n"
            "- Show relationships with crow's-foot cardinality, e.g. 'Customer ||--o{ Order' (one-to-many).\n"
            "- Derive entities and attributes from the requirements' data entities; do not invent columns not "
            "implied. End with @enduml."
        ),
    },
}

_MERMAID_RULES = (
    "Follow these Mermaid syntax rules EXACTLY, or the diagram will not render:\n"
    "1. Node ids are short, alphanumeric/underscore only (UC001, SvcAuth, Member). No spaces or "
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

# Baseline PlantUML rules shared by every PlantUML diagram type.
_PLANTUML_BASE_RULES = (
    "Follow PlantUML syntax: the diagram starts with @startuml and ends with @enduml. Use only ASCII "
    "characters (plain hyphen '-'); do not include skinparam, colors or other styling. Give any name "
    "containing spaces a simple ASCII alias (e.g. component \"Order Service\" as OrderSvc). Include only "
    "elements the requirements imply."
)

# Extra, use-case-specific rules layered on top of the baseline.
_PLANTUML_USECASE_RULES = (
    _PLANTUML_BASE_RULES + "\n"
    "Declare actors and use cases with simple ASCII aliases (actor \"Member\" as Member; usecase "
    "\"Submit Request\" as UC1). Actors are declared OUTSIDE the rectangle; only use cases go inside it. "
    "Actor-to-use-case links use a plain line '--' (no arrowhead); reserve '..>' for include/extend only."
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
                "description": "The requirement ids (e.g. FR-001, NFR-002) this diagram depicts.",
            },
        },
    }


# Structural views draw on interfaces + data entities; behavioural views draw on flow/states.
_STRUCTURAL_TYPES = {"architecture", "sequence", "class", "component", "deployment", "er"}
_FLOW_TYPES = {"sequence", "activity"}
_STATE_TYPES = {"state", "activity"}


def _grounding(requirements: List[Dict[str, Any]], diagram_type: str) -> str:
    """Compact, grounded description of the requirements for the LLM to draw from."""
    lines: List[str] = []
    for r in requirements:
        bits = [f"{r['req_id']} ({r.get('kind')}): {r.get('statement', '')}"]
        if r.get("actors"):
            bits.append(f"actors={', '.join(r['actors'])}")
        if diagram_type in _STRUCTURAL_TYPES:
            if r.get("interfaces"):
                bits.append("interfaces=" + ", ".join(i.get("name", "") for i in r["interfaces"]))
            if r.get("data_entities"):
                bits.append(f"data={', '.join(r['data_entities'])}")
        if diagram_type in _STATE_TYPES and r.get("states_modes"):
            bits.append("states=" + ", ".join(r["states_modes"]))
        if diagram_type in _FLOW_TYPES and r.get("main_flow"):
            bits.append("flow=" + " -> ".join(r["main_flow"]))
        lines.append("- " + " | ".join(bits))
    return "\n".join(lines) or "No requirements available."


class DiagramGenerationError(RuntimeError):
    """Generation failed, so nothing was added."""


class _InvalidDiagramSource(DiagramGenerationError):
    """The model can correct the generated source in another attempt."""


MAX_DIAGRAM_FIELD_CHARS = 10_000_000
_MAX_GENERATED_SOURCE_CHARS = 100_000
_MAX_GENERATION_ATTEMPTS = 3
_MAX_REPAIR_CONTEXT_CHARS = 12_000
_MERMAID_BUNDLE = Path(__file__).resolve().parents[4] / "frontend/node_modules/mermaid/dist/mermaid.min.js"
_DIAGRAM_TEXT_FIELDS = ("mermaid", "drawio_xml", "svg", "png", "title")


def _validate_plantuml(source: str) -> None:
    if not re.fullmatch(r"@startuml[^\S\n]*\n(?s:.+)\n@enduml", source):
        raise _InvalidDiagramSource("Expected one PlantUML diagram between @startuml and @enduml.")
    # Generated diagrams need neither PlantUML preprocessing nor external images.
    if re.search(r"^\s*(?:!|@)|<img\b|%\w+\s*\(", source.split("\n", 1)[1].rsplit("\n", 1)[0],
                 flags=re.IGNORECASE | re.MULTILINE):
        raise _InvalidDiagramSource("Generated PlantUML contains unsupported directives.")
    base_url = os.getenv("PLANTUML_URL") or os.getenv("NEXT_PUBLIC_PLANTUML_URL") or "http://localhost:8080"
    try:
        response = httpx.post(f"{base_url.rstrip('/')}/svg", content=source.encode("utf-8"),
                              headers={"Content-Type": "text/plain; charset=utf-8"},
                              timeout=10, trust_env=False)
    except httpx.HTTPError as exc:
        raise DiagramGenerationError("The PlantUML renderer is unavailable.") from exc
    if response.status_code == 400:
        raise _InvalidDiagramSource("The PlantUML renderer rejected the generated syntax.")
    if response.status_code != 200 or "image/svg+xml" not in response.headers.get("content-type", ""):
        raise DiagramGenerationError("The PlantUML renderer is unavailable.")


def _validate_mermaid(source: str, diagram_type: str) -> None:
    header = r"^sequenceDiagram\b" if diagram_type == "sequence" else r"^flowchart[ \t]+(?:TB|TD|BT|RL|LR)\b"
    if not re.match(header, source):
        raise _InvalidDiagramSource("The model returned the wrong Mermaid diagram header.")
    expected = {"sequence"} if diagram_type == "sequence" else {"flowchart", "flowchart-v2"}
    try:
        with sync_playwright() as playwright:
            with playwright.chromium.launch(timeout=10_000) as browser:
                page = browser.new_page()
                page.route("**/*", lambda route: route.abort())
                page.add_script_tag(path=str(_MERMAID_BUNDLE))
                parsed = page.evaluate(
                    """async (source) => {
                        mermaid.initialize({ startOnLoad: false, securityLevel: 'strict' });
                        return await mermaid.parse(source, { suppressErrors: true });
                    }""",
                    source,
                )
    except (OSError, PlaywrightError) as exc:
        raise DiagramGenerationError("Mermaid validation needs the frontend dependencies and Playwright Chromium.") from exc
    if not parsed or parsed.get("diagramType") not in expected:
        raise _InvalidDiagramSource("The model returned invalid Mermaid syntax or the wrong diagram type.")


def _validate_source(source: str, fmt: str, diagram_type: str) -> None:
    if len(source) > _MAX_GENERATED_SOURCE_CHARS:
        raise _InvalidDiagramSource("The generated diagram is too large.")
    if fmt == "plantuml":
        _validate_plantuml(source)
    else:
        _validate_mermaid(source, diagram_type)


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


def _check_generation_version(report_id: str, version: int) -> None:
    """Check under the report lock that a generation task still targets the current SRS."""
    latest = ReportManager.get_state(report_id)
    if latest is None or latest.version != version or latest.status == ReportStatus.GENERATING:
        raise DiagramGenerationError("The SRS changed. Generate a diagram for the new version.")


def generate_diagram(
    report_id: str,
    diagram_type: str,
    llm_client: Any = None,
    *,
    expected_version: Optional[int] = None,
    progress_callback: Optional[Any] = None,
) -> Dict[str, Any]:
    """Generate one diagram of a type and add it beside the existing ones; raises DiagramGenerationError on failure."""
    if diagram_type not in DIAGRAM_TYPES:
        raise ValueError(f"Unknown diagram type: {diagram_type}")

    with ReportManager.report_lock(report_id):
        state = ReportManager.get_state(report_id)
        if state is None or state.status == ReportStatus.GENERATING:
            raise DiagramGenerationError("The report is unavailable or still compiling.")
        if expected_version is not None and state.version != expected_version:
            raise DiagramGenerationError("The SRS changed. Generate a diagram for the new version.")
        content = ReportManager.get_content(report_id) or {}

    requirements = current_requirements(content, content.get("domain") or "")
    if not requirements:
        raise DiagramGenerationError("The report has no requirements to diagram.")
    req_ids = [r["req_id"] for r in requirements]
    spec = _SPEC[diagram_type]
    fmt = spec["format"]
    llm = llm_client or LLMClient()

    if fmt != "plantuml":
        rules = _MERMAID_RULES
    elif diagram_type == "use_case":
        rules = _PLANTUML_USECASE_RULES
    else:
        rules = _PLANTUML_BASE_RULES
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

    schema = _diagram_schema(req_ids)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    repair_messages: List[Dict[str, str]] = []
    for attempt in range(1, _MAX_GENERATION_ATTEMPTS + 1):
        try:
            res = llm.chat_json(
                messages=messages + repair_messages,
                json_schema=schema,
                schema_name="diagram",
                max_tokens=12288,  # headroom for reasoning models + large diagrams
            )
            raw_source = res.get("mermaid")
            source = raw_source.replace("\r\n", "\n").strip() if isinstance(raw_source, str) else ""
            title = str(res.get("title") or spec["title"]).strip() or spec["title"]
            linked_ids = list(dict.fromkeys(rid for rid in (res.get("linked_req_ids") or []) if rid in req_ids))
        except Exception as exc:  # noqa: BLE001 - keep provider errors out of the task response
            logger.warning("Diagram generation failed for %s/%s: %s", report_id, diagram_type, exc)
            raise DiagramGenerationError("The model could not generate this diagram. Try again.") from exc

        try:
            if not source:
                raise _InvalidDiagramSource("The model returned no diagram source.")
            if diagram_type == "use_case":
                source = _left_to_right(source)
            _validate_source(source, fmt, diagram_type)
            break
        except _InvalidDiagramSource as exc:
            logger.info("Rejected diagram %s/%s on attempt %d/%d: %s",
                        report_id, diagram_type, attempt, _MAX_GENERATION_ATTEMPTS, exc)
            if attempt == _MAX_GENERATION_ATTEMPTS:
                raise DiagramGenerationError(f"No valid diagram after {attempt} attempts. {exc}") from exc
            with ReportManager.report_lock(report_id):
                _check_generation_version(report_id, state.version)
            if progress_callback:
                progress_callback(f"Correcting diagram syntax (attempt {attempt + 1}/{_MAX_GENERATION_ATTEMPTS})...",
                                  20 + 20 * attempt)
            # Include only the latest invalid output, and bound its size so repeated failures cannot grow the prompt.
            repair_messages = [
                {"role": "assistant", "content": source[:_MAX_REPAIR_CONTEXT_CHARS] or "(no diagram source)"},
                {"role": "user", "content": f"Validation failed: {exc} "
                 "Correct the previous diagram or regenerate it from the requirements. "
                 "Return a complete replacement in the original JSON schema."},
            ]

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
        "source_version": state.version,
        "model": getattr(llm, "model", "") or "default",
        "created_at": utc_now_iso(),
        "updated_at": utc_now_iso(),
    }

    with ReportManager.report_lock(report_id):
        _check_generation_version(report_id, state.version)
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
    *,
    expected_version: Optional[int] = None,
) -> Dict[str, Any]:
    """Task-friendly wrapper around generate_diagram with coarse progress reporting."""
    if progress_callback:
        progress_callback(f"Generating {diagram_type} diagram...", 20)
    record = generate_diagram(report_id, diagram_type, llm_client=llm_client,
                              expected_version=expected_version, progress_callback=progress_callback)
    if progress_callback:
        progress_callback("Diagram ready.", 100)
    return record
