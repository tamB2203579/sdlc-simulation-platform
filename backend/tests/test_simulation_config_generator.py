"""Unit tests for SimulationConfigGenerator."""

from __future__ import annotations

import pytest

from app.config import Config
from app.models.project_model import ProjectManager
from app.models.simulation_model import SimulationManager, SimulationStatus
from app.models.simulation_config_model import SimulationParameters
from app.services.simulation_config_generator import (
    SimulationConfigGenerator,
    generate_and_save_config,
)
from app.utils.llm_client import LLMClient, LLMResponseError


class _FakeLLMClient:
    """Mock LLM client returning configurable payload or raising errors."""

    # Reuse the real retry loop so tests exercise it against the fake chat_json.
    chat_json_with_retry = LLMClient.chat_json_with_retry

    def __init__(self, responses: list[dict | Exception] | None = None) -> None:
        self.responses = list(responses or [])
        self.call_count = 0
        self.messages_history: list[list[dict]] = []
        self.schemas: list[tuple[str, dict]] = []
        self.model = "test-model-4o"

    def chat_json(self, messages, temperature=0.3, max_tokens=4096, json_schema=None, schema_name="response"):
        self.call_count += 1
        self.messages_history.append(messages)
        self.schemas.append((schema_name, json_schema))
        if not self.responses:
            return {}
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return dict(item)


def test_round_config_clamping():
    """Verify max_rounds is clamped to [SIMULATION_MIN_ROUNDS, SIMULATION_MAX_ROUNDS]."""
    fake_llm = _FakeLLMClient([
        {"max_rounds": 1, "complexity": "low", "reasoning": "Too small"},
        {"max_rounds": 99, "complexity": "high", "reasoning": "Too large"},
        {"max_rounds": 7, "complexity": "medium", "reasoning": "Normal"},
    ])

    generator = SimulationConfigGenerator(llm_client=fake_llm)

    res1 = generator._generate_round_config("context", "doc text", [])
    assert res1["max_rounds"] == Config.SIMULATION_MIN_ROUNDS
    assert res1["complexity"] == "low"

    res2 = generator._generate_round_config("context", "doc text", [])
    assert res2["max_rounds"] == Config.SIMULATION_MAX_ROUNDS
    assert res2["complexity"] == "high"

    res3 = generator._generate_round_config("context", "doc text", [])
    assert res3["max_rounds"] == 7
    assert res3["complexity"] == "medium"


def test_round_config_fallback_heuristic_on_llm_error():
    """When LLM round estimation fails, generator uses heuristic fallback without failing flow."""
    fake_llm = _FakeLLMClient([
        LLMResponseError("LLM quota exceeded"),
        LLMResponseError("LLM quota exceeded"),
        LLMResponseError("LLM quota exceeded"),
    ])

    generator = SimulationConfigGenerator(llm_client=fake_llm)

    short_doc_res = generator._generate_round_config("context", "short text", [])
    assert Config.SIMULATION_MIN_ROUNDS <= short_doc_res["max_rounds"] <= Config.SIMULATION_MAX_ROUNDS
    assert short_doc_res["complexity"] == "low"
    assert "fallback" in short_doc_res["reasoning"].lower()

    fake_llm_large = _FakeLLMClient([
        RuntimeError("Network timeout"),
        RuntimeError("Network timeout"),
        RuntimeError("Network timeout"),
    ])
    generator_large = SimulationConfigGenerator(llm_client=fake_llm_large)
    entities = [{"name": f"Entity_{i}", "type": "Requirement"} for i in range(25)]
    large_doc_res = generator_large._generate_round_config("context", "x" * 9000, entities)
    assert large_doc_res["max_rounds"] >= 8
    assert large_doc_res["complexity"] == "high"


def test_event_config_raises_after_retry_exhaustion():
    """When LLM event generation fails after 3 retries, exception is raised."""
    fake_llm = _FakeLLMClient([
        LLMResponseError("Malformed JSON 1"),
        LLMResponseError("Malformed JSON 2"),
        LLMResponseError("Malformed JSON 3"),
    ])

    generator = SimulationConfigGenerator(llm_client=fake_llm)

    with pytest.raises(LLMResponseError, match="Malformed JSON"):
        generator._generate_event_config("context")


