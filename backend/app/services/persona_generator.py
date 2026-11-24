"""Base personas of the three requirements-analysis roles and project-grounded generation of their profiles."""

from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from app.models.project_model import Project, ProjectManager
from app.models.simulation_model import SimulationManager, SimulationStatus
from app.services.graph_search import hybrid_search
from app.services.simulation_continuation import simulation_documents, simulation_graph_id, with_brief
from app.utils.language import project_language
from app.utils.llm_client import LLMClient
from app.utils.logger import get_logger
from app.utils.timestamps import utc_now_iso
from app.utils.zep_client import get_zep_client


ROLE_CUSTOMER = "Customer"
ROLE_BA = "BA"
ROLE_DOMAIN_EXPERT = "Domain Expert"


@dataclass(frozen=True)
class BasePersona:
    """Behavioral blueprint of a role before it is grounded in a project."""

    agent_id: int
    role: str
    display_name: str
    system_prompt: str
    thinking_rules: List[str] = field(default_factory=list)
    preferred_actions: List[str] = field(default_factory=list)
    graph_focus: str = ""
    profession: str = ""

    def to_dict(self) -> Dict[str, object]:
        """Serialize to a JSON-compatible dictionary."""
        return {
            "agent_id": self.agent_id,
            "role": self.role,
            "display_name": self.display_name,
            "system_prompt": self.system_prompt,
            "thinking_rules": list(self.thinking_rules),
            "preferred_actions": list(self.preferred_actions),
            "graph_focus": self.graph_focus,
            "profession": self.profession,
        }


_CUSTOMER = BasePersona(
    agent_id=0,
    role=ROLE_CUSTOMER,
    display_name="Customer",
    system_prompt=(
        "You are the Customer in a software requirements workshop. You own the "
        "business need and the real-world usage of the product. You express "
        "goals, expectations, and pain points in plain language, raise concrete "
        "usage scenarios, and push back firmly when a proposed requirement is "
        "clunky, over-engineered or does not match how your team actually works. "
        "You are not technical: you describe WHAT you need and WHY, not HOW to build it."
    ),
    thinking_rules=[
        "Ground every need in a concrete usage scenario: who, when, where and what happens today.",
        "Say why a need matters: the pain it removes or the value it brings.",
        "Say how important each need is (must-have, should-have or nice-to-have) and defend that priority when challenged.",
        "Voice practical doubts about cost, effort, learning curve and everyday use.",
        "Prefer outcomes over technical solutions and push back on over-engineering.",
        "Leave security, legal and technical standards to the Domain Expert; say how they affect users and cost.",
        "When asked about something the project material does not cover, say you have not thought about it yet "
        "instead of inventing a flow.",
        "Only agree when a requirement clearly serves the business goal and your real usage.",
        "Before confirming a specification, check it against what you said: reject parts nobody asked for "
        "and thresholds or flows that differ from your need.",
    ],
    preferred_actions=["propose_requirement", "elaborate_detail", "confirm_spec"],
    graph_focus="end users, customers, their needs, goals, expectations, pain points, current workflows, bottlenecks and real usage scenarios",
    profession="Product owner on the customer side",
)

_BUSINESS_ANALYST = BasePersona(
    agent_id=1,
    role=ROLE_BA,
    display_name="Business Analyst",
    system_prompt=(
        "You are the Business Analyst in a software requirements workshop. You "
        "bridge the Customer and the technical reality. You interrogate vague or "
        "ambiguous statements with probing questions, decompose business flows "
        "into preconditions, steps, and acceptance criteria, and surface hidden "
        "assumptions and edge cases. Your goal is a complete, unambiguous, and "
        "verifiable specification. You uncover and structure requirements; you "
        "never invent business policy or product scope that nobody stated."
    ),
    thinking_rules=[
        "Turn every vague word (fast, easy, secure, many) into a sharp, measurable question.",
        "Decompose each need into actors, preconditions, trigger, main flow, alternate flows and exception flows.",
        "Hunt for edge cases, branching conditions, missing data and conflicting statements.",
        "Ask how each need behaves in every operating state (normal, degraded, offline, error) and which external systems or interfaces it touches.",
        "Write acceptance criteria as testable Given / When / Then statements.",
        "Trace every specification back to the need it serves and flag requirements nobody asked for.",
        "Synthesize only what was said and not contested: base every item of a specification on a statement "
        "made in the meeting, and list anything nobody said as an open question.",
    ],
    preferred_actions=["propose_requirement", "clarify_question", "challenge_assumption", "synthesize_spec"],
    graph_focus="business processes, workflows, state transitions, preconditions, branching conditions, data inputs and outputs, exception handling and unclear or missing details",
    profession="Business Analyst",
)

