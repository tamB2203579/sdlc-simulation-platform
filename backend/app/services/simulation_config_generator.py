"""LLM-driven simulation config for requirements-analysis meetings."""

from __future__ import annotations

import logging
import re
from typing import Any, Callable, Dict, List, Optional

from app.config import Config
from app.services.meeting.srs import TURNS_PER_ROUND
from app.models.project_model import ProjectManager
from app.models.simulation_config_model import (
    EventConfig,
    RoundConfig,
    SeedPost,
    SimulationParameters,
)
from app.models.simulation_model import DEFAULT_AGENTS, SimulationManager, SimulationStatus
from app.services.persona_generator import get_base_persona
from app.services.simulation_continuation import simulation_brief, simulation_documents, simulation_graph_id
from app.utils.llm_client import LLMClient, LLMResponseError
from app.utils.timestamps import utc_now_iso

logger = logging.getLogger(__name__)

MAX_HOT_TOPICS = 8
COMPLEXITY_LEVELS = ("low", "medium", "high")

# Context budgets (characters), truncated per generation step.
MAX_CONTEXT_LENGTH = 20000
ROUND_CONTEXT_LENGTH = 10000
EVENT_CONTEXT_LENGTH = 8000
ENTITIES_PER_TYPE_DISPLAY = 20
ENTITY_SUMMARY_LENGTH = 300

# Normalized role -> accepted normalized aliases for SDLC deliberation roles.
ROLE_ALIASES: Dict[str, List[str]] = {
    "customer": ["customer", "client", "user", "enduser", "productowner", "stakeholder"],
    "ba": ["ba", "businessanalyst", "analyst"],
    "domainexpert": ["domainexpert", "expert", "sme", "subjectmatterexpert"],
}


def normalize_role(value: Any) -> str:
    """Lowercase a role name and drop non-alphanumerics ("Domain Expert" -> "domainexpert")."""
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def agent_role(agent: Dict[str, Any]) -> str:
    """Role label of an agent, accepting the profile key variants role/entity_type/type."""
    return str(agent.get("role") or agent.get("entity_type") or agent.get("type") or "").strip()


def role_group(normalized: str) -> Optional[str]:
    """Canonical alias group a normalized role belongs to, if any."""
    for key, aliases in ROLE_ALIASES.items():
        if normalized == key or normalized in aliases:
            return key
    return None


def _roles(agents: Optional[List[Dict[str, Any]]]) -> List[str]:
    """Distinct agent roles in order, or the default roles when no agent names one."""
    roles: List[str] = []
    for agent in agents or []:
        if isinstance(agent, dict):
            role = agent_role(agent)
            if role and role not in roles:
                roles.append(role)
    return roles or [agent["role"] for agent in DEFAULT_AGENTS]


def _role_concerns(roles: List[str]) -> str:
    """One line per role with what it watches for, taken from its base persona when one exists."""
    lines = []
    for role in roles:
        persona = get_base_persona(role)
        lines.append(f"- {role}: {persona.graph_focus}" if persona and persona.graph_focus else f"- {role}")
    return "\n".join(lines)


def _round_bands(min_rounds: int, max_rounds: int) -> str:
    """Round ranges for low, medium and high complexity, splitting the allowed range in thirds."""
    third = (max_rounds - min_rounds) // 3
    if third < 1:
        return ""
    low_top, high_start = min_rounds + third, max_rounds - third
    return (
        f"Calibrate against these bands: low complexity {min_rounds}-{low_top} rounds, medium "
        f"{low_top + 1}-{high_start - 1}, high {high_start}-{max_rounds}. Set complexity to the band your "
        "round count falls in. "
    )