def test_event_config_raises_when_no_usable_posts():
    """An LLM reply without usable initial_posts fails instead of inventing a placeholder."""
    fake_llm = _FakeLLMClient([
        {"hot_topics": ["Scope"], "initial_posts": [{"content": "   "}, "not-an-object"]},
    ])

    generator = SimulationConfigGenerator(llm_client=fake_llm)

    with pytest.raises(LLMResponseError, match="no usable initial_posts"):
        generator._generate_event_config("context")


def test_assign_initial_post_agents_mapping():
    """Verify role matching case-insensitively and fallback to the first agent."""
    agents = [
        {"agent_id": 0, "role": "Customer"},
        {"agent_id": 1, "role": "BA"},
        {"agent_id": 2, "role": "Domain Expert"},
        {"agent_id": 3, "role": "Security Architect"},
    ]

    raw_posts = [
        {"content": "I want an online booking system", "poster_type": "customer"},
        {"content": "Do we require 2FA authentication?", "poster_type": "BA"},
        {"content": "PCI-DSS compliance must be verified", "poster_type": "Security Architect"},
        {"content": "Unknown role question", "poster_type": "UnknownRole"},
    ]

    assigned = SimulationConfigGenerator.assign_initial_post_agents(raw_posts, agents)

    assert len(assigned) == 4
    assert assigned[0]["post_id"] == "seed_1"
    assert assigned[0]["poster_agent_id"] == 0

    assert assigned[1]["post_id"] == "seed_2"
    assert assigned[1]["poster_agent_id"] == 1

    assert assigned[2]["post_id"] == "seed_3"
    assert assigned[2]["poster_agent_id"] == 3

    # Unknown role falls back to the first agent (agent 0)
    assert assigned[3]["post_id"] == "seed_4"
    assert assigned[3]["poster_agent_id"] == 0


def test_generate_config_end_to_end_schema():
    """Verify generate_config produces full contract matching simulation_config.json."""
    fake_llm = _FakeLLMClient([
        # Round config response
        {"max_rounds": 8, "complexity": "medium", "reasoning": "Modular booking and auth system"},
        # Event config response
        {
            "hot_topics": ["Payment Gateway Integration", "Refund Policy"],
            "narrative_direction": "Clarify edge cases and reach consensus on payment flows.",
            "initial_posts": [
                {"content": "We need instant refund for cancelled courts.", "poster_type": "Customer"},
                {"content": "Users can pay via Momo or bank transfer.", "poster_type": "Customer"},
            ],
        },
    ])

    generator = SimulationConfigGenerator(llm_client=fake_llm)
    progress_records: list[tuple[str, int]] = []

    def _on_progress(msg: str, progress: int):
        progress_records.append((msg, progress))

    agents = [
        {"agent_id": 0, "role": "Customer"},
        {"agent_id": 1, "role": "BA"},
        {"agent_id": 2, "role": "Domain Expert"},
    ]

    config = generator.generate_config(
        simulation_id="sim_123456789abc",
        project_id="proj_abcdef123456",
        graph_id="agora_graph_01",
        requirement="Simulate real-time booking requirements deliberation",
        document_text="Booking software SRS specification text.",
        entities=[{"name": "Booking", "type": "FunctionalRequirement"}],
        agents=agents,
        progress_callback=_on_progress,
    )

    assert config.simulation_id == "sim_123456789abc"
    assert config.project_id == "proj_abcdef123456"
    assert config.graph_id == "agora_graph_01"
    assert config.round_config.max_rounds == 8
    assert config.round_config.complexity == "medium"
    assert config.event_config.hot_topics == ["Payment Gateway Integration", "Refund Policy"]
    assert len(config.event_config.initial_posts) == 2
    assert config.event_config.initial_posts[0].post_id == "seed_1"
    assert config.event_config.initial_posts[0].poster_agent_id == 0
    assert config.llm_model == "test-model-4o"
    assert len(progress_records) == 4
    assert [p[1] for p in progress_records] == [10, 40, 80, 100]


