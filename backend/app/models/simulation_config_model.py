"""Simulation configuration data model, persisted as simulation_config.json."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from typing import Any, Dict, List, Optional

from app.utils.timestamps import utc_now_iso


@dataclass
class RoundConfig:
    """Estimated number of meeting rounds and why."""

    max_rounds: int
    complexity: str = "medium"  # low | medium | high
    reasoning: str = ""


@dataclass
class SeedPost:
    """A round-0 requirement statement and the agent that posts it."""

    post_id: str
    content: str
    poster_type: str
    poster_agent_id: int


@dataclass
class EventConfig:
    """Round-0 seeds plus the requirement areas the meeting should cover."""

    initial_posts: List[SeedPost] = field(default_factory=list)
    hot_topics: List[str] = field(default_factory=list)
    narrative_direction: str = ""


@dataclass
class AgentActivityConfig:
    """How one participant takes part in the meeting: how often it speaks in its own phase."""

    agent_id: int
    role: str
    activity_level: float = 0.8  # chance to speak in its own phase


_AGENT_CONFIG_FIELDS = frozenset(AgentActivityConfig.__dataclass_fields__)


@dataclass
class SimulationParameters:
    """Full simulation configuration, persisted as simulation_config.json."""

    simulation_id: str
    project_id: str
    graph_id: Optional[str]
    simulation_requirement: str
    round_config: RoundConfig
    event_config: EventConfig = field(default_factory=EventConfig)
    agents: List[Dict[str, Any]] = field(default_factory=list)
    agent_configs: List[AgentActivityConfig] = field(default_factory=list)
    llm_model: str = ""
    generated_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    generation_reasoning: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to the JSON-compatible dict stored on disk."""
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        """Serialize to a JSON string."""
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SimulationParameters":
        """Rebuild parameters from a stored simulation_config.json dict."""
        round_data = data.get("round_config") or {}
        event_data = data.get("event_config") or {}
        return cls(
            simulation_id=data["simulation_id"],
            project_id=data["project_id"],
            graph_id=data.get("graph_id"),
            simulation_requirement=data.get("simulation_requirement", ""),
            round_config=RoundConfig(
                max_rounds=round_data["max_rounds"],
                complexity=round_data.get("complexity", "medium"),
                reasoning=round_data.get("reasoning", ""),
            ),
            event_config=EventConfig(
                initial_posts=[SeedPost(**post) for post in event_data.get("initial_posts", [])],
                hot_topics=list(event_data.get("hot_topics", [])),
                narrative_direction=event_data.get("narrative_direction", ""),
            ),
            agents=list(data.get("agents", [])),
            agent_configs=[
                AgentActivityConfig(**{key: value for key, value in item.items() if key in _AGENT_CONFIG_FIELDS})
                for item in data.get("agent_configs", [])
            ],
            llm_model=data.get("llm_model", ""),
            generated_at=data.get("generated_at", ""),
            updated_at=data.get("updated_at", ""),
            generation_reasoning=data.get("generation_reasoning", ""),
        )