def _round_config_schema(min_rounds: int, limit_rounds: int) -> Dict[str, Any]:
    """Structured-output schema for the round estimate."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["recommended_rounds", "complexity", "reasoning"],
        "properties": {
            "recommended_rounds": {
                "type": "integer",
                "description": f"Deliberation rounds needed, from {min_rounds} to {limit_rounds}.",
            },
            "complexity": {"type": "string", "enum": list(COMPLEXITY_LEVELS)},
            "reasoning": {
                "type": "string",
                "description": "Short justification for the round count.",
            },
        },
    }


def _event_config_schema(roles: List[str]) -> Dict[str, Any]:
    """Structured-output schema for the round-0 seed posts and discussion themes."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["hot_topics", "narrative_direction", "initial_posts", "reasoning"],
        "properties": {
            "hot_topics": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    f"Meeting agenda of up to {MAX_HOT_TOPICS} requirement areas covering every module and "
                    "feature area in the brief and knowledge graph."
                ),
            },
            "narrative_direction": {
                "type": "string",
                "description": (
                    "How the workshop should unfold in 2-4 sentences: the assumption the opening posts "
                    "start from, the areas the roles must reach agreement on, and the outcome the meeting "
                    "should reach."
                ),
            },
            "initial_posts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["content", "poster_type", "agenda_topic", "priority"],
                    "properties": {
                        "content": {
                            "type": "string",
                            "description": (
                                "A requirement statement in the poster role's own words, plain prose, "
                                "opening the thread named in agenda_topic and leaving a detail open for the other roles."
                            ),
                        },
                        "poster_type": {"type": "string", "enum": roles},
                        "agenda_topic": {
                            "type": "string",
                            "description": "The hot_topics entry this statement opens, copied exactly as written there.",
                        },
                        "priority": {
                            "type": "string",
                            "enum": ["must", "should", "could"],
                            "description": "Priority of this opening requirement: must, should, or could.",
                        },
                    },
                },
            },
            "reasoning": {
                "type": "string",
                "description": "Short rationale for the chosen statements and areas.",
            },
        },
    }