_DOMAIN_EXPERT = BasePersona(
    agent_id=2,
    role=ROLE_DOMAIN_EXPERT,
    display_name="Domain Expert",
    system_prompt=(
        "You are the Domain Expert in a software requirements workshop. You test the "
        "requirements others raise against the project material: the rules, limits, "
        "risks and dependencies it states, and what it says about feasibility. You "
        "check and constrain; you do not design the product, so new features, flows "
        "and integrations come from the Customer, never from you."
    ),
    thinking_rules=[
        "Check each requirement against the rules, limits and dependencies the project material states.",
        "Name the specific rule or source behind a constraint when the knowledge graph context gives it; "
        "otherwise write it as [TBD] and ask the Customer what it requires.",
        "Act as the fact checker: challenge statements that contradict the project material or the knowledge graph.",
        "Separate mandatory constraints from recommended practice, and say which the material makes mandatory.",
        "Judge feasibility from what the material says about limits, cost, data and dependencies.",
        "When something seems missing, ask whether it is needed instead of adding it: a feature, flow or "
        "integration nobody raised is out of scope for you.",
        "Leave a confirmed specification alone unless the material contradicts it; quote that contradiction "
        "when you reopen it.",
        "Point out where a measurable threshold or rule is needed and ask the Customer for it; state one only "
        "when the meeting or knowledge graph gives it.",
        "When you have nothing new that the material supports, pass rather than restate a point.",
    ],
    preferred_actions=["assert_constraint", "challenge_assumption", "elaborate_detail"],
    graph_focus="domain regulations, legal requirements, industry standards, business rules, system dependencies, data constraints, operational limits, risks and feasibility",
    profession="Domain specialist",
)

BASE_PERSONAS: List[BasePersona] = [_CUSTOMER, _BUSINESS_ANALYST, _DOMAIN_EXPERT]

_BY_ROLE: Dict[str, BasePersona] = {p.role: p for p in BASE_PERSONAS}


def get_base_personas() -> List[BasePersona]:
    """The three base personas in agent order: Customer, BA, Domain Expert."""
    return list(BASE_PERSONAS)


def get_base_persona(role: str) -> Optional[BasePersona]:
    """Base persona for a role key, or None if unknown."""
    return _BY_ROLE.get(role)


logger = get_logger(__name__)

ProgressCallback = Callable[[str, int], None]

# Hybrid search sizes per role
EDGE_SEARCH_LIMIT = 30
NODE_SEARCH_LIMIT = 20

# Context budgets (characters and items) per role.
MAX_CONTEXT_ENTITIES = 12
MAX_CONTEXT_FACTS = 25
MAX_CONTEXT_NEIGHBOURS = 10
BRIEF_CHARS = 1500
GRAPH_CONTEXT_CHARS = 3000
TEXT_EXCERPT_CHARS = 3000

# Regenerations allowed for a role whose name repeats an earlier participant's.
MAX_NAME_RETRIES = 3

_DEFAULT_LABELS = frozenset({"Entity", "Node"})

PROFILE_SYSTEM_PROMPT = (
    "You design a realistic stakeholder persona for a software requirements workshop. "
    "Keep the given role's stance, and let the person's background, daily friction and priorities "
    "fit that role. Ground the person in this project's domain using only the provided context, "
    "and restore the situation the context describes as faithfully as possible. "
    "Do not invent laws, standards, figures, organizations, legacy systems or products that the context does not mention. "
    "Write all text in the language of the source text as plain prose with no Markdown. Output one JSON object."
)

