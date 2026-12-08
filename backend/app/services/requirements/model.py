"""Canonical, standard-neutral requirements data model."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from app.utils.timestamps import utc_now_iso

SCHEMA_VERSION = "1.1.0"

FIXED_CATEGORIES = frozenset({
    "performance",
    "security",
    "privacy",
    "safety",
    "usability",
    "reliability",
    "availability",
    "compatibility",
    "maintainability",
    "portability",
    "scalability",
    "compliance",
    "environment",
    "resources",
    "personnel",
    "adaptation",
    "operational_state",
})

VALID_KINDS = frozenset({"functional", "quality", "constraint", "interface", "data"})
VALID_PRIORITIES = frozenset({"must", "should", "could", "unknown"})
VALID_VERIFICATION_METHODS = frozenset({"test", "demonstration", "inspection", "analysis"})


@dataclass
class CanonicalItem:
    """One atomic, verifiable requirement statement."""

    id: str  # REQ-<post_id>.<n>
    thread_id: str  # T-<post_id>
    status: str  # confirmed | specified | open
    kind: str  # functional | quality | constraint | interface | data
    statement: str
    title: str = ""  # 3-6 word capability name for the SRS heading
    related_thread_ids: List[str] = field(default_factory=list)  # threads merged into this item
    categories: List[str] = field(default_factory=list)
    rationale: str = ""
    actors: List[str] = field(default_factory=list)
    priority: str = "should"  # must | should | could | unknown
    states_modes: List[str] = field(default_factory=list)
    main_flow: List[str] = field(default_factory=list)
    exception_flows: List[Dict[str, Any]] = field(default_factory=list)
    interfaces: List[Dict[str, Any]] = field(default_factory=list)
    data_entities: List[str] = field(default_factory=list)
    constraints: List[Dict[str, Any]] = field(default_factory=list)
    acceptance_criteria: List[Dict[str, Any]] = field(default_factory=list)
    verification_method: str = "inspection"  # test | demonstration | inspection | analysis
    source_rowids: List[int] = field(default_factory=list)
    graph_node_ids: List[str] = field(default_factory=list)
    confirmation: Optional[Dict[str, Any]] = None
    scope: str = "unspecified"  # required | optional | unspecified
    scope_evidence: Optional[Dict[str, Any]] = None
    priority_source_rowids: List[int] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CanonicalItem":
        fields = {k: data.get(k) for k in cls.__dataclass_fields__ if k in data}
        return cls(**fields)


@dataclass
class OpenItem:
    """An open technical question or missing threshold (TBD) or legal review need (TBR)."""

    id: str  # OI-<n>
    kind: str  # TBD | TBR
    text: str
    item_id: Optional[str] = None
    source_rowids: List[int] = field(default_factory=list)
    thread_id: Optional[str] = None
    related_item_ids: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "OpenItem":
        return cls(
            id=str(data.get("id") or ""),
            kind=str(data.get("kind") or "TBD"),
            text=str(data.get("text") or ""),
            item_id=data.get("item_id"),
            source_rowids=list(data.get("source_rowids") or []),
            thread_id=data.get("thread_id"),
            related_item_ids=list(data.get("related_item_ids") or []),
        )


@dataclass
class ThreadSummary:
    """Summary of one requirement discussion thread and its normalization status."""

    thread_id: str  # T-<post_id>
    post_id: int
    title: str
    agenda_topic: str
    priority: str  # must | should | could
    proposer: str
    status: str  # confirmed | specified | open
    spec_rowid: Optional[int] = None
    item_ids: List[str] = field(default_factory=list)
    normalization: str = "ok"  # ok | fallback

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ThreadSummary":
        fields = {k: data.get(k) for k in cls.__dataclass_fields__ if k in data}
        return cls(**fields)


@dataclass
class ProjectMeta:
    """Project background, stakeholders, sources and graph glossary."""

    summary: str = ""
    stakeholders: List[Dict[str, Any]] = field(default_factory=list)
    source_documents: List[str] = field(default_factory=list)
    glossary: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ProjectMeta":
        return cls(
            summary=str(data.get("summary") or ""),
            stakeholders=list(data.get("stakeholders") or []),
            source_documents=list(data.get("source_documents") or []),
            glossary=list(data.get("glossary") or []),
        )


@dataclass
class RequirementSet:
    """The canonical, standard-neutral specification set produced from a meeting run."""

    simulation_id: str
    project_id: str
    schema_version: str = SCHEMA_VERSION
    generated_at: str = field(default_factory=utc_now_iso)
    model: str = ""
    project: ProjectMeta = field(default_factory=ProjectMeta)
    threads: List[ThreadSummary] = field(default_factory=list)
    items: List[CanonicalItem] = field(default_factory=list)
    open_items: List[OpenItem] = field(default_factory=list)
    stats: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "simulation_id": self.simulation_id,
            "project_id": self.project_id,
            "generated_at": self.generated_at,
            "model": self.model,
            "project": self.project.to_dict(),
            "threads": [t.to_dict() for t in self.threads],
            "items": [item.to_dict() for item in self.items],
            "open_items": [oi.to_dict() for oi in self.open_items],
            "stats": dict(self.stats),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RequirementSet":
        project = ProjectMeta.from_dict(data.get("project") or {})
        threads = [ThreadSummary.from_dict(t) for t in (data.get("threads") or [])]
        items = [CanonicalItem.from_dict(i) for i in (data.get("items") or [])]
        open_items = [OpenItem.from_dict(oi) for oi in (data.get("open_items") or [])]
        return cls(
            schema_version=str(data.get("schema_version") or SCHEMA_VERSION),
            simulation_id=str(data.get("simulation_id") or ""),
            project_id=str(data.get("project_id") or ""),
            generated_at=str(data.get("generated_at") or utc_now_iso()),
            model=str(data.get("model") or ""),
            project=project,
            threads=threads,
            items=items,
            open_items=open_items,
            stats=dict(data.get("stats") or {}),
        )


def thread_normalizer_schema() -> Dict[str, Any]:
    """Structured-output JSON schema for splitting one requirement thread into atomic canonical items."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["items", "open_items"],
        "properties": {
            "open_items": {
                "type": "array",
                "description": (
                    "Consolidated, self-contained unresolved decisions and unanswered questions from the latest "
                    "thread state. Group related sub-questions on the same topic into one complete statement naming "
                    "the feature or scope (never truncated fragments or conversational phrasing). Quote the evidence verbatim."
                ),
                "items": {"type": "object", "additionalProperties": False, "required": ["kind", "text", "rowid", "quote", "item_index"],
                          "properties": {"kind": {"type": "string", "enum": ["TBD", "TBR"]},
                                         "item_index": {"type": ["integer", "null"], "description": "One-based index into items, null for a thread-level question."},
                                         "text": {"type": "string"}, "rowid": {"type": "integer"}, "quote": {"type": "string"}}},
            },
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "title",
                        "kind",
                        "statement",
                        "categories",
                        "rationale",
                        "actors",
                        "priority",
                        "states_modes",
                        "main_flow",
                        "exception_flows",
                        "interfaces",
                        "data_entities",
                        "constraints",
                        "acceptance_criteria",
                        "verification_method",
                        "source_rowids",
                        "confirmation",
                        "scope",
                        "scope_evidence",
                    ],
                    "properties": {
                        "confirmation": _evidence_schema("Exact affirmative quote from the latest confirmation that explicitly covers this item, or null."),
                        "scope": {"type": "string", "enum": ["required", "optional", "unspecified"]},
                        "scope_evidence": _evidence_schema("Exact quote explicitly establishing mandatory or optional product scope, or null."),
                        "title": {
                            "type": "string",
                            "description": (
                                "3-6 word noun phrase naming the capability (e.g. 'Appointment rescheduling' or 'Low-stock alert'), "
                                "in the thread language, no 'shall/phải', no id, no trailing punctuation."
                            ),
                        },
                        "kind": {
                            "type": "string",
                            "enum": ["functional", "quality", "constraint", "interface", "data"],
                            "description": "Primary architectural category of this atomic requirement.",
                        },
                        "statement": {
                            "type": "string",
                            "description": (
                                "Single unambiguous, verifiable statement of what is required, in the thread language, "
                                "written as a bare predicate that reads correctly after 'The system shall' (in "
                                "Vietnamese, after 'Hệ thống phải'): '<action> when <condition>', not 'if "
                                "<condition>, <action>' and not '<quantity> is <value>'."
                            ),
                        },
                        "categories": {
                            "type": "array",
                            "items": {
                                "type": "string",
                                "enum": list(FIXED_CATEGORIES),
                            },
                            "description": "Applicable quality and requirement tags.",
                        },
                        "rationale": {
                            "type": "string",
                            "description": (
                                "Business reason or purpose stated in the thread for this item, in the thread "
                                "language, written as what the product or its users need and why, never as who asked "
                                "for it (not 'the Customer prefers...' or 'the Domain Expert requires...')."
                            ),
                        },
                        "actors": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Human roles, client applications, or external systems involved.",
                        },
                        "priority": {
                            "type": "string",
                            "enum": ["must", "should", "could", "unknown"],
                            "description": "Criticality level stated in the thread.",
                        },
                        "states_modes": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Operational conditions where this item applies (e.g., normal, offline, error).",
                        },
                        "main_flow": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Ordered steps of the nominal interaction, if applicable.",
                        },
                        "exception_flows": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": ["condition", "behaviour", "source_rowids"],
                                "properties": {
                                    "condition": {"type": "string"},
                                    "behaviour": {"type": "string"},
                                    "source_rowids": {
                                        "type": "array",
                                        "items": {"type": "integer"},
                                    },
                                },
                            },
                            "description": "Exceptional or alternative behaviours.",
                        },
                        "interfaces": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": ["name", "purpose", "source_rowids"],
                                "properties": {
                                    "name": {"type": "string"},
                                    "purpose": {"type": "string"},
                                    "source_rowids": {
                                        "type": "array",
                                        "items": {"type": "integer"},
                                    },
                                },
                            },
                            "description": "External user, hardware, software or communication interfaces touched.",
                        },
                        "data_entities": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Domain data entities, attributes, or payloads created/read/updated.",
                        },
                        "constraints": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": ["text", "source_rowids"],
                                "properties": {
                                    "text": {"type": "string"},
                                    "source_rowids": {
                                        "type": "array",
                                        "items": {"type": "integer"},
                                    },
                                },
                            },
                            "description": "Specific business, legal, standard or performance constraints stated.",
                        },
                        "acceptance_criteria": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": ["given", "when", "then", "source_rowids"],
                                "properties": {
                                    "given": {"type": "string"},
                                    "when": {"type": "string"},
                                    "then": {"type": "string"},
                                    "source_rowids": {
                                        "type": "array",
                                        "items": {"type": "integer"},
                                    },
                                },
                            },
                            "description": "Testable conditions in Given/When/Then format.",
                        },
                        "verification_method": {
                            "type": "string",
                            "enum": ["test", "demonstration", "inspection", "analysis"],
                            "description": "Primary method to verify this requirement.",
                        },
                        "source_rowids": {
                            "type": "array",
                            "items": {"type": "integer"},
                            "description": "Database rowids [#rowid] of the thread utterances directly backing this item.",
                        },
                    },
                },
            },
        },
    }


def _evidence_schema(description: str) -> Dict[str, Any]:
    return {"description": description, "anyOf": [
        {"type": "object", "additionalProperties": False, "required": ["rowid", "quote"],
         "properties": {"rowid": {"type": "integer"}, "quote": {"type": "string"}}},
        {"type": "null"},
    ]}