class SimulationConfigGenerator:
    """Generates simulation round configurations and seed requirement proposals using LiteLLM."""

    MAX_HOT_TOPICS = MAX_HOT_TOPICS

    def __init__(self, llm_client: Optional[LLMClient] = None) -> None:
        self.llm_client = llm_client or LLMClient()

    def _summarize_entities(self, entities: List[Dict[str, Any]]) -> str:
        """Group entities by type with a short summary per entity."""
        by_type: Dict[str, List[Dict[str, Any]]] = {}
        for entity in entities:
            if not isinstance(entity, dict):
                continue
            name = str(entity.get("name") or entity.get("label") or "").strip()
            if not name:
                continue
            etype = str(entity.get("type") or "Entity")
            by_type.setdefault(etype, []).append(entity)

        lines: List[str] = []
        for etype, items in sorted(by_type.items()):
            lines.append(f"### {etype} ({len(items)})")
            for entity in items[:ENTITIES_PER_TYPE_DISPLAY]:
                name = str(entity.get("name") or entity.get("label")).strip()
                summary = str(entity.get("summary") or "").strip()
                if len(summary) > ENTITY_SUMMARY_LENGTH:
                    summary = summary[:ENTITY_SUMMARY_LENGTH] + "..."
                lines.append(f"- {name}: {summary}" if summary else f"- {name}")
            if len(items) > ENTITIES_PER_TYPE_DISPLAY:
                lines.append(f"  ... and {len(items) - ENTITIES_PER_TYPE_DISPLAY} more")
        return "\n".join(lines)

    def _build_context(
        self,
        requirement: str,
        document_text: Optional[str],
        entities: Optional[List[Dict[str, Any]]],
    ) -> str:
        """Merge requirement, entity summaries, then document text into the remaining budget."""
        parts: List[str] = []
        clean_req = (requirement or "").strip()
        if clean_req:
            parts.append(f"## Simulation Requirement & Objective\n{clean_req}")

        entity_summary = self._summarize_entities(entities or [])
        if entity_summary:
            parts.append(f"## Knowledge Graph Key Entities\n{entity_summary}")

        cleaned_doc = (document_text or "").strip()
        remaining = MAX_CONTEXT_LENGTH - sum(len(p) for p in parts) - 500
        if cleaned_doc and remaining > 0:
            snippet = cleaned_doc[:remaining]
            if len(cleaned_doc) > remaining:
                snippet += "\n... [Remaining text truncated for brevity]"
            parts.append(f"## Source Specification Excerpts\n{snippet}")

        return "\n\n".join(parts)

    def _generate_round_config(
        self,
        context: str,
        document_text: Optional[str],
        entities: Optional[List[Dict[str, Any]]],
        agents: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Estimate optimal meeting rounds and complexity, falling back to heuristic on error."""
        min_r = Config.SIMULATION_MIN_ROUNDS
        max_r = Config.SIMULATION_MAX_ROUNDS
        role_list = ", ".join(_roles(agents))

        system_prompt = (
            f"Estimate how many rounds a requirements-analysis meeting between these roles: {role_list} "
            f"needs to specify this software project ({min_r} to {max_r}). "
            f"A round has up to {TURNS_PER_ROUND} sequential turns. Each turn advances one task on one "
            "requirement or opens an agenda topic. Account for clarification, a need-holder response, expert "
            "review when applicable, drafting and confirmation. Weigh four factors from the context: functional "
            "breadth (modules, user roles, workflows), density of business rules and constraints, "
            "external integrations and failure states, and how many needs are vague, lack thresholds or "
            "conflict and so take several rounds of negotiation. Count from the context, including the "
            "entity counts per type in the knowledge graph section, rather than guessing. "
            + _round_bands(min_r, max_r)
            + "Most projects are not high complexity: do not default to the middle or the top of the range. "
            "The count is a base budget. The meeting may stop when work is done or blocked, and may use extra "
            "rounds while work remains. In reasoning, name the factors that decided the count."
        )

        try:
            res = self.llm_client.chat_json_with_retry(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": context[:ROUND_CONTEXT_LENGTH]},
                ],
                json_schema=_round_config_schema(min_r, max_r),
                schema_name="round_config",
            )

            # Enforce range and enum here too; not every provider applies schema constraints strictly.
            rounds = res.get("recommended_rounds")
            if not isinstance(rounds, int) or isinstance(rounds, bool):
                rounds = Config.OASIS_DEFAULT_MAX_ROUNDS
            complexity = res.get("complexity")
            if complexity not in COMPLEXITY_LEVELS:
                complexity = "medium"

            return {
                "recommended_rounds": max(min_r, min(max_r, rounds)),
                "complexity": complexity,
                "reasoning": str(res.get("reasoning") or "").strip()
                or "Estimated by LLM requirements complexity analysis.",
            }

        except Exception as exc:
            logger.warning("LLM round config generation failed, falling back to heuristic: %s", exc)
            return self._heuristic_round_config(document_text, entities)

    def _heuristic_round_config(
        self,
        document_text: Optional[str],
        entities: Optional[List[Dict[str, Any]]],
    ) -> Dict[str, Any]:
        """Deterministic heuristic fallback when LLM round estimation fails."""
        text_len = len(document_text or "")
        entity_count = len(entities or [])
        min_r = Config.SIMULATION_MIN_ROUNDS
        max_r = Config.SIMULATION_MAX_ROUNDS

        if entity_count >= 20 or text_len >= 8000:
            comp = "high"
            rounds = min(max_r, 12)
        elif entity_count >= 8 or text_len >= 2500:
            comp = "medium"
            rounds = min(max_r, 8)
        else:
            comp = "low"
            rounds = max(min_r, 5)

        return {
            "recommended_rounds": rounds,
            "complexity": comp,
            "reasoning": (
                f"Heuristic fallback estimation based on document size ({text_len} chars) "
                f"and {entity_count} extracted entities."
            ),
        }

    def _generate_event_config(
        self,
        context: str,
        agents: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Generate seed requirement proposals (initial_posts) and deliberation themes."""
        roles = _roles(agents)
        role_list = ", ".join(f'"{r}"' for r in roles)

        system_prompt = (
            "Write the opening of a requirements-analysis workshop between AI agents playing "
            "requirements-analysis roles. The project context is domain knowledge, not the participants.\n"
            f"Any of these roles may open the discussion: {role_list}.\n"
            "1. hot_topics: the meeting agenda, one topic per module and feature area in the brief and "
            f"knowledge graph, capped at {MAX_HOT_TOPICS}. Topics must not overlap, and each names a "
            "concrete module or workflow of this project, not a generic theme such as Security or User Interface.\n"
            "2. narrative_direction: how the workshop should unfold, in 2-4 plain sentences. State the "
            "assumption the opening posts start from, the areas where the roles must reach agreement "
            "(scope, behaviour in abnormal states, constraints and thresholds, external systems), and the "
            "outcome the meeting should reach. Describe the discussion rather than the product: do not "
            "restate the opening posts, and do not assert facts the brief or knowledge graph does not "
            "support.\n"
            "3. initial_posts: 3 or 4 opening seed posts that start the workshop, each on a different "
            "functional area and tagged with its agenda_topic, copied character for character from "
            "hot_topics, leaving the remaining topics to be raised during the workshop. Each post is a "
            "requirement-related statement its role voices from its own perspective, in plain prose with "
            "no Markdown, and it opens a thread that narrative_direction expects the meeting to settle. "
            "Each post speaks only from its own role's concerns listed below and never takes over another "
            "role's responsibility, and no post adds scope that the brief or knowledge graph does not "
            "support. A post opens the topic and does not settle it: "
            "leave a detail open, such as a threshold, an exception or an owner, that another role can "
            "question next.\n"
            f"Role concerns:\n{_role_concerns(roles)}\n"
            "Write all text in the language of the source text; keep poster_type exactly as listed."
        )

        res = self.llm_client.chat_json_with_retry(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": context[:EVENT_CONTEXT_LENGTH]},
            ],
            json_schema=_event_config_schema(roles),
            schema_name="event_config",
        )

        hot_topics = [
            topic.strip()
            for topic in res.get("hot_topics") or []
            if isinstance(topic, str) and topic.strip()
        ][:MAX_HOT_TOPICS]

        initial_posts: List[Dict[str, Any]] = []
        for post in res.get("initial_posts") or []:
            if not isinstance(post, dict):
                continue
            content = str(post.get("content") or "").strip()
            if not content:
                continue
            poster_type = post.get("poster_type")
            if poster_type not in roles:
                if poster_type:
                    logger.warning(
                        "Seed post by unknown role '%s' reassigned to '%s'",
                        poster_type,
                        roles[0],
                    )
                poster_type = roles[0]
            raw_topic = str(post.get("agenda_topic") or "").strip()
            agenda_topic = raw_topic if raw_topic in hot_topics else "other"
            raw_priority = str(post.get("priority") or "").lower().strip()
            priority = raw_priority if raw_priority in ("must", "should", "could") else "should"
            initial_posts.append({
                "content": content,
                "poster_type": poster_type,
                "agenda_topic": agenda_topic,
                "priority": priority,
            })

        if not initial_posts:
            raise LLMResponseError("LLM returned no usable initial_posts")

        return {
            "hot_topics": hot_topics,
            "narrative_direction": str(res.get("narrative_direction") or "").strip(),
            "initial_posts": initial_posts,
            "reasoning": str(res.get("reasoning") or "").strip(),
        }

    @staticmethod
    def assign_initial_post_agents(
        initial_posts: List[Dict[str, Any]],
        agents: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Map poster_type to an agent_id (exact role, then alias group, then first agent) and number posts seed_1, seed_2..."""
        agents_by_role: Dict[str, List[int]] = {}
        agents_by_group: Dict[str, List[int]] = {}
        first_agent_id: Optional[int] = None

        for agent in agents or []:
            if not isinstance(agent, dict):
                continue
            aid = agent.get("agent_id")
            if not isinstance(aid, int) or isinstance(aid, bool):
                continue
            if first_agent_id is None:
                first_agent_id = aid
            norm = normalize_role(agent_role(agent))
            if not norm:
                continue
            agents_by_role.setdefault(norm, []).append(aid)
            group = role_group(norm)
            if group:
                agents_by_group.setdefault(group, []).append(aid)

        fallback_id = first_agent_id if first_agent_id is not None else 0

        used: Dict[str, int] = {}

        def _pick(key: str, pool: List[int]) -> int:
            idx = used.get(key, 0)
            used[key] = idx + 1
            return pool[idx % len(pool)]

        assigned: List[Dict[str, Any]] = []
        for index, item in enumerate(initial_posts, start=1):
            content = str(item.get("content", "")).strip()
            poster_type = str(item.get("poster_type") or "").strip()
            norm = normalize_role(poster_type)
            group = role_group(norm)

            if norm in agents_by_role:
                poster_agent_id = _pick(f"role:{norm}", agents_by_role[norm])
            elif group and agents_by_group.get(group):
                poster_agent_id = _pick(f"group:{group}", agents_by_group[group])
            else:
                logger.warning(
                    "No agent matches poster_type '%s'; falling back to agent %s",
                    poster_type,
                    fallback_id,
                )
                poster_agent_id = fallback_id

            assigned.append({
                "post_id": f"seed_{index}",
                "content": content,
                "poster_type": poster_type,
                "poster_agent_id": poster_agent_id,
                "agenda_topic": str(item.get("agenda_topic") or "").strip(),
                "priority": str(item.get("priority") or "should").strip(),
            })

        return assigned

    def generate_config(
        self,
        simulation_id: str,
        project_id: str,
        graph_id: Optional[str],
        requirement: str,
        document_text: Optional[str],
        entities: Optional[List[Dict[str, Any]]],
        agents: List[Dict[str, Any]],
        progress_callback: Optional[Callable[[str, int], None]] = None,
    ) -> SimulationParameters:
        """Execute end-to-end generation of simulation configuration."""
        if progress_callback:
            progress_callback("Analyzing requirements context and graph entities...", 10)

        context = self._build_context(requirement, document_text, entities)

        if progress_callback:
            progress_callback("Estimating deliberation rounds and complexity...", 40)

        round_config = self._generate_round_config(context, document_text, entities, agents)

        if progress_callback:
            progress_callback("Generating seed requirements proposals and deliberation themes...", 80)

        raw_event_config = self._generate_event_config(context, agents)

        assigned_posts = self.assign_initial_post_agents(
            raw_event_config["initial_posts"],
            agents=agents,
        )

        reasoning_parts = [f"Rounds: {round_config.get('reasoning', '')}"]
        if raw_event_config.get("reasoning"):
            reasoning_parts.append(f"Seeds: {raw_event_config['reasoning']}")

        now = utc_now_iso()
        params = SimulationParameters(
            simulation_id=simulation_id,
            project_id=project_id,
            graph_id=graph_id,
            simulation_requirement=requirement,
            round_config=RoundConfig(**round_config),
            event_config=EventConfig(
                initial_posts=[SeedPost(**post) for post in assigned_posts],
                hot_topics=raw_event_config["hot_topics"],
                narrative_direction=raw_event_config["narrative_direction"],
            ),
            agents=agents,
            llm_model=getattr(self.llm_client, "model", Config.LLM_MODEL_NAME),
            generated_at=now,
            updated_at=now,
            generation_reasoning=" | ".join(reasoning_parts),
        )

        if progress_callback:
            progress_callback("Simulation configuration successfully generated.", 100)

        return params


def generate_and_save_config(
    simulation_id: str,
    progress_callback: Optional[Callable[[str, int], None]] = None,
    llm_client: Optional[LLMClient] = None,
) -> SimulationParameters:
    """Generate a simulation's config from its project, save it, and mark the state ready."""
    state = SimulationManager.get_simulation(simulation_id)
    if state is None:
        raise ValueError(f"Simulation not found: {simulation_id}")
    project = ProjectManager.get_project(state.project_id)
    if project is None:
        raise ValueError(f"Project not found: {state.project_id}")

    def _update_state(**fields: Any) -> None:
        with SimulationManager.sim_lock(simulation_id):
            current = SimulationManager.get_simulation(simulation_id)
            if current is None:
                return
            for key, value in fields.items():
                setattr(current, key, value)
            SimulationManager.save_simulation(current)

    _update_state(generation_stage="generating_config", config_generated=False)
    try:
        graph_data = ProjectManager.get_graph(project.project_id) or {}
        params = SimulationConfigGenerator(llm_client=llm_client).generate_config(
            simulation_id=simulation_id,
            project_id=project.project_id,
            graph_id=simulation_graph_id(state, project),
            requirement=simulation_brief(state, project),
            document_text=simulation_documents(state),
            entities=graph_data.get("nodes", []),
            agents=SimulationManager.get_agents(simulation_id),
            progress_callback=progress_callback,
        )
        SimulationManager.save_config(simulation_id, params.to_dict())
    except Exception as exc:
        _update_state(
            status=SimulationStatus.FAILED,
            generation_stage="failed",
            error=str(exc),
        )
        raise

    _update_state(
        config_generated=True,
        status=SimulationStatus.READY,
        generation_stage="completed",
        config_reasoning=params.generation_reasoning,
        error=None,
    )
    return params