def test_generate_config_uses_round_config_only():
    """Round count lives only in round_config; no OASIS-style time_config is written."""
    fake_llm = _FakeLLMClient([
        {"max_rounds": 9, "complexity": "high", "reasoning": "Many integrations"},
        {
            "initial_posts": [{"content": "Seed", "poster_type": "Customer"}],
            "reasoning": "Seeds expose refund ambiguity",
        },
    ])
    generator = SimulationConfigGenerator(llm_client=fake_llm)

    config = generator.generate_config(
        simulation_id="sim_123456789abc",
        project_id="proj_abcdef123456",
        graph_id=None,
        requirement="Brief",
        document_text="Doc",
        entities=[],
        agents=[{"agent_id": 0, "role": "Customer"}],
    )

    assert config.round_config.max_rounds == 9
    assert "time_config" not in config.to_dict()
    assert "Many integrations" in config.generation_reasoning
    assert "Seeds expose refund ambiguity" in config.generation_reasoning


def test_build_context_includes_entity_summaries_and_overflow_marker():
    """Context lists entity summaries per type and notes entities beyond the display cap."""
    generator = SimulationConfigGenerator(llm_client=_FakeLLMClient())
    entities = [
        {"name": f"Rule_{i}", "type": "BusinessRule", "summary": f"Summary of rule {i}"}
        for i in range(25)
    ]

    context = generator._build_context("Brief", "Document body", entities)

    assert "### BusinessRule (25)" in context
    assert "- Rule_0: Summary of rule 0" in context
    assert "... and 5 more" in context
    # Entities come before the document text, which fills the remaining budget.
    assert context.index("Knowledge Graph Key Entities") < context.index("Document body")


def test_retry_lowers_temperature_each_attempt(monkeypatch):
    """Each retry uses a lower temperature."""
    monkeypatch.setattr("app.utils.llm_client.time.sleep", lambda _s: None)
    temperatures: list[float] = []

    class _RecordingLLM(_FakeLLMClient):
        def chat_json(self, messages, temperature=0.3, max_tokens=4096, **kwargs):
            temperatures.append(temperature)
            return super().chat_json(messages, temperature, max_tokens, **kwargs)

    fake_llm = _RecordingLLM([
        LLMResponseError("bad 1"),
        LLMResponseError("bad 2"),
        {"initial_posts": [{"content": "Seed"}]},
    ])
    generator = SimulationConfigGenerator(llm_client=fake_llm)
    generator._generate_event_config("context")

    assert temperatures == [0.7, 0.6, 0.5]


def test_event_prompt_lets_every_role_open():
    """The seed prompt offers every agent role as an opener and forbids Markdown."""
    fake_llm = _FakeLLMClient([{"initial_posts": [{"content": "Seed"}]}])
    generator = SimulationConfigGenerator(llm_client=fake_llm)

    generator._generate_event_config("context", [
        {"agent_id": 0, "role": "Customer"},
        {"agent_id": 1, "entity_type": "Business Analyst"},
        {"agent_id": 2, "role": "Domain Expert"},
    ])

    system_prompt = fake_llm.messages_history[0][0]["content"]
    assert 'may open the discussion: "Customer", "Business Analyst", "Domain Expert"' in system_prompt
    assert "Responding role" not in system_prompt
    assert "no Markdown" in system_prompt


def test_requests_use_structured_output_schemas():
    """Both LLM calls send a JSON schema; seed posters may be any agent role."""
    fake_llm = _FakeLLMClient([
        {"max_rounds": 8, "complexity": "medium", "reasoning": "r"},
        {"hot_topics": [], "narrative_direction": "", "initial_posts": [{"content": "Seed", "poster_type": "Customer"}], "reasoning": ""},
    ])
    generator = SimulationConfigGenerator(llm_client=fake_llm)

    generator._generate_round_config("context", "doc", [])
    generator._generate_event_config("context", [
        {"agent_id": 0, "role": "Customer"},
        {"agent_id": 1, "role": "BA"},
    ])

    (round_name, round_schema), (event_name, event_schema) = fake_llm.schemas
    assert round_name == "round_config"
    assert round_schema["properties"]["complexity"]["enum"] == ["low", "medium", "high"]
    assert event_name == "event_config"
    poster_type = event_schema["properties"]["initial_posts"]["items"]["properties"]["poster_type"]
    assert poster_type["enum"] == ["Customer", "BA"]
    # Prompts no longer restate the JSON shape.
    assert "Return valid JSON" not in fake_llm.messages_history[1][0]["content"]