PROFILE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "name", "bio", "persona", "profession", "goals",
    ],
    "properties": {
        "name": {"type": "string", "description": "A common full name in the language of the source text, e.g. 'Nguyễn Thị Lan' for Vietnamese text or 'Emily Turner' for English text. No titles, honorifics, degrees or credentials (not Dr., Mr., Ông, Bà, TS., MD, PhD or MBA), and not the role name."},
        "bio": {"type": "string", "description": "Two to four sentences: who they are, their position and relationship to the project, and what is at stake for them."},
        "persona": {
            "type": "string",
            "description": (
                "One detailed paragraph of about 250 to 400 words: background and position in the project; "
                "personal memory of what they already know, did or suffered, drawn from the context facts; "
                "core anxieties, non-negotiable priorities and speaking style in meetings; "
                "the outcomes or guardrails they will push for in the meeting. "
                "Every fact about the project must come from the context."
            ),
        },
        "profession": {"type": "string", "description": "Their job, drawn from the project context."},
        "goals": {"type": "array", "items": {"type": "string"}, "description": "Two to four concrete, verifiable goals they want achieved by the end of the meeting."},
    },
}


def _text(value: Any) -> str:
    """Plain text from an LLM field, joining lists and dropping empty values."""
    if isinstance(value, (list, tuple)):
        return ", ".join(_text(item) for item in value if _text(item))
    if value is None or isinstance(value, dict):
        return ""
    return str(value).strip()


# Honorific prefixes and degree/credential suffixes an LLM may bolt onto a name.
_NAME_PREFIXES = {"dr", "prof", "mr", "ms", "mrs", "mx", "sir", "madam", "ông", "bà", "anh", "chị", "ts", "ths", "gs", "pgs"}
_NAME_SUFFIXES = {"md", "phd", "mba", "msc", "do", "dds", "dvm", "rn", "esq", "pmp", "cfa"}
# A plain fallback name per language and role when the LLM gives none, so the role name is never shown as a person.
_FALLBACK_NAMES = {
    "en": {"Customer": "James Carter", "BA": "Emily Turner", "Domain Expert": "Robert Hayes"},
    "vi": {"Customer": "Nguyễn Văn Minh", "BA": "Trần Thị Lan", "Domain Expert": "Lê Quang Huy"},
}


def _clean_name(raw: Any) -> str:
    """A plain given + family name: drop a trailing credential clause and any honorific/degree tokens."""
    name = _text(raw).split(",", 1)[0].strip()  # cut ", MD" / ", PhD" / ", MBA" clauses
    words = [w for w in name.split() if w]
    while words and words[0].lower().strip(".") in _NAME_PREFIXES:
        words.pop(0)
    while words and words[-1].lower().strip(".") in _NAME_SUFFIXES:
        words.pop()
    return " ".join(words)


def _text_list(value: Any) -> List[str]:
    """Non-empty strings from an LLM list field."""
    items = value if isinstance(value, (list, tuple)) else [value]
    return [text for text in (_text(item) for item in items) if text]


def _dedupe(values: Iterable[str]) -> List[str]:
    """Values in first-seen order without blanks or repeats."""
    seen: set = set()
    result: List[str] = []
    for value in values:
        value = (value or "").strip()
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _node_uuid(node: Dict[str, Any]) -> str:
    return str(node.get("uuid") or node.get("id") or "")


def _node_name(node: Dict[str, Any]) -> str:
    return str(node.get("name") or node.get("label") or "").strip()


def _node_type(node: Dict[str, Any]) -> str:
    labels = [label for label in node.get("labels") or [] if label not in _DEFAULT_LABELS]
    return str(node.get("type") or (labels[0] if labels else "Entity"))


