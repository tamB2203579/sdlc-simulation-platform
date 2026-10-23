"""LLM-driven simulation config for requirements-analysis meetings."""

from __future__ import annotations

import logging
import re
from typing import Any, Callable, Dict, List, Optional

from app.config import Config
from app.models.project_model import ProjectManager
from app.models.simulation_config_model import (
    AgentActivityConfig,
    EventConfig,
    RoundConfig,
    SeedPost,
    SimulationParameters,
)
from app.models.simulation_model import DEFAULT_AGENTS, SimulationManager, SimulationStatus
from app.utils.llm_client import LLMClient, LLMResponseError
from app.utils.timestamps import utc_now_iso

logger = logging.getLogger(__name__)

MAX_HOT_TOPICS = 5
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


def _round_config_schema(min_rounds: int, max_rounds: int) -> Dict[str, Any]:
    """Structured-output schema for the round estimate."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["max_rounds", "complexity", "reasoning"],
        "properties": {
            "max_rounds": {
                "type": "integer",
                "description": f"Deliberation rounds needed, from {min_rounds} to {max_rounds}.",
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
                "description": f"Up to {MAX_HOT_TOPICS} requirement areas to discuss.",
            },
            "narrative_direction": {
                "type": "string",
                "description": "What the discussion should clarify and agree on.",
            },
            "initial_posts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["content", "poster_type"],
                    "properties": {
                        "content": {
                            "type": "string",
                            "description": "A requirement statement in the poster role's own words, plain prose.",
                        },
                        "poster_type": {"type": "string", "enum": roles},
                    },
                },
            },
            "reasoning": {
                "type": "string",
                "description": "Short rationale for the chosen statements and areas.",
            },
        },
    }


AGENT_CONFIG_CONTEXT_LENGTH = 4000

# Rule-based activity per role alias group, used when the LLM gives none.
_ROLE_ACTIVITY_RULES: Dict[Optional[str], Dict[str, Any]] = {
    "customer": {"activity_level": 0.85},
    "ba": {"activity_level": 0.95},
    "domainexpert": {"activity_level": 0.75},
    None: {"activity_level": 0.8},
}


def _agent_configs_schema(agent_ids: List[int]) -> Dict[str, Any]:
    """Structured-output schema for per-participant activity settings."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["agent_configs"],
        "properties": {
            "agent_configs": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["agent_id", "activity_level"],
                    "properties": {
                        "agent_id": {"type": "integer", "enum": agent_ids},
                        "activity_level": {"type": "number", "description": "Chance to speak in its own phase, 0.3 to 1.0."},
                    },
                },
            },
        },
    }


def _clamp(value: Any, low: float, high: float, default: float) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return default
    return round(max(low, min(high, float(value))), 2)


def agent_config_by_rule(agent_id: int, role: str) -> AgentActivityConfig:
    """Default activity settings for a participant from its role."""
    rule = _ROLE_ACTIVITY_RULES.get(role_group(normalize_role(role)), _ROLE_ACTIVITY_RULES[None])
    return AgentActivityConfig(agent_id=agent_id, role=role, **rule)