def test_event_config_keeps_every_post_and_empty_optional_fields():
    """The post count is not capped, and empty themes are not replaced with defaults."""
    posts = [{"content": f"Need {i}", "poster_type": "Customer"} for i in range(8)]
    fake_llm = _FakeLLMClient([
        {"hot_topics": [], "narrative_direction": "", "initial_posts": posts, "reasoning": ""},
    ])

    result = SimulationConfigGenerator(llm_client=fake_llm)._generate_event_config("context")

    assert len(result["initial_posts"]) == 8
    assert result["hot_topics"] == []
    assert result["narrative_direction"] == ""


def test_event_prompt_no_longer_asks_for_elicitation_gaps():
    """The seed prompt asks for plain requirements without planted gaps or a count."""
    fake_llm = _FakeLLMClient([{"initial_posts": [{"content": "Seed"}]}])
    SimulationConfigGenerator(llm_client=fake_llm)._generate_event_config("context")

    system_prompt = fake_llm.messages_history[0][0]["content"].lower()
    assert "gap" not in system_prompt
    assert "ambigu" not in system_prompt
    assert "2 to" not in system_prompt


def test_event_config_keeps_seed_posts_from_every_role():
    """Any agent role may post a seed; only unknown or missing roles go to the first role."""
    fake_llm = _FakeLLMClient([{
        "initial_posts": [
            {"content": "Customer need", "poster_type": "Customer"},
            {"content": "BA question", "poster_type": "BA"},
            {"content": "Expert rule", "poster_type": "Domain Expert"},
            {"content": "Marketing idea", "poster_type": "Marketing"},
            {"content": "No role"},
        ],
    }])
    generator = SimulationConfigGenerator(llm_client=fake_llm)
    agents = [
        {"agent_id": 0, "role": "Customer"},
        {"agent_id": 1, "role": "BA"},
        {"agent_id": 2, "role": "Domain Expert"},
    ]

    posts = generator._generate_event_config("context", agents)["initial_posts"]
    assigned = SimulationConfigGenerator.assign_initial_post_agents(posts, agents)

    assert [p["poster_type"] for p in posts] == ["Customer", "BA", "Domain Expert", "Customer", "Customer"]
    assert [p["poster_agent_id"] for p in assigned] == [0, 1, 2, 0, 0]


def test_event_config_defaults_to_default_agent_roles():
    """Without agents, every default agent role may open the discussion."""
    fake_llm = _FakeLLMClient([{"initial_posts": [{"content": "Seed", "poster_type": "Domain Expert"}]}])

    posts = SimulationConfigGenerator(llm_client=fake_llm)._generate_event_config("context")["initial_posts"]

    poster_type = fake_llm.schemas[0][1]["properties"]["initial_posts"]["items"]["properties"]["poster_type"]
    assert poster_type["enum"] == ["Customer", "BA", "Domain Expert"]
    assert posts[0]["poster_type"] == "Domain Expert"


def test_assign_round_robin_aliases_and_entity_type_key():
    """Same-role agents are used round-robin; aliases and entity_type keys are honoured."""
    agents = [
        {"agent_id": 4, "entity_type": "Customer"},
        {"agent_id": 7, "entity_type": "Customer"},
        {"agent_id": 9, "role": "BA"},
        {"agent_id": 11, "role": "Domain Expert"},
    ]
    raw_posts = [
        {"content": "a", "poster_type": "Customer"},
        {"content": "b", "poster_type": "Customer"},
        {"content": "c", "poster_type": "Customer"},
        {"content": "d", "poster_type": "Business Analyst"},
        {"content": "e", "poster_type": "SME"},
        {"content": "f", "poster_type": "Product Owner"},
        {"content": "g", "poster_type": "Marketing"},
    ]

    ids = [p["poster_agent_id"] for p in SimulationConfigGenerator.assign_initial_post_agents(raw_posts, agents)]

    assert ids[:3] == [4, 7, 4]
    assert ids[3] == 9
    assert ids[4] == 11
    assert ids[5] == 4  # alias of customer group
    assert ids[6] == 4  # unknown role -> first agent