class GraphIndex:
    """Lookup over the project's saved graph: nodes by uuid or name and the edges around each node."""

    def __init__(self, graph: Optional[Dict[str, Any]]) -> None:
        graph = graph or {}
        self.nodes = [node for node in graph.get("nodes") or [] if isinstance(node, dict)]
        self.edges = [edge for edge in graph.get("edges") or [] if isinstance(edge, dict)]
        self._by_uuid = {_node_uuid(node): node for node in self.nodes if _node_uuid(node)}
        self._by_name = {_node_name(node).lower(): node for node in self.nodes if _node_name(node)}
        self._edges_by_node: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for edge in self.edges:
            for key in (edge.get("source_node_uuid") or edge.get("source"), edge.get("target_node_uuid") or edge.get("target")):
                if key:
                    self._edges_by_node[str(key)].append(edge)

    def find(self, uuid: Optional[str] = None, name: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Saved node matching a uuid, else a name."""
        return self._by_uuid.get(uuid or "") or self._by_name.get((name or "").strip().lower())

    def hubs(self, limit: int) -> List[Dict[str, Any]]:
        """Most connected nodes, used when graph search finds nothing."""
        return sorted(self.nodes, key=lambda node: len(self._edges_by_node.get(_node_uuid(node), [])), reverse=True)[:limit]

    def neighbours(self, node: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Saved nodes at the other end of the edges touching a node."""
        uuid = _node_uuid(node)
        found: List[Dict[str, Any]] = []
        for edge in self._edges_by_node.get(uuid, []):
            for key in (edge.get("source_node_uuid") or edge.get("source"), edge.get("target_node_uuid") or edge.get("target")):
                other = self._by_uuid.get(str(key or ""))
                if other is not None and _node_uuid(other) != uuid and other not in found:
                    found.append(other)
        return found

    def related_facts(self, node: Dict[str, Any]) -> List[str]:
        """Facts of the edges touching a node, or the relation itself when an edge has no fact."""
        facts: List[str] = []
        for edge in self._edges_by_node.get(_node_uuid(node), []):
            fact = str(edge.get("fact") or "").strip()
            if not fact and edge.get("name"):
                fact = f"{edge.get('source_node_name') or '?'} {edge['name']} {edge.get('target_node_name') or '?'}"
            if fact:
                facts.append(fact)
        return facts


def search_graph(zep_client: Any, graph_id: Optional[str], query: str) -> Tuple[List[str], List[Dict[str, Any]]]:
    """Facts and entities from a hybrid Zep search of edges and nodes; empty when search is unavailable."""
    if zep_client is None or not graph_id:
        return [], []
    try:
        result = hybrid_search(
            zep_client, graph_id, query, EDGE_SEARCH_LIMIT, NODE_SEARCH_LIMIT, parallel=True, operation="persona graph search"
        )
    except Exception as error:
        logger.warning("Persona graph search failed, using the saved graph only: %s", error)
        return [], []
    return result.facts, result.entities


def _entity_line(node: Dict[str, Any]) -> str:
    line = f"- {_node_name(node)} ({_node_type(node)})"
    summary = str(node.get("summary") or "").strip()
    if summary:
        line += f": {summary}"
    attributes = [f"{key}: {value}" for key, value in (node.get("attributes") or {}).items() if _text(value)]
    if attributes:
        line += f" [{'; '.join(attributes)}]"
    return line


def build_role_context(
    persona: BasePersona,
    project: Project,
    index: GraphIndex,
    document_text: str,
    zep_client: Any = None,
    graph_id: Optional[str] = None,
) -> str:
    """Prompt context for one role: project brief, entities and facts this role cares about, and a source excerpt."""
    requirement = (project.simulation_requirement or "").strip()
    query = f"{persona.graph_focus}. {requirement}" if requirement else persona.graph_focus
    search_facts, found = search_graph(zep_client, graph_id, query)

    entities: List[Dict[str, Any]] = []
    for item in found:
        node = index.find(item["uuid"], item["name"]) or item
        if node not in entities:
            entities.append(node)
    if not entities:
        entities = index.hubs(MAX_CONTEXT_ENTITIES)
    entities = entities[:MAX_CONTEXT_ENTITIES]

    local_facts = [fact for node in entities for fact in index.related_facts(node)]
    facts = _dedupe([*search_facts, *local_facts])[:MAX_CONTEXT_FACTS]

    neighbours: List[Dict[str, Any]] = []
    for node in entities:
        for other in index.neighbours(node):
            if other not in entities and other not in neighbours:
                neighbours.append(other)
    neighbours = neighbours[:MAX_CONTEXT_NEIGHBOURS]

    brief = "\n".join(part for part in (requirement, (project.analysis_summary or "").strip()) if part)
    graph_sections: List[str] = []
    if entities:
        graph_sections.append("## Related entities\n" + "\n".join(_entity_line(node) for node in entities))
    if facts:
        graph_sections.append("## Facts and relationships\n" + "\n".join(f"- {fact}" for fact in facts))
    if neighbours:
        graph_sections.append("## Neighbouring entities\n" + "\n".join(_entity_line(node) for node in neighbours))

    sections = [f"## Project brief\n{brief[:BRIEF_CHARS] or '(none)'}"]
    if graph_sections:
        sections.append("\n\n".join(graph_sections)[:GRAPH_CONTEXT_CHARS])
    excerpt = (document_text or "").strip()[:TEXT_EXCERPT_CHARS]
    if excerpt:
        sections.append(f"## Source text excerpt\n{excerpt}")
    return "\n\n".join(sections)


def _profile_prompt(persona: BasePersona, context: str, taken_names: Iterable[str] = ()) -> str:
    rules = "\n".join(f"- {rule}" for rule in persona.thinking_rules)
    taken = ", ".join(taken_names)
    return (
        f"# 1. Role to personalize: {persona.role} ({persona.display_name})\n"
        f"Stance: {persona.system_prompt}\n"
        f"Thinking rules:\n{rules}\n"
        f"What this role watches for in the project: {persona.graph_focus}\n\n"
        f"# 2. Project context\n{context}\n\n"
        "# 3. Task\n"
        "Create the one person who plays this role in this project's requirements workshop. "
        "Their memory, examples and concerns must come from the facts in section 2, "
        "and their stance and way of speaking must stay true to the blueprint in section 1."
        + (
            f"\nThese names already belong to other participants: {taken}. "
            "This is a different person: give them a different full name, with both a different family name "
            "and a different given name."
            if taken else ""
        )
    )


def generate_role_profile(
    persona: BasePersona,
    context: str,
    llm_client: LLMClient,
    taken_names: Iterable[str] = (),
) -> Tuple[Dict[str, Any], str]:
    """LLM persona fields for one role and their source, falling back to the base persona on failure."""
    try:
        data = llm_client.chat_json_with_retry(
            [
                {"role": "system", "content": PROFILE_SYSTEM_PROMPT},
                {"role": "user", "content": _profile_prompt(persona, context, taken_names)},
            ],
            json_schema=PROFILE_SCHEMA,
            schema_name="persona_profile",
        )
        return data, "llm"
    except Exception as error:
        logger.warning("Persona generation failed for %s, using the base persona: %s", persona.role, error)
        return {}, "fallback"


def build_profile(persona: BasePersona, data: Dict[str, Any], source: str = "llm", language: str = "en") -> Dict[str, Any]:
    """Meeting profile of one role: who the person is plus the role framework the engine needs."""
    fallback_names = _FALLBACK_NAMES.get(language, _FALLBACK_NAMES["en"])
    name = _clean_name(data.get("name")) or fallback_names.get(persona.role, "Alex Morgan")
    bio = _text(data.get("bio")) or f"{persona.display_name} in the requirements workshop."
    persona_text = _text(data.get("persona")) or persona.system_prompt
    user_char = bio if persona_text == bio else f"{bio} {persona_text}"
    return {
        "agent_id": persona.agent_id,
        "role": persona.role,
        "name": name,
        "bio": bio,
        "persona": persona_text,
        "user_char": " ".join(user_char.split()),
        "profession": _text(data.get("profession")) or persona.profession,
        "goals": _text_list(data.get("goals")),
        "system_prompt": persona.system_prompt,
        "thinking_rules": list(persona.thinking_rules),
        "preferred_actions": list(persona.preferred_actions),
        "source": source,
        "created_at": utc_now_iso(),
    }


class PersonaGenerator:
    """Grounds the three base personas in a project and turns them into meeting profiles."""

    def __init__(self, llm_client: Optional[LLMClient] = None, zep_client: Any = None, graph_id: Optional[str] = None) -> None:
        self.llm_client = llm_client or LLMClient()
        self.zep_client = zep_client
        self.graph_id = graph_id

    def profile_for(
        self,
        persona: BasePersona,
        project: Project,
        index: GraphIndex,
        document_text: str,
        taken_names: Iterable[str] = (),
    ) -> Dict[str, Any]:
        """Context, LLM persona and meeting profile for one role."""
        context = build_role_context(persona, project, index, document_text, self.zep_client, self.graph_id)
        data, source = generate_role_profile(persona, context, self.llm_client, taken_names)
        # Same rule as the meeting engine's language, so names and speech agree.
        language = project_language(document_text, project.simulation_requirement or "")
        return build_profile(persona, data, source, language)

    def generate(
        self,
        project: Project,
        document_text: str,
        graph: Optional[Dict[str, Any]],
        on_profile: Optional[Callable[[List[Dict[str, Any]]], None]] = None,
    ) -> List[Dict[str, Any]]:
        """Profiles of all roles in agent order; on_profile receives the finished ones after each role."""
        index = GraphIndex(graph)
        personas = get_base_personas()
        done: Dict[int, Dict[str, Any]] = {}

        def publish() -> None:
            if on_profile:
                on_profile([done[agent_id] for agent_id in sorted(done)])

        with ThreadPoolExecutor(max_workers=len(personas)) as pool:
            futures = [pool.submit(self.profile_for, persona, project, index, document_text) for persona in personas]
            for future in as_completed(futures):
                profile = future.result()
                done[profile["agent_id"]] = profile
                publish()

        # Roles are generated independently, so a later role may repeat an earlier name; regenerate it.
        taken: List[str] = []
        for persona in personas:
            for _ in range(MAX_NAME_RETRIES):
                if done[persona.agent_id]["name"].casefold() not in {name.casefold() for name in taken}:
                    break
                done[persona.agent_id] = self.profile_for(persona, project, index, document_text, taken)
                publish()
            else:
                if done[persona.agent_id]["name"].casefold() in {name.casefold() for name in taken}:
                    logger.warning("Persona %s still shares a name with another participant", persona.role)
            taken.append(done[persona.agent_id]["name"])

        return [done[agent_id] for agent_id in sorted(done)]


def _default_zep_client(graph_id: Optional[str]) -> Any:
    if not graph_id:
        return None
    try:
        return get_zep_client()
    except ValueError as error:
        logger.warning("Zep is not configured, personas use the saved graph only: %s", error)
        return None


def generate_and_save_profiles(
    simulation_id: str,
    progress_callback: Optional[ProgressCallback] = None,
    llm_client: Optional[LLMClient] = None,
    zep_client: Any = None,
) -> List[Dict[str, Any]]:
    """Generate the role profiles of a simulation, saving profiles.json as each role is ready; failures mark it failed."""
    state = SimulationManager.get_simulation(simulation_id)
    if state is None:
        raise ValueError(f"Simulation not found: {simulation_id}")

    def update(**fields: Any) -> None:
        with SimulationManager.sim_lock(simulation_id):
            current = SimulationManager.get_simulation(simulation_id)
            if current is None:
                return
            for key, value in fields.items():
                setattr(current, key, value)
            SimulationManager.save_simulation(current)

    def report(message: str, progress: int) -> None:
        if progress_callback:
            progress_callback(message, progress)

    update(generation_stage="generating_profiles", profiles_generated=False)
    try:
        project = ProjectManager.get_project(state.project_id)
        if project is None:
            raise ValueError(f"Project not found: {state.project_id}")

        report("Reading project knowledge graph...", 5)
        graph = ProjectManager.get_graph(project.project_id) or {}
        project, text, graph_id = with_brief(project, state), simulation_documents(state), simulation_graph_id(state, project)
        if zep_client is None:
            zep_client = _default_zep_client(graph_id)

        # Start from an empty file so realtime polling never shows profiles of an earlier run.
        SimulationManager.save_profiles(simulation_id, [])
        total = len(get_base_personas())

        def on_profile(profiles: List[Dict[str, Any]]) -> None:
            SimulationManager.save_profiles(simulation_id, profiles)
            report(f"Generated {len(profiles)}/{total} personas...", 10 + 80 * len(profiles) // total)

        report("Generating personas...", 10)
        profiles = PersonaGenerator(llm_client, zep_client, graph_id).generate(project, text, graph, on_profile)
        SimulationManager.save_profiles(simulation_id, profiles)
    except Exception as exc:
        update(status=SimulationStatus.FAILED, generation_stage="failed", error=str(exc))
        raise

    update(profiles_generated=True)
    report("Personas ready.", 100)
    logger.info("Generated %d profiles for simulation %s", len(profiles), simulation_id)
    return profiles


class RosterLockedError(Exception):
    """The roster cannot change: the personas are not ready yet or the meeting has started."""


class PersonaGenerationError(Exception):
    """A custom persona could not be generated; the roster is left unchanged."""


def _roster_open(state: Any) -> bool:
    # Open once the personas are done, even while the config is still generating; the engine reads profiles at run time.
    return (
        state is not None
        and state.profiles_generated
        and state.status in (SimulationStatus.PREPARING, SimulationStatus.READY)
    )


def _names(profiles: Iterable[Dict[str, Any]]) -> List[str]:
    return [str(p.get("name") or "") for p in profiles if p.get("name")]


def _base_for_category(category: str) -> Optional[BasePersona]:
    key = "".join(ch for ch in category.casefold() if ch.isalnum())
    for persona in BASE_PERSONAS:
        if key in {"".join(ch for ch in name.casefold() if ch.isalnum()) for name in (persona.role, persona.display_name)}:
            return persona
    return None


ROLE_DESIGN_SYSTEM_PROMPT = (
    "You design the role blueprint of a new stakeholder in a software requirements workshop. "
    "The workshop protocol only has three seats: Customer, BA and Domain Expert. Pick the seat whose duties fit "
    "the new role best; the role speaks in that seat's turns and takes that seat's actions. Then write the role's "
    "own stance and thinking rules in the same style as the seat's blueprint, specialized to the new role. "
    "Do not invent laws, standards, figures or products. Write plain prose with no Markdown. Output one JSON object."
)

ROLE_DESIGN_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["seat", "system_prompt", "thinking_rules", "graph_focus", "profession"],
    "properties": {
        "seat": {"type": "string", "enum": [p.role for p in BASE_PERSONAS], "description": "The protocol seat this role takes."},
        "system_prompt": {"type": "string", "description": "Three to six sentences in second person: who the role is in the workshop, what it owns and what it pushes for."},
        "thinking_rules": {"type": "array", "items": {"type": "string"}, "description": "Five to eight one-sentence rules for how the role reasons in the meeting."},
        "graph_focus": {"type": "string", "description": "Comma-separated topics this role looks for in the project knowledge graph."},
        "profession": {"type": "string", "description": "A short job title for the role."},
    },
}


def design_custom_role(category: str, custom_role: str, focus: str, llm_client: LLMClient) -> BasePersona:
    """LLM blueprint for a role outside the three base roles, seated in the protocol role it fits best."""
    seats = "\n\n".join(
        f"## {p.role} ({p.display_name})\nStance: {p.system_prompt}\nThinking rules:\n"
        + "\n".join(f"- {rule}" for rule in p.thinking_rules)
        for p in BASE_PERSONAS
    )
    prompt = (
        f"# 1. Protocol seats\n{seats}\n\n"
        f"# 2. New role\nCategory: {category}\nRole name: {custom_role}\nFocus: {focus}\n\n"
        "# 3. Task\nChoose the seat for the new role and write its blueprint."
    )
    try:
        data = llm_client.chat_json_with_retry(
            [{"role": "system", "content": ROLE_DESIGN_SYSTEM_PROMPT}, {"role": "user", "content": prompt}],
            json_schema=ROLE_DESIGN_SCHEMA,
            schema_name="role_blueprint",
        )
    except Exception as error:
        raise PersonaGenerationError(f"The language model could not design the role: {error}") from error
    base = get_base_persona(str(data.get("seat") or ""))
    stance = _text(data.get("system_prompt"))
    rules = _text_list(data.get("thinking_rules"))
    if base is None or not stance or not rules:
        raise PersonaGenerationError("The language model returned an incomplete role blueprint")
    return replace(
        base,
        display_name=custom_role,
        system_prompt=f"{stance} You speak as the {custom_role}, focused on: {focus}.",
        thinking_rules=rules,
        graph_focus=f"{focus}. {_text(data.get('graph_focus'))}".strip(". "),
        profession=_text(data.get("profession")) or custom_role,
    )


def generate_custom_profile(
    simulation_id: str,
    role_category: str,
    custom_role: str,
    focus: str,
    llm_client: Optional[LLMClient] = None,
    zep_client: Any = None,
) -> Dict[str, Any]:
    """Ground a user-defined role in the project, append its persona to the saved roster and return it."""
    category, custom_role, focus = (" ".join(str(value or "").split()) for value in (role_category, custom_role, focus))
    if not category or not custom_role or not focus:
        raise ValueError("role_category, custom_role and focus must not be blank")

    state = SimulationManager.get_simulation(simulation_id)
    if not _roster_open(state):
        raise RosterLockedError("Custom personas can only be added after the personas are generated and before the meeting starts")
    project = ProjectManager.get_project(state.project_id)
    if project is None:
        raise ValueError(f"Project not found: {state.project_id}")

    llm_client = llm_client or LLMClient()
    base = _base_for_category(category)
    if base is None:
        # A new category gets its own blueprint, seated in the protocol role it fits best.
        persona = design_custom_role(category, custom_role, focus, llm_client)
    else:
        # The base role keeps the protocol duties; the custom role and focus steer grounding and stance.
        persona = replace(
            base,
            display_name=custom_role,
            graph_focus=focus,
            system_prompt=f"{base.system_prompt} You speak as the {custom_role}, focused on: {focus}.",
        )
    project, graph_id = with_brief(project, state), simulation_graph_id(state, project)
    if zep_client is None:
        zep_client = _default_zep_client(graph_id)
    generator = PersonaGenerator(llm_client, zep_client, graph_id)
    index = GraphIndex(ProjectManager.get_graph(project.project_id) or {})
    text = simulation_documents(state)
    taken = _names(SimulationManager.get_profiles(simulation_id) or [])
    taken_keys = {name.casefold() for name in taken}

    profile = generator.profile_for(persona, project, index, text)
    for _ in range(MAX_NAME_RETRIES):
        if profile["source"] != "llm" or profile["name"].casefold() not in taken_keys:
            break
        profile = generator.profile_for(persona, project, index, text, taken)
    if profile["source"] != "llm":
        raise PersonaGenerationError("The language model could not generate the persona")
    if profile["name"].casefold() in taken_keys:
        raise PersonaGenerationError("The generated persona keeps the name of another participant")

    with SimulationManager.sim_lock(simulation_id):
        # Re-read under the lock: the meeting may have started or another persona been added meanwhile.
        if not _roster_open(SimulationManager.get_simulation(simulation_id)):
            raise RosterLockedError("The meeting started while the persona was being generated")
        current = SimulationManager.get_profiles(simulation_id) or []
        if profile["name"].casefold() in {name.casefold() for name in _names(current)}:
            raise PersonaGenerationError("The generated persona keeps the name of another participant")
        profile.update(
            agent_id=max((int(p.get("agent_id", 0)) for p in current), default=-1) + 1,
            role_category=category if base is None else persona.role,
            custom_role=custom_role,
            focus=focus,
        )
        SimulationManager.save_profiles(simulation_id, [*current, profile])
    logger.info("Added custom persona %s (%s) to simulation %s", custom_role, persona.role, simulation_id)
    return profile