class SimulationConfigGenerator:
    """Generates simulation round configurations and seed requirement proposals using LiteLLM."""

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
    ) -> Dict[str, Any]:
        """Estimate optimal meeting rounds and complexity, falling back to heuristic on error."""
        min_r = Config.SIMULATION_MIN_ROUNDS
        max_r = Config.SIMULATION_MAX_ROUNDS

        system_prompt = (
            "Estimate how many rounds a requirements-analysis meeting needs to discuss this "
            f"software project ({min_r} to {max_r}), weighing functional breadth, business rules "
            "and constraints, integrations, and how ambiguous the requirements are."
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

            # The schema fixes the shape; the range and enum are still enforced here
            # because not every provider applies schema constraints strictly.
            rounds = res.get("max_rounds")
            if not isinstance(rounds, int) or isinstance(rounds, bool):
                rounds = Config.OASIS_DEFAULT_MAX_ROUNDS
            complexity = res.get("complexity")
            if complexity not in COMPLEXITY_LEVELS:
                complexity = "medium"

            return {
                "max_rounds": max(min_r, min(max_r, rounds)),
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
            "max_rounds": rounds,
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
        roles: List[str] = []
        for agent in agents or []:
            if isinstance(agent, dict):
                role = agent_role(agent)
                if role and role not in roles:
                    roles.append(role)
        if not roles:
            roles = [agent["role"] for agent in DEFAULT_AGENTS]

        role_list = ", ".join(f'"{r}"' for r in roles)

        system_prompt = (
            "Write the opening posts of a requirements-analysis discussion between AI agents playing "
            "requirements-analysis roles. The project context is domain knowledge, not the participants.\n"
            f"Any of these roles may open the discussion: {role_list}.\n"
            "Each post is a requirement-related statement its role voices from its own perspective, "
            "each on a different functional area, in plain prose with no Markdown.\n"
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

        # The schema fixes the shape; posts are still filtered because a provider may
        # ignore the poster_type enum or return empty content.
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
            initial_posts.append({"content": content, "poster_type": poster_type})

        if not initial_posts:
            raise LLMResponseError("LLM returned no usable initial_posts")

        hot_topics = [
            topic.strip()
            for topic in res.get("hot_topics") or []
            if isinstance(topic, str) and topic.strip()
        ]
        return {
            "hot_topics": hot_topics[:MAX_HOT_TOPICS],
            "narrative_direction": str(res.get("narrative_direction") or "").strip(),
            "initial_posts": initial_posts,
            "reasoning": str(res.get("reasoning") or "").strip(),
        }

    def _generate_agent_configs(self, context: str, agents: List[Dict[str, Any]]) -> List[AgentActivityConfig]:
        """Per-participant activity level from personas, falling back to role rules."""
        participants = [
            agent for agent in agents
            if isinstance(agent, dict) and isinstance(agent.get("agent_id"), int) and not isinstance(agent.get("agent_id"), bool)
        ]
        if not participants:
            return []
        agent_ids = [agent["agent_id"] for agent in participants]
        roster = "\n".join(
            f"- agent_id {agent['agent_id']}: {agent_role(agent)} {agent.get('name') or ''}. "
            f"{str(agent.get('bio') or '')[:300]} {str(agent.get('persona') or '')[:600]}".rstrip()
            for agent in participants
        )
        system_prompt = (
            "Decide how each participant of a requirements-analysis meeting behaves, from its role and persona. "
            "activity_level is the chance it speaks in its own phase of a round (0.3 to 1.0). As a guide: the "
            "Business Analyst drives the meeting and speaks most; the Customer speaks often about needs; the "
            "Domain Expert speaks less, when a rule or constraint is at stake."
        )
        llm_configs: Dict[int, Dict[str, Any]] = {}
        try:
            res = self.llm_client.chat_json_with_retry(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"## Participants\n{roster}\n\n## Project\n{context[:AGENT_CONFIG_CONTEXT_LENGTH]}"},
                ],
                json_schema=_agent_configs_schema(agent_ids),
                schema_name="agent_configs",
            )
            for item in res.get("agent_configs") or []:
                if isinstance(item, dict) and item.get("agent_id") in agent_ids:
                    llm_configs[item["agent_id"]] = item
        except Exception as exc:
            logger.warning("LLM agent config generation failed, using role rules: %s", exc)

        configs: List[AgentActivityConfig] = []
        for agent in participants:
            rule = agent_config_by_rule(agent["agent_id"], agent_role(agent))
            item = llm_configs.get(agent["agent_id"])
            if item is None:
                configs.append(rule)
                continue
            configs.append(AgentActivityConfig(
                agent_id=rule.agent_id,
                role=rule.role,
                activity_level=_clamp(item.get("activity_level"), 0.3, 1.0, rule.activity_level),
            ))
        return configs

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

        round_config = self._generate_round_config(context, document_text, entities)

        if progress_callback:
            progress_callback("Generating seed requirements proposals and deliberation themes...", 80)

        raw_event_config = self._generate_event_config(context, agents)

        # Map poster_type to actual agents
        assigned_posts = self.assign_initial_post_agents(
            raw_event_config["initial_posts"],
            agents=agents,
        )

        if progress_callback:
            progress_callback("Configuring how each participant takes part...", 90)

        agent_configs = self._generate_agent_configs(context, agents)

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
            agent_configs=agent_configs,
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
            graph_id=state.graph_id,
            requirement=project.simulation_requirement or "",
            document_text=ProjectManager.get_extracted_text(project.project_id) or "",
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
