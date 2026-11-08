"""Simulation configuration data model, persisted as simulation_config.json."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from typing import Any, Dict, List, Optional

from app.utils.timestamps import utc_now_iso


@dataclass
class RoundConfig:
    """Estimated number of meeting rounds and why."""

    recommended_rounds: int  # upper bound; the meeting may stop earlier once it converges
    complexity: str = "medium"  # low | medium | high
    reasoning: str = ""
    # Adaptive stop: converged after k quiet rounds whose rate gains stay under epsilon; when recommended_rounds
    # ends while the meeting still progresses, up to extra_rounds more run.
    convergence_rounds: int = 2
    convergence_epsilon: float = 0.05
    extra_rounds: int = 3


# Allowed ranges of the adaptive-stop settings: (low, high).
CONVERGENCE_ROUNDS_RANGE = (1, 5)
CONVERGENCE_EPSILON_RANGE = (0.0, 0.5)
EXTRA_ROUNDS_RANGE = (0, 10)


@dataclass
class SeedPost:
    """A round-0 requirement statement and the agent that posts it."""

    post_id: str
    content: str
    poster_type: str
    poster_agent_id: int
    agenda_topic: str = ""
    priority: str = ""


_SEED_POST_FIELDS = frozenset(SeedPost.__dataclass_fields__)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def config_type_error(data: Dict[str, Any]) -> Optional[str]:
    """The first wrong type in the editable part of a config, or None when it can run."""
    round_config = data.get("round_config")
    if not isinstance(round_config, dict) or not _is_int(round_config.get("recommended_rounds")):
        return "recommended_rounds must be an integer"
    for key in ("complexity", "reasoning"):
        if not isinstance(round_config.get(key, ""), str):
            return f"{key} must be a string"
    for key, (low, high) in (("convergence_rounds", CONVERGENCE_ROUNDS_RANGE), ("extra_rounds", EXTRA_ROUNDS_RANGE)):
        if key in round_config and not (_is_int(round_config[key]) and low <= round_config[key] <= high):
            return f"{key} must be an integer between {low} and {high}"
    if "convergence_epsilon" in round_config:
        value = round_config["convergence_epsilon"]
        low, high = CONVERGENCE_EPSILON_RANGE
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            return f"convergence_epsilon must be a number between {low} and {high}"

    event_config = data.get("event_config")
    if not isinstance(event_config, dict):
        return "event_config must be an object"
    if not isinstance(event_config.get("narrative_direction", ""), str):
        return "narrative_direction must be a string"
    topics = event_config.get("hot_topics", [])
    if not isinstance(topics, list) or not all(isinstance(topic, str) for topic in topics):
        return "hot_topics must be a list of strings"
    posts = event_config.get("initial_posts", [])
    if not isinstance(posts, list):
        return "initial_posts must be a list"
    for post in posts:
        if not isinstance(post, dict):
            return "Each initial post must be an object"
        if not all(isinstance(post.get(key), str) for key in ("post_id", "content", "poster_type")):
            return "Each initial post needs post_id, content and poster_type strings"
        if not _is_int(post.get("poster_agent_id")):
            return "poster_agent_id must be an integer"
    return None


@dataclass
class EventConfig:
    """Round-0 seeds plus the requirement areas the meeting should cover."""

    initial_posts: List[SeedPost] = field(default_factory=list)
    hot_topics: List[str] = field(default_factory=list)
    narrative_direction: str = ""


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
                recommended_rounds=round_data["recommended_rounds"],
                complexity=round_data.get("complexity", "medium"),
                reasoning=round_data.get("reasoning", ""),
                convergence_rounds=round_data.get("convergence_rounds", RoundConfig.convergence_rounds),
                convergence_epsilon=float(round_data.get("convergence_epsilon", RoundConfig.convergence_epsilon)),
                extra_rounds=round_data.get("extra_rounds", RoundConfig.extra_rounds),
            ),
            event_config=EventConfig(
                initial_posts=[
                    SeedPost(**{key: value for key, value in post.items() if key in _SEED_POST_FIELDS})
                    for post in event_data.get("initial_posts", [])
                ],
                hot_topics=list(event_data.get("hot_topics", [])),
                narrative_direction=event_data.get("narrative_direction", ""),
            ),
            agents=list(data.get("agents", [])),
            llm_model=data.get("llm_model", ""),
            generated_at=data.get("generated_at", ""),
            updated_at=data.get("updated_at", ""),
            generation_reasoning=data.get("generation_reasoning", ""),
        )