def test_assign_falls_back_to_first_agent_without_customer():
    """Unmatched posts go to the first agent, whatever its role."""
    agents = [{"agent_id": 5, "role": "BA"}, {"agent_id": 6, "role": "Domain Expert"}]

    assigned = SimulationConfigGenerator.assign_initial_post_agents(
        [{"content": "x", "poster_type": "Customer"}], agents
    )

    assert assigned[0]["poster_agent_id"] == 5


@pytest.fixture()
def simulation_dirs(tmp_path, monkeypatch):
    """Isolate project and simulation storage in a temp directory."""
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setattr(SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "simulations"))


def _seed_project_and_simulation() -> str:
    project = ProjectManager.create_project(name="Tennis")
    project.simulation_requirement = "Requirements meeting for a court booking app"
    ProjectManager.save_project(project)
    ProjectManager.save_extracted_text(project.project_id, "Players book courts by the hour.")
    ProjectManager.save_graph(project.project_id, {
        "nodes": [{"name": "Booking", "type": "Capability", "summary": "Hourly court booking"}],
        "edges": [],
    })
    return SimulationManager.create_simulation(project.project_id, "graph_1").simulation_id


def test_generate_and_save_config_persists_config_and_marks_ready(simulation_dirs):
    """The config is saved for the simulation and its state becomes ready."""
    sim_id = _seed_project_and_simulation()
    fake_llm = _FakeLLMClient([
        {"max_rounds": 8, "complexity": "medium", "reasoning": "Moderate scope"},
        {"initial_posts": [{"content": "I want hourly booking", "poster_type": "Customer"}]},
    ])

    config = generate_and_save_config(sim_id, llm_client=fake_llm)

    assert SimulationManager.get_config(sim_id) == config.to_dict()
    assert config.round_config.max_rounds == 8
    assert config.event_config.initial_posts[0].poster_agent_id == 0
    # The project's entity summary reaches the LLM context.
    assert "Hourly court booking" in fake_llm.messages_history[0][1]["content"]

    state = SimulationManager.get_simulation(sim_id)
    assert state.status == SimulationStatus.READY
    assert state.config_generated is True
    assert state.generation_stage == "completed"


def test_generate_and_save_config_marks_failed_on_error(simulation_dirs, monkeypatch):
    """A seed-generation failure marks the simulation failed and re-raises."""
    monkeypatch.setattr("app.utils.llm_client.time.sleep", lambda _s: None)
    sim_id = _seed_project_and_simulation()
    fake_llm = _FakeLLMClient([
        {"max_rounds": 8},
        LLMResponseError("bad 1"),
        LLMResponseError("bad 2"),
        LLMResponseError("bad 3"),
    ])

    with pytest.raises(LLMResponseError):
        generate_and_save_config(sim_id, llm_client=fake_llm)

    state = SimulationManager.get_simulation(sim_id)
    assert state.status == SimulationStatus.FAILED
    assert state.generation_stage == "failed"
    assert state.config_generated is False
    assert SimulationManager.get_config(sim_id) is None


def test_simulation_parameters_round_trip_through_dict_and_json():
    """from_dict(to_dict()) rebuilds the same parameters, and to_json keeps non-ASCII text."""
    import json

    fake_llm = _FakeLLMClient([
        {"max_rounds": 7, "complexity": "medium", "reasoning": "Vừa phải"},
        {"initial_posts": [{"content": "Tôi muốn đặt sân", "poster_type": "Customer"}]},
    ])
    params = SimulationConfigGenerator(llm_client=fake_llm).generate_config(
        simulation_id="sim_123456789abc",
        project_id="proj_abcdef123456",
        graph_id=None,
        requirement="Brief",
        document_text="Doc",
        entities=[],
        agents=[{"agent_id": 0, "role": "Customer"}],
    )

    assert SimulationParameters.from_dict(params.to_dict()) == params
    assert "Tôi muốn đặt sân" in params.to_json()
    assert json.loads(params.to_json()) == params.to_dict()
