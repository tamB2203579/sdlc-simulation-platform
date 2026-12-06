"""Unit tests for preparing and running a simulation: personas, config, runner and the simulation API."""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import psutil
import pytest

from app import create_app
from app.config import Config
from app.models.project_model import ProjectManager
from app.models.simulation_config_model import SimulationParameters
from app.models.simulation_model import SimulationManager, SimulationStatus
from app.services.meeting.ipc import CommandServer, CommandStatus
from app.services.meeting.run_state import RunState, RunStatus, RunStore
from app.services.meeting.srs import SrsAction
from app.services.persona_generator import (
    GRAPH_CONTEXT_CHARS,
    GraphIndex,
    PersonaGenerationError,
    PersonaGenerator,
    RosterLockedError,
    build_profile,
    build_role_context,
    generate_and_save_profiles,
    generate_custom_profile,
    get_base_persona,
    get_base_personas,
)
from app.services.simulation_config_generator import (
    SimulationConfigGenerator,
    _round_bands,
    generate_and_save_config,
)
from app.services import simulation_runner
from app.services.simulation_runner import SimulationRunError, SimulationRunner, resolve_recommended_rounds
from app.utils.llm_client import LLMClient, LLMResponseError


# ---- Role personas and persona generation ----

GRAPH = {
    "nodes": [
        {"uuid": "n1", "name": "Booking", "type": "Capability", "summary": "Hourly court booking", "attributes": {"unit": "hour"}},
        {"uuid": "n2", "name": "Player", "type": "Actor", "summary": "Books courts", "attributes": {}},
        {"uuid": "n3", "name": "Payment", "type": "Capability", "summary": "", "attributes": {}},
    ],
    "edges": [
        {"source_node_uuid": "n2", "target_node_uuid": "n1", "fact": "Players book courts by the hour", "name": "BOOKS"},
        {"source_node_uuid": "n1", "target_node_uuid": "n3", "fact": "", "name": "REQUIRES",
         "source_node_name": "Booking", "target_node_name": "Payment"},
    ],
}


class _FakeLLM:
    """Answers per role named in the prompt; roles listed in fail raise instead."""

    model = "fake-model"

    def __init__(self, fail=()):
        self.fail = set(fail)
        self.prompts = []
        self.lock = threading.Lock()

    def chat_json_with_retry(self, messages, json_schema=None, schema_name="response", **kwargs):
        prompt = messages[-1]["content"]
        with self.lock:
            self.prompts.append(prompt)
        role = re.search(r"Role to personalize: (.+?) \(", prompt).group(1)
        if role in self.fail:
            raise RuntimeError("LLM down")
        return {
            "name": f"Nguyễn {role}",
            "bio": f"{role} of the tennis club.",
            "persona": f"{role} remembers that players book courts by the hour.",
            "profession": f"{role} lead",
            "goals": ["Fair booking"],
        }


class _FakeZep:
    """Records graph searches and returns one fact and one node."""

    def __init__(self):
        self.calls = []
        self.graph = SimpleNamespace(search=self.search)

    def search(self, graph_id, query, scope, limit, reranker):
        self.calls.append((graph_id, scope, query))
        if scope == "edges":
            return SimpleNamespace(edges=[SimpleNamespace(fact="Courts close at 22:00"), SimpleNamespace(fact="Players book courts by the hour")])
        return SimpleNamespace(nodes=[SimpleNamespace(uuid_="n1", name="Booking", summary="Hourly court booking", labels=["Entity"], attributes={})])


def _project(**fields):
    return SimpleNamespace(simulation_requirement="Court booking app", analysis_summary="Tennis club", graph_id="graph_1", **fields)


def test_base_personas_cover_the_three_roles_with_engine_actions():
    """Roles keep agent ids 0..2 and only prefer actions the engine defines."""
    personas = get_base_personas()

    assert [(p.agent_id, p.role) for p in personas] == [(0, "Customer"), (1, "BA"), (2, "Domain Expert")]
    for persona in personas:
        assert persona.graph_focus and persona.thinking_rules
        assert set(persona.preferred_actions) <= {action.value for action in SrsAction}


def test_role_context_merges_search_and_saved_graph_without_duplicates():
    """Searched facts and the saved edges around found entities appear once each."""
    zep = _FakeZep()
    persona = get_base_persona("BA")

    context = build_role_context(persona, _project(), GraphIndex(GRAPH), "Players book courts.", zep, "graph_1")

    assert {scope for _, scope, _ in zep.calls} == {"edges", "nodes"}
    assert all(query.startswith(persona.graph_focus) for _, _, query in zep.calls)
    assert context.count("Players book courts by the hour") == 1
    assert "Courts close at 22:00" in context
    assert "Booking REQUIRES Payment" in context
    assert "- Booking (Capability): Hourly court booking [unit: hour]" in context
    # Entities linked to Booking are listed as neighbours, without repeating Booking itself.
    neighbours = context.split("## Neighbouring entities\n", 1)[1].split("\n\n", 1)[0]
    assert neighbours.splitlines() == ["- Player (Actor): Books courts", "- Payment (Capability)"]
    assert "## Source text excerpt\nPlayers book courts." in context


def test_role_context_without_graph_id_uses_saved_graph_and_respects_budget():
    """Without a graph id no search runs and the most connected entities fill the context."""
    zep = _FakeZep()
    big_graph = {"nodes": [{"uuid": f"x{i}", "name": f"Entity {i}", "summary": "s" * 400} for i in range(20)], "edges": []}

    context = build_role_context(get_base_persona("Customer"), _project(), GraphIndex(big_graph), "", zep, None)

    assert zep.calls == []
    assert "Entity 0" in context
    graph_part = context.split("## Project brief\n", 1)[1].split("\n\n", 1)[1]
    assert len(graph_part) <= GRAPH_CONTEXT_CHARS


def test_profile_keeps_meeting_fields_only():
    """A profile holds who the person is plus the role framework; social-platform fields from the LLM are dropped."""
    persona = get_base_persona("Domain Expert")

    profile = build_profile(persona, {
        "name": "Trần Thị Đào", "bio": "Bio.", "persona": "Line one.\nLine two.", "goals": ["Fair locks", " "],
        "gender": "female", "mbti": "ISTJ", "country": "Vietnam", "age": 31, "interested_topics": ["law"],
    })

    assert set(profile) == {
        "agent_id", "role", "name", "bio", "persona", "user_char", "profession", "goals",
        "system_prompt", "thinking_rules", "preferred_actions", "source", "created_at",
    }
    assert profile["agent_id"] == 2 and profile["name"] == "Trần Thị Đào"
    assert profile["user_char"] == "Bio. Line one. Line two."
    assert profile["goals"] == ["Fair locks"] and profile["profession"] == persona.profession
    assert profile["preferred_actions"] == persona.preferred_actions


def test_generator_falls_back_for_a_failing_role_only():
    """A role whose LLM call fails gets the base persona; the others keep their LLM persona."""
    llm = _FakeLLM(fail={"BA"})

    profiles = PersonaGenerator(llm, None, None).generate(_project(), "text", GRAPH)

    assert [p["role"] for p in profiles] == ["Customer", "BA", "Domain Expert"]
    assert [p["source"] for p in profiles] == ["llm", "fallback", "llm"]
    assert profiles[1]["persona"] == get_base_persona("BA").system_prompt
    assert profiles[0]["profession"] == "Customer lead"


def test_generator_regenerates_a_role_that_repeats_an_earlier_name():
    """A later role with an already used name is generated again with the taken names in its prompt."""

    class _SameNameLLM(_FakeLLM):
        def chat_json_with_retry(self, messages, **kwargs):
            data = super().chat_json_with_retry(messages, **kwargs)
            if "already belong to other participants" not in messages[-1]["content"]:
                data["name"] = "Nguyễn Văn Hùng"
            return data

    llm = _SameNameLLM()

    profiles = PersonaGenerator(llm, None, None).generate(_project(), "text", GRAPH)

    assert [p["name"] for p in profiles] == ["Nguyễn Văn Hùng", "Nguyễn BA", "Nguyễn Domain Expert"]
    assert len(llm.prompts) == 5
    assert "already belong to other participants" in llm.prompts[-1] and "Nguyễn BA" in llm.prompts[-1]


@pytest.fixture()
def simulation_dirs(tmp_path, monkeypatch):
    """Isolate project and simulation storage in a temp directory."""
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setattr(SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "simulations"))


def _seed_simulation() -> str:
    project = ProjectManager.create_project(name="Tennis")
    project.simulation_requirement = "Requirements meeting for a court booking app"
    ProjectManager.save_project(project)
    ProjectManager.save_extracted_text(project.project_id, "Players book courts by the hour.")
    ProjectManager.save_graph(project.project_id, GRAPH)
    return SimulationManager.create_simulation(project.project_id, "graph_1").simulation_id


def test_generate_and_save_profiles_saves_each_role_as_it_finishes(simulation_dirs):
    """profiles.json grows one role at a time and the simulation is marked as having profiles."""
    sim_id = _seed_simulation()
    seen_counts = []

    def progress(message, pct):
        seen_counts.append(len(SimulationManager.get_profiles(sim_id) or []))

    profiles = generate_and_save_profiles(sim_id, progress_callback=progress, llm_client=_FakeLLM(), zep_client=_FakeZep())

    assert SimulationManager.get_profiles(sim_id) == profiles
    assert [p["agent_id"] for p in profiles] == [0, 1, 2]
    assert {1, 2, 3} <= set(seen_counts)
    state = SimulationManager.get_simulation(sim_id)
    assert state.profiles_generated and state.generation_stage == "generating_profiles"


def test_generate_and_save_profiles_marks_failed_without_project(simulation_dirs):
    """A simulation whose project is gone ends up failed."""
    sim_id = SimulationManager.create_simulation("proj_missing00000", None).simulation_id

    with pytest.raises(ValueError):
        generate_and_save_profiles(sim_id, llm_client=_FakeLLM())

    state = SimulationManager.get_simulation(sim_id)
    assert state.status is SimulationStatus.FAILED and "Project not found" in state.error


def _ready_simulation() -> str:
    sim_id = _seed_simulation()
    generate_and_save_profiles(sim_id, llm_client=_FakeLLM(), zep_client=_FakeZep())
    state = SimulationManager.get_simulation(sim_id)
    state.status = SimulationStatus.READY
    SimulationManager.save_simulation(state)
    return sim_id


class _RenamingLLM(_FakeLLM):
    """Gives a new name once the prompt lists the names already taken."""

    def chat_json_with_retry(self, messages, **kwargs):
        data = super().chat_json_with_retry(messages, **kwargs)
        if "already belong to other participants" in messages[-1]["content"]:
            data["name"] = "Phạm Minh Tú"
        return data


def test_custom_persona_is_grounded_and_appended_with_the_next_agent_id(simulation_dirs):
    """A custom role keeps its base role for the protocol and joins the roster after the generated ones."""
    sim_id = _ready_simulation()
    llm = _RenamingLLM()

    profile = generate_custom_profile(sim_id, "Customer", " Security  Officer ", "Data privacy of players", llm, _FakeZep())

    roster = SimulationManager.get_profiles(sim_id)
    assert roster[-1] == profile and len(roster) == 4
    assert (profile["agent_id"], profile["role"], profile["custom_role"]) == (3, "Customer", "Security Officer")
    assert profile["focus"] == "Data privacy of players" and "Data privacy of players" in profile["system_prompt"]
    assert "Role to personalize: Customer (Security Officer)" in llm.prompts[-1]


def test_custom_persona_with_a_taken_name_is_generated_again(simulation_dirs):
    """A name another participant already has is regenerated with the taken names in the prompt."""
    sim_id = _ready_simulation()
    llm = _RenamingLLM()

    profile = generate_custom_profile(sim_id, "BA", "Data Analyst", "Reporting needs", llm, _FakeZep())

    assert len(llm.prompts) == 2 and "Nguyễn BA" in llm.prompts[-1]
    assert profile["name"] == "Phạm Minh Tú"
    # A model that keeps repeating a taken name fails instead of saving a duplicate.
    with pytest.raises(PersonaGenerationError):
        generate_custom_profile(sim_id, "BA", "Data Analyst", "Reporting needs", _FakeLLM(), _FakeZep())


@pytest.mark.parametrize("category, role, focus", [("Customer", " ", "Privacy"), ("Customer", "Officer", ""), (" ", "Officer", "Privacy")])
def test_custom_persona_needs_non_blank_fields(simulation_dirs, category, role, focus):
    sim_id = _ready_simulation()

    with pytest.raises(ValueError):
        generate_custom_profile(sim_id, category, role, focus, _FakeLLM(), _FakeZep())

    assert len(SimulationManager.get_profiles(sim_id)) == 3


@pytest.mark.parametrize("status, profiles_done", [
    (SimulationStatus.RUNNING, True), (SimulationStatus.COMPLETED, True), (SimulationStatus.PREPARING, False),
])
def test_custom_persona_is_refused_once_the_roster_is_locked(simulation_dirs, status, profiles_done):
    sim_id = _ready_simulation()
    state = SimulationManager.get_simulation(sim_id)
    state.status, state.profiles_generated = status, profiles_done
    SimulationManager.save_simulation(state)

    with pytest.raises(RosterLockedError):
        generate_custom_profile(sim_id, "Customer", "Officer", "Privacy", _FakeLLM(), _FakeZep())


def test_custom_persona_can_join_while_the_config_is_still_generating(simulation_dirs):
    sim_id = _ready_simulation()
    state = SimulationManager.get_simulation(sim_id)
    state.status, state.generation_stage = SimulationStatus.PREPARING, "generating_config"
    SimulationManager.save_simulation(state)

    generate_custom_profile(sim_id, "Customer", "Security Officer", "Privacy", _RenamingLLM(), _FakeZep())

    assert len(SimulationManager.get_profiles(sim_id)) == 4


class _RoleDesigningLLM(_RenamingLLM):
    """Seats any new role category as a Domain Expert with its own stance and rules."""

    def __init__(self, blueprint=None):
        super().__init__()
        self.blueprint = blueprint

    def chat_json_with_retry(self, messages, json_schema=None, schema_name="response", **kwargs):
        if schema_name != "role_blueprint":
            return super().chat_json_with_retry(messages, json_schema=json_schema, schema_name=schema_name, **kwargs)
        self.prompts.append(messages[-1]["content"])
        return self.blueprint or {
            "seat": "Domain Expert",
            "system_prompt": "You are the Legal Counsel guarding player data.",
            "thinking_rules": ["Ask which personal data each flow stores."],
            "graph_focus": "personal data, consent",
            "profession": "Legal counsel",
        }


def test_a_new_role_category_gets_an_llm_blueprint_seated_in_a_protocol_role(simulation_dirs):
    """A category outside the base roles is designed by the LLM and speaks in the seat it fits best."""
    sim_id = _ready_simulation()
    llm = _RoleDesigningLLM()

    profile = generate_custom_profile(sim_id, "Legal", "Legal Counsel", "Player data privacy", llm, _FakeZep())

    assert "Category: Legal" in llm.prompts[0]
    assert (profile["role"], profile["role_category"], profile["custom_role"]) == ("Domain Expert", "Legal", "Legal Counsel")
    assert profile["system_prompt"].startswith("You are the Legal Counsel guarding player data.")
    assert profile["thinking_rules"] == ["Ask which personal data each flow stores."]
    assert profile["profession"] and len(SimulationManager.get_profiles(sim_id)) == 4


def test_a_base_category_by_its_display_name_skips_the_role_design(simulation_dirs):
    sim_id = _ready_simulation()
    llm = _RoleDesigningLLM()

    profile = generate_custom_profile(sim_id, "business analyst", "Data Analyst", "Reporting", llm, _FakeZep())

    assert profile["role"] == profile["role_category"] == "BA"
    assert not any("Category:" in prompt for prompt in llm.prompts)


def test_an_incomplete_role_blueprint_keeps_the_roster(simulation_dirs):
    sim_id = _ready_simulation()
    llm = _RoleDesigningLLM({"seat": "Pilot", "system_prompt": "x", "thinking_rules": ["y"], "graph_focus": "", "profession": ""})

    with pytest.raises(PersonaGenerationError):
        generate_custom_profile(sim_id, "Legal", "Legal Counsel", "Privacy", llm, _FakeZep())

    assert len(SimulationManager.get_profiles(sim_id)) == 3


def test_custom_persona_failure_keeps_the_roster(simulation_dirs):
    """When the LLM fails no fallback persona is saved, so the user can retry."""
    sim_id = _ready_simulation()
    before = SimulationManager.get_profiles(sim_id)

    with pytest.raises(PersonaGenerationError):
        generate_custom_profile(sim_id, "Customer", "Officer", "Privacy", _FakeLLM(fail={"Customer"}), _FakeZep())

    assert SimulationManager.get_profiles(sim_id) == before


# ---- Simulation config generation ----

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
    """Verify recommended_rounds is clamped to [SIMULATION_MIN_ROUNDS, SIMULATION_MAX_ROUNDS]."""
    fake_llm = _FakeLLMClient([
        {"recommended_rounds": 1, "complexity": "low", "reasoning": "Too small"},
        {"recommended_rounds": 99, "complexity": "high", "reasoning": "Too large"},
        {"recommended_rounds": 12, "complexity": "medium", "reasoning": "Normal"},
    ])

    generator = SimulationConfigGenerator(llm_client=fake_llm)

    res1 = generator._generate_round_config("context", "doc text", [])
    assert res1["recommended_rounds"] == Config.SIMULATION_MIN_ROUNDS
    assert res1["complexity"] == "low"

    res2 = generator._generate_round_config("context", "doc text", [])
    assert res2["recommended_rounds"] == Config.SIMULATION_MAX_ROUNDS
    assert res2["complexity"] == "high"

    res3 = generator._generate_round_config("context", "doc text", [])
    assert res3["recommended_rounds"] == 12
    assert res3["complexity"] == "medium"


def test_round_bands_split_the_range_in_thirds():
    """Bands cover the whole range without overlap and are omitted when the range is too narrow."""
    assert _round_bands(10, 50) == (
        "Calibrate against these bands: low complexity 10-23 rounds, medium 24-36, high 37-50. "
        "Set complexity to the band your round count falls in. "
    )
    assert "low complexity 5-6 rounds, medium 7-7, high 8-9" in _round_bands(5, 9)
    assert _round_bands(10, 12) == ""
    assert _round_bands(10, 10) == ""


def test_meeting_prompts_take_roles_from_the_agents():
    """Round and seed prompts name the agents' roles and read concerns from the persona registry."""
    fake_llm = _FakeLLMClient([
        {"recommended_rounds": 12, "complexity": "low", "reasoning": ""},
        {"initial_posts": [{"content": "Seed", "poster_type": "Tester"}]},
    ])
    agents = [{"agent_id": 0, "role": "Customer"}, {"agent_id": 1, "role": "Tester"}]
    generator = SimulationConfigGenerator(llm_client=fake_llm)

    generator._generate_round_config("context", "doc", [], agents)
    generator._generate_event_config("context", agents)

    round_prompt = fake_llm.messages_history[0][0]["content"]
    event_prompt = fake_llm.messages_history[1][0]["content"]
    assert "these roles: Customer, Tester " in round_prompt and "Domain Expert" not in round_prompt
    assert f"- Customer: {get_base_persona('Customer').graph_focus}\n- Tester\n" in event_prompt
    assert "Domain Expert" not in event_prompt


def test_round_config_fallback_heuristic_on_llm_error():
    """When LLM round estimation fails, generator uses heuristic fallback without failing flow."""
    fake_llm = _FakeLLMClient([
        LLMResponseError("LLM quota exceeded"),
        LLMResponseError("LLM quota exceeded"),
        LLMResponseError("LLM quota exceeded"),
    ])

    generator = SimulationConfigGenerator(llm_client=fake_llm)

    short_doc_res = generator._generate_round_config("context", "short text", [])
    assert Config.SIMULATION_MIN_ROUNDS <= short_doc_res["recommended_rounds"] <= Config.SIMULATION_MAX_ROUNDS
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
    assert large_doc_res["recommended_rounds"] >= 8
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
        {"recommended_rounds": 12, "complexity": "medium", "reasoning": "Modular booking and auth system"},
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
    assert config.round_config.recommended_rounds == 12
    assert config.round_config.complexity == "medium"
    assert config.event_config.hot_topics == ["Payment Gateway Integration", "Refund Policy"]
    assert len(config.event_config.initial_posts) == 2
    assert config.event_config.initial_posts[0].post_id == "seed_1"
    assert config.event_config.initial_posts[0].poster_agent_id == 0
    assert config.llm_model == "test-model-4o"
    assert [p[1] for p in progress_records] == [10, 40, 80, 100]
    assert "agent_configs" not in config.to_dict()


def test_generate_config_uses_round_config_only():
    """Round count lives only in round_config; no OASIS-style time_config is written."""
    fake_llm = _FakeLLMClient([
        {"recommended_rounds": 13, "complexity": "high", "reasoning": "Many integrations"},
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

    assert config.round_config.recommended_rounds == 13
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


def test_event_prompt_writes_the_workshop_narrative():
    """The event prompt asks for a discussion arc that stays inside the brief, not a product summary."""
    fake_llm = _FakeLLMClient([{"initial_posts": [{"content": "Seed"}]}])
    SimulationConfigGenerator(llm_client=fake_llm)._generate_event_config("context")

    system_prompt = fake_llm.messages_history[0][0]["content"]
    assert "narrative_direction: how the workshop should unfold" in system_prompt
    assert "outcome the meeting should reach" in system_prompt
    assert "do not assert facts the brief or knowledge graph does not support" in system_prompt
    schema = fake_llm.schemas[0][1]
    narrative = schema["properties"]["narrative_direction"]
    assert "2-4 sentences" in narrative["description"]


def test_requests_use_structured_output_schemas():
    """Both LLM calls send a JSON schema; seed posters may be any agent role."""
    fake_llm = _FakeLLMClient([
        {"recommended_rounds": 8, "complexity": "medium", "reasoning": "r"},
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
    post_item = event_schema["properties"]["initial_posts"]["items"]
    assert post_item["properties"]["priority"]["enum"] == ["must", "should", "could"]
    assert "priority" in post_item["required"]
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
            {"content": "Customer need", "poster_type": "Customer", "priority": "must"},
            {"content": "BA question", "poster_type": "BA", "priority": "could"},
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
    assert [p["priority"] for p in posts] == ["must", "could", "should", "should", "should"]
    assert [p["priority"] for p in assigned] == ["must", "could", "should", "should", "should"]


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
        {"recommended_rounds": 12, "complexity": "medium", "reasoning": "Moderate scope"},
        {"initial_posts": [{"content": "I want hourly booking", "poster_type": "Customer"}]},
    ])

    config = generate_and_save_config(sim_id, llm_client=fake_llm)

    assert SimulationManager.get_config(sim_id) == config.to_dict()
    assert config.round_config.recommended_rounds == 12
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
        {"recommended_rounds": 8},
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
        {"recommended_rounds": 7, "complexity": "medium", "reasoning": "Vừa phải"},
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


def test_config_with_retired_agent_fields_still_loads():
    """Older configs that still carry retired agent_configs load cleanly without them."""
    params = SimulationParameters.from_dict({
        "simulation_id": "sim_123456789abc", "project_id": "proj_abcdef123456", "graph_id": None,
        "round_config": {"recommended_rounds": 5},
        "agent_configs": [{"agent_id": 0, "role": "Customer", "activity_level": 0.9, "stance": "supportive",
                           "sentiment_bias": 0.7, "influence_weight": 1.2}],
    })

    assert params.round_config.recommended_rounds == 5
    assert "agent_configs" not in params.to_dict()


# ---- Meeting runner ----

@pytest.fixture()
def prepared_sim(tmp_path, monkeypatch):
    """A simulation in READY state with a generated config, stored in a temp directory."""
    monkeypatch.setattr(SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "simulations"))
    state = SimulationManager.create_simulation("proj_abcdef123456", "graph_1")
    SimulationManager.save_config(state.simulation_id, {"round_config": {"recommended_rounds": 7}, "event_config": {"initial_posts": []}})
    state.status = SimulationStatus.READY
    state.config_generated = True
    SimulationManager.save_simulation(state)
    yield state.simulation_id
    SimulationRunner._processes.pop(state.simulation_id, None)
    SimulationRunner._monitors.pop(state.simulation_id, None)


class _FakeProcess:
    def __init__(self, exit_code=0):
        self.pid = 4242
        self.exit_code = exit_code
        self.released = threading.Event()

    def poll(self):
        return self.exit_code if self.released.is_set() else None

    def wait(self, timeout=None):
        self.released.wait(5 if timeout is None else timeout)
        return self.exit_code


def _wait_for_status(sim_id, expected, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if SimulationManager.get_simulation(sim_id).status is expected:
            return True
        time.sleep(0.05)
    return False


def test_resolve_max_rounds_prefers_a_valid_custom_value():
    """A custom value within range wins; otherwise the config's estimate is used."""
    config = {"round_config": {"recommended_rounds": 9}}

    assert resolve_recommended_rounds(config) == 9
    assert resolve_recommended_rounds(config, Config.SIMULATION_MIN_ROUNDS) == Config.SIMULATION_MIN_ROUNDS
    for bad in (True, "10", 10.0, Config.SIMULATION_MAX_ROUNDS + 1):
        with pytest.raises(SimulationRunError):
            resolve_recommended_rounds(config, bad)
    with pytest.raises(SimulationRunError, match="no estimated recommended_rounds"):
        resolve_recommended_rounds({})


def test_start_launches_script_and_completes(prepared_sim):
    """Start runs the meeting script with the resolved rounds and syncs a completed run."""
    process = _FakeProcess()
    launched = {}

    def fake_popen(cmd, **kwargs):
        launched.update(cmd=cmd, cwd=kwargs["cwd"])
        return process

    run = SimulationRunner.start(prepared_sim, popen=fake_popen)

    assert run.total_rounds == 7 and run.pid == 4242
    assert launched["cmd"][-4:] == ["--simulation-id", prepared_sim, "--recommended-rounds", "7"]
    assert SimulationManager.get_simulation(prepared_sim).status is SimulationStatus.RUNNING
    with pytest.raises(SimulationRunError, match="already running"):
        SimulationRunner.start(prepared_sim, popen=fake_popen)

    store = RunStore(launched["cwd"])
    store.save_state(RunState(prepared_sim, status=RunStatus.COMPLETED, total_rounds=7, end_reason="recommended_rounds"))
    process.released.set()

    assert _wait_for_status(prepared_sim, SimulationStatus.COMPLETED)


def test_start_keeps_the_shared_project_graph(prepared_sim):
    """Start binds a simulation without a graph_id to its project's shared graph and keeps it across runs."""
    project = ProjectManager.create_project(name="SharedGraph")
    project.graph_id = "graph_shared"
    ProjectManager.save_project(project)
    state = SimulationManager.get_simulation(prepared_sim)
    state.project_id = project.project_id
    state.graph_id = None
    SimulationManager.save_simulation(state)

    SimulationRunner.start(prepared_sim, popen=lambda cmd, **kwargs: _FakeProcess())

    assert SimulationManager.get_simulation(prepared_sim).graph_id == "graph_shared"


def test_start_passes_the_graph_memory_choice_to_the_script(prepared_sim):
    """An explicit graph memory choice becomes a script flag; leaving it out keeps the config default."""
    process = _FakeProcess()
    launched = {}

    def fake_popen(cmd, **kwargs):
        launched.update(cmd=cmd, cwd=kwargs["cwd"])
        return process

    SimulationRunner.start(prepared_sim, popen=fake_popen, enable_graph_memory_update=False)

    assert launched["cmd"][-1] == "--no-graph-memory"
    RunStore(launched["cwd"]).save_state(RunState(prepared_sim, status=RunStatus.COMPLETED, total_rounds=7))
    process.released.set()
    assert _wait_for_status(prepared_sim, SimulationStatus.COMPLETED)


def test_start_rejects_unprepared_simulation(prepared_sim):
    """A simulation without a generated config cannot start."""
    state = SimulationManager.get_simulation(prepared_sim)
    state.config_generated = False
    SimulationManager.save_simulation(state)

    with pytest.raises(SimulationRunError, match="not prepared"):
        SimulationRunner.start(prepared_sim, popen=lambda *a, **k: _FakeProcess())


def test_finish_marks_crashes_failed_and_killed_stops_stopped(prepared_sim):
    """A process that dies mid-run fails with its log tail; one killed after a stop request is stopped."""
    store = RunStore(SimulationManager.sim_dir(prepared_sim))
    store.save_state(RunState(prepared_sim, status=RunStatus.RUNNING))
    with open(store.log_path, "w", encoding="utf-8") as f:
        f.write("Traceback: boom")

    assert SimulationRunner.finish(prepared_sim, 1) is SimulationStatus.FAILED
    assert "boom" in SimulationManager.get_simulation(prepared_sim).error

    store.save_state(RunState(prepared_sim, status=RunStatus.RUNNING))
    store.request_stop()
    assert SimulationRunner.finish(prepared_sim, 1) is SimulationStatus.STOPPED
    assert store.load_state().end_reason == "stopped"


def _dead_pid():
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait()
    return process.pid


def _mark_running(sim_id, **run_fields):
    store = RunStore(SimulationManager.sim_dir(sim_id))
    store.save_state(RunState(sim_id, status=RunStatus.RUNNING, total_rounds=7, **run_fields))
    state = SimulationManager.get_simulation(sim_id)
    state.status = SimulationStatus.RUNNING
    SimulationManager.save_simulation(state)
    return store


def _kill_fakes_on_terminate(monkeypatch, *processes):
    by_pid = {process.pid: process for process in processes}
    monkeypatch.setattr(simulation_runner, "_terminate_pid", lambda pid: by_pid[pid].released.set())


def test_pid_alive_tells_a_live_meeting_from_a_dead_or_reused_pid():
    """A live pid is alive, a finished one is not, and a pid created after the run started is a reuse."""
    assert simulation_runner._pid_alive(os.getpid())
    assert not simulation_runner._pid_alive(_dead_pid())
    assert not simulation_runner._pid_alive(None)
    assert not simulation_runner._pid_alive(os.getpid(), started_at="2000-01-01T00:00:00+00:00")


def test_run_status_fails_a_run_whose_process_died(prepared_sim):
    """A run left running by a server that died is failed with an explanation, and can be started again."""
    _mark_running(prepared_sim, pid=_dead_pid())

    status = SimulationRunner.get_run_status(prepared_sim)

    assert status["status"] == "failed" and status["process_alive"] is False
    assert "no longer running" in status["error"]
    assert SimulationManager.get_simulation(prepared_sim).status is SimulationStatus.FAILED
    process = _FakeProcess()
    assert SimulationRunner.start(prepared_sim, popen=lambda *a, **k: process).pid == process.pid
    RunStore(SimulationManager.sim_dir(prepared_sim)).save_state(RunState(prepared_sim, status=RunStatus.COMPLETED))
    process.released.set()
    assert _wait_for_status(prepared_sim, SimulationStatus.COMPLETED)


def test_reconcile_syncs_a_session_left_running_by_a_finished_run(prepared_sim):
    """A run that recorded its own end keeps that result; only the stale session status is corrected."""
    store = _mark_running(prepared_sim)
    store.save_state(RunState(prepared_sim, status=RunStatus.COMPLETED, total_rounds=7, end_reason="recommended_rounds"))

    SimulationRunner.reconcile(prepared_sim)

    assert store.load_state().status is RunStatus.COMPLETED
    assert SimulationManager.get_simulation(prepared_sim).status is SimulationStatus.COMPLETED


def test_reconcile_leaves_a_run_whose_process_still_lives(prepared_sim):
    """A live pid outside this server keeps its run running."""
    store = _mark_running(prepared_sim, pid=os.getpid())

    SimulationRunner.reconcile(prepared_sim)

    assert store.load_state().status is RunStatus.RUNNING
    assert SimulationManager.get_simulation(prepared_sim).status is SimulationStatus.RUNNING


def test_stop_settles_a_run_no_process_owns(prepared_sim):
    """Stopping a run whose process is gone records it as stopped instead of refusing."""
    store = _mark_running(prepared_sim, pid=_dead_pid())

    assert SimulationRunner.stop(prepared_sim) is True
    assert store.load_state().status is RunStatus.STOPPED
    assert SimulationManager.get_simulation(prepared_sim).status is SimulationStatus.STOPPED
    assert SimulationRunner.stop(prepared_sim) is False


def test_force_start_stops_the_running_meeting_first(prepared_sim, monkeypatch):
    """force kills the live meeting, waits until it is recorded as stopped, then starts a new one."""
    old, new = _FakeProcess(), _FakeProcess()
    new.pid = 5151
    _kill_fakes_on_terminate(monkeypatch, old, new)
    SimulationRunner.start(prepared_sim, popen=lambda *a, **k: old)

    run = SimulationRunner.start(prepared_sim, popen=lambda *a, **k: new, force=True)

    assert run.pid == 5151 and SimulationRunner._registered(prepared_sim) is new
    assert SimulationManager.get_simulation(prepared_sim).status is SimulationStatus.RUNNING
    RunStore(SimulationManager.sim_dir(prepared_sim)).save_state(RunState(prepared_sim, status=RunStatus.COMPLETED))
    new.released.set()
    assert _wait_for_status(prepared_sim, SimulationStatus.COMPLETED)


def test_start_closes_the_environment_a_finished_meeting_kept_open(prepared_sim):
    """Starting again without force closes the open environment of the finished run instead of refusing."""
    old, new = _FakeProcess(), _FakeProcess()
    new.pid = 5151
    SimulationRunner.start(prepared_sim, popen=lambda *a, **k: old)
    store = RunStore(SimulationManager.sim_dir(prepared_sim))
    store.save_state(RunState(prepared_sim, status=RunStatus.COMPLETED, pid=old.pid, end_reason="recommended_rounds"))
    store.set_env_status("alive")

    def close_on_stop():  # the open environment closes once the stop flag appears
        deadline = time.monotonic() + 5
        while not store.stop_requested() and time.monotonic() < deadline:
            time.sleep(0.02)
        store.set_env_status("stopped")
        old.released.set()

    threading.Thread(target=close_on_stop, daemon=True).start()
    run = SimulationRunner.start(prepared_sim, popen=lambda *a, **k: new)

    assert run.pid == 5151 and SimulationRunner._registered(prepared_sim) is new
    assert not store.stop_requested() and store.env_status() == {}
    store.save_state(RunState(prepared_sim, status=RunStatus.COMPLETED))
    new.released.set()
    assert _wait_for_status(prepared_sim, SimulationStatus.COMPLETED)


def test_env_status_needs_the_recorded_status_and_a_live_process(prepared_sim):
    """The environment counts as open only while its status file says alive and its process still runs."""
    store = RunStore(SimulationManager.sim_dir(prepared_sim))
    assert SimulationRunner.env_status(prepared_sim)["env_alive"] is False

    store.set_env_status("alive")
    store.save_state(RunState(prepared_sim, status=RunStatus.COMPLETED, pid=_dead_pid()))
    assert SimulationRunner.env_status(prepared_sim)["env_alive"] is False  # its process is gone

    SimulationRunner._processes[prepared_sim] = _FakeProcess()
    status = SimulationRunner.env_status(prepared_sim)
    assert status["env_alive"] is True and status["status"] == "alive" and status["updated_at"]

    store.set_env_status("stopped")
    assert SimulationRunner.env_status(prepared_sim)["status"] == "stopped"


def test_close_env_sends_close_env_and_reports_the_answer(prepared_sim):
    """close_env asks the open environment to close and reports its answer; a closed one needs no command."""
    store = RunStore(SimulationManager.sim_dir(prepared_sim))
    assert SimulationRunner.close_env(prepared_sim)["closed"] is True
    assert not os.path.isdir(store.commands_dir)

    store.set_env_status("alive")
    SimulationRunner._processes[prepared_sim] = _FakeProcess()
    received = []

    def answer():
        server = CommandServer(store)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            command = server.poll()
            if command is not None:
                received.append(command.command_type)
                server.respond(command, CommandStatus.COMPLETED, {"message": "Environment is closing"})
                return
            time.sleep(0.02)

    thread = threading.Thread(target=answer, daemon=True)
    thread.start()
    result = SimulationRunner.close_env(prepared_sim, timeout=5)
    thread.join()

    assert result["closed"] is True and result["message"] == "Environment is closing"
    assert received == ["close_env"]
    assert SimulationRunner.close_env(prepared_sim, timeout=0.2)["closed"] is False  # nothing answers


def test_a_finished_run_with_an_open_environment_keeps_its_end(prepared_sim):
    """A completed run whose process still holds the environment syncs the session, and a later non-zero exit keeps it completed."""
    store = RunStore(SimulationManager.sim_dir(prepared_sim))
    store.save_state(RunState(prepared_sim, status=RunStatus.COMPLETED, end_reason="recommended_rounds"))
    state = SimulationManager.get_simulation(prepared_sim)
    state.status = SimulationStatus.RUNNING
    SimulationManager.save_simulation(state)
    SimulationRunner._processes[prepared_sim] = _FakeProcess()

    SimulationRunner.reconcile(prepared_sim)

    assert SimulationManager.get_simulation(prepared_sim).status is SimulationStatus.COMPLETED
    assert SimulationRunner.finish(prepared_sim, 1) is SimulationStatus.COMPLETED
    assert store.load_state().status is RunStatus.COMPLETED


def test_cleanup_all_stops_running_meetings_and_records_them_stopped(prepared_sim, monkeypatch):
    """On server shutdown every running meeting is killed and recorded as stopped."""
    process = _FakeProcess()
    _kill_fakes_on_terminate(monkeypatch, process)
    SimulationRunner.start(prepared_sim, popen=lambda *a, **k: process)

    SimulationRunner.cleanup_all()

    store = RunStore(SimulationManager.sim_dir(prepared_sim))
    assert store.load_state().status is RunStatus.STOPPED and store.load_state().end_reason == "stopped"
    assert SimulationManager.get_simulation(prepared_sim).status is SimulationStatus.STOPPED


def test_terminating_a_process_that_is_already_gone_is_ignored(monkeypatch):
    monkeypatch.setattr(
        simulation_runner.psutil, "Process", lambda pid: (_ for _ in ()).throw(psutil.NoSuchProcess(pid))
    )

    simulation_runner._terminate_pid(1234)


def test_terminating_a_process_tree_kills_each_live_process(monkeypatch):
    killed = []

    class _TreeProcess:
        def __init__(self, pid, error=None):
            self.pid = pid
            self.error = error

        def kill(self):
            if self.error is not None:
                raise self.error
            killed.append(self.pid)

    root = SimpleNamespace(
        pid=1,
        children=lambda recursive: [
            _TreeProcess(2),
            _TreeProcess(3, psutil.NoSuchProcess(3)),
            _TreeProcess(4, psutil.AccessDenied(4)),
        ],
        kill=lambda: killed.append(1),
    )
    monkeypatch.setattr(simulation_runner.psutil, "Process", lambda pid: root)

    simulation_runner._terminate_pid(1)

    assert killed == [2, 1]


def test_a_zombie_process_is_not_alive(monkeypatch):
    monkeypatch.setattr(
        simulation_runner.psutil, "Process", lambda pid: SimpleNamespace(status=lambda: psutil.STATUS_ZOMBIE)
    )

    assert simulation_runner._pid_alive(1234) is False


def test_a_process_we_cannot_inspect_is_assumed_alive(monkeypatch):
    monkeypatch.setattr(
        simulation_runner.psutil, "Process", lambda pid: (_ for _ in ()).throw(psutil.AccessDenied(pid))
    )

    assert simulation_runner._pid_alive(1234) is True


def test_starting_an_unknown_simulation_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "simulations"))

    with pytest.raises(SimulationRunError, match="Simulation not found"):
        SimulationRunner.start("sim_000000000000", popen=lambda *a, **k: _FakeProcess())


def test_a_launch_that_fails_leaves_the_simulation_untouched(prepared_sim):
    def failing_popen(cmd, **kwargs):
        raise OSError("cannot spawn")

    with pytest.raises(OSError, match="cannot spawn"):
        SimulationRunner.start(prepared_sim, popen=failing_popen)

    assert SimulationManager.get_simulation(prepared_sim).status is SimulationStatus.READY
    assert SimulationRunner.is_running(prepared_sim) is False


def test_a_forced_start_without_a_registered_process_settles_any_leftover_run(prepared_sim):
    process = _FakeProcess()

    run = SimulationRunner.start(prepared_sim, popen=lambda *a, **k: process, force=True)

    assert run.pid == process.pid
    store = RunStore(SimulationManager.sim_dir(prepared_sim))
    store.save_state(RunState(prepared_sim, status=RunStatus.COMPLETED))
    process.released.set()
    assert _wait_for_status(prepared_sim, SimulationStatus.COMPLETED)


def test_a_restart_that_cannot_settle_the_old_run_is_refused(prepared_sim, monkeypatch):
    process = _FakeProcess()
    SimulationRunner._processes[prepared_sim] = process
    _mark_running(prepared_sim)
    monkeypatch.setattr(simulation_runner, "_terminate_pid", lambda pid: None)

    with pytest.raises(SimulationRunError, match="still stopping"):
        SimulationRunner._stop_for_restart(prepared_sim)


def test_stopping_a_run_whose_process_lives_outside_the_server_kills_it(prepared_sim, monkeypatch):
    _mark_running(prepared_sim, pid=os.getpid())
    killed = []
    monkeypatch.setattr(simulation_runner, "_terminate_pid", killed.append)

    assert SimulationRunner.stop(prepared_sim) is True
    assert killed == [os.getpid()]


def test_cleanup_all_records_a_meeting_whose_monitor_is_gone(prepared_sim, monkeypatch):
    process = _FakeProcess()
    process.released.set()
    SimulationRunner._processes[prepared_sim] = process
    monkeypatch.setattr(simulation_runner, "_terminate", lambda proc: None)

    SimulationRunner.cleanup_all()

    store = RunStore(SimulationManager.sim_dir(prepared_sim))
    assert store.load_state().status is RunStatus.STOPPED


def test_cleanup_all_keeps_going_when_one_meeting_cannot_be_stopped(prepared_sim, monkeypatch):
    process = _FakeProcess()
    process.released.set()
    SimulationRunner._processes[prepared_sim] = process
    monkeypatch.setattr(
        simulation_runner, "_terminate", lambda proc: (_ for _ in ()).throw(RuntimeError("ipc broken"))
    )

    SimulationRunner.cleanup_all()  # the failure is logged instead of leaving the shutdown half done


def test_register_cleanup_only_wires_once(monkeypatch):
    monkeypatch.setattr(SimulationRunner, "_cleanup_registered", True)
    registered = []
    monkeypatch.setattr(simulation_runner.atexit, "register", registered.append)

    SimulationRunner.register_cleanup()

    assert registered == []


def test_register_cleanup_wires_atexit_and_every_signal_it_can(monkeypatch):
    monkeypatch.setattr(SimulationRunner, "_cleanup_registered", False)
    handlers, cleanup_calls = {}, []
    monkeypatch.setattr(SimulationRunner, "cleanup_all", lambda: cleanup_calls.append(True))
    monkeypatch.setattr(simulation_runner.atexit, "register", lambda fn: handlers.setdefault("atexit", fn))
    monkeypatch.setattr(simulation_runner.signal, "getsignal", lambda signum: previous)
    monkeypatch.setattr(
        simulation_runner.signal, "signal", lambda signum, handler: handlers.__setitem__(signum, handler)
    )
    monkeypatch.setattr(simulation_runner.signal, "SIGHUP", None, raising=False)
    previous_calls = []

    def previous(signum, frame):
        previous_calls.append(signum)

    SimulationRunner.register_cleanup()

    assert handlers["atexit"] is not None
    assert signal.SIGINT in handlers and signal.SIGTERM in handlers
    handlers[signal.SIGINT](2, None)
    assert cleanup_calls == [True] and previous_calls == [2]


def test_a_signal_with_a_non_callable_previous_handler_becomes_a_keyboard_interrupt(monkeypatch):
    monkeypatch.setattr(SimulationRunner, "_cleanup_registered", False)
    monkeypatch.setattr(SimulationRunner, "cleanup_all", lambda: None)
    handlers = {}
    monkeypatch.setattr(simulation_runner.atexit, "register", lambda fn: None)
    monkeypatch.setattr(simulation_runner.signal, "getsignal", lambda signum: signal.SIG_DFL)
    monkeypatch.setattr(
        simulation_runner.signal, "signal", lambda signum, handler: handlers.setdefault(signum, handler)
    )
    monkeypatch.setattr(simulation_runner.signal, "SIGHUP", None, raising=False)

    SimulationRunner.register_cleanup()

    with pytest.raises(KeyboardInterrupt):
        handlers[signal.SIGINT](2, None)


def test_register_cleanup_survives_a_signal_it_cannot_patch(monkeypatch):
    monkeypatch.setattr(SimulationRunner, "_cleanup_registered", False)
    monkeypatch.setattr(simulation_runner.atexit, "register", lambda fn: None)
    monkeypatch.setattr(simulation_runner.signal, "getsignal", lambda signum: None)
    monkeypatch.setattr(
        simulation_runner.signal,
        "signal",
        lambda signum, handler: (_ for _ in ()).throw(ValueError("not the main thread")),
    )

    SimulationRunner.register_cleanup()  # atexit is enough; no signal handler was installed


# ---- Simulation session API ----

@pytest.fixture()
def session_client(tmp_path, monkeypatch):
    """Flask test session_client with isolated project + simulation storage."""
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", str(tmp_path / "uploads"))
    monkeypatch.setattr(
        ProjectManager, "PROJECTS_DIR", str(tmp_path / "uploads" / "projects")
    )
    monkeypatch.setattr(
        SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "uploads" / "simulations")
    )
    app = create_app()
    app.config.update(TESTING=True)
    with app.test_client() as test_client:
        yield test_client


def _make_project() -> str:
    return ProjectManager.create_project(name="Demo").project_id


def test_create_requires_project_id(session_client):
    assert session_client.post("/api/simulation/create", json={}).status_code == 400


def test_create_unknown_project_returns_404(session_client):
    resp = session_client.post("/api/simulation/create", json={"project_id": "proj_000000000000"})
    assert resp.status_code == 404


def test_create_and_get(session_client):
    pid = _make_project()
    resp = session_client.post("/api/simulation/create", json={"project_id": pid})
    assert resp.status_code == 201
    sim = resp.get_json()["data"]
    assert sim["project_id"] == pid
    assert re.match(r"^sim_[0-9a-f]{12}$", sim["simulation_id"])
    assert sim["status"] == "created"

    got = session_client.get(f"/api/simulation/{sim['simulation_id']}")
    assert got.status_code == 200
    body = got.get_json()["data"]
    assert body["simulation_id"] == sim["simulation_id"]
    assert body["has_config"] is False
    assert body["has_profiles"] is False


def test_create_defaults_graph_id_from_project(session_client):
    """A new simulation shares the project's graph and ignores any foreign graph_id in the body."""
    project = ProjectManager.create_project(name="WithGraph")
    project.graph_id = "graph_abc"
    ProjectManager.save_project(project)
    resp = session_client.post("/api/simulation/create", json={"project_id": project.project_id, "graph_id": "graph_other"})
    assert resp.get_json()["data"]["graph_id"] == "graph_abc"


def test_get_invalid_and_missing(session_client):
    assert session_client.get("/api/simulation/not-a-valid-id").status_code == 404
    assert session_client.get("/api/simulation/sim_000000000000").status_code == 404


def test_list_simulations(session_client):
    pid = _make_project()
    session_client.post("/api/simulation/create", json={"project_id": pid})
    session_client.post("/api/simulation/create", json={"project_id": pid})
    resp = session_client.get("/api/simulation/list")
    assert resp.status_code == 200
    assert len(resp.get_json()["data"]) == 2


# ---- Prepare and profiles API ----

def _fake_profiles(sim_id, progress_callback=None, llm_client=None):
    profiles = [
        {"agent_id": 0, "role": "Customer", "name": "Alice"},
        {"agent_id": 1, "role": "BA", "name": "Bob"},
        {"agent_id": 2, "role": "Domain Expert", "name": "Carol"},
    ]
    SimulationManager.save_profiles(sim_id, profiles)
    state = SimulationManager.get_simulation(sim_id)
    state.profiles_generated = True
    state.generation_stage = "generating_config"
    SimulationManager.save_simulation(state)
    return profiles


def _fake_config(sim_id, progress_callback=None, llm_client=None):
    config = {
        "simulation_id": sim_id,
        "project_id": "proj_demo",
        "round_config": {"recommended_rounds": 10},
        "event_config": {"initial_posts": []},
    }
    SimulationManager.save_config(sim_id, config)
    state = SimulationManager.get_simulation(sim_id)
    state.config_generated = True
    state.status = SimulationStatus.READY
    state.generation_stage = "completed"
    SimulationManager.save_simulation(state)
    return config


@pytest.mark.parametrize("minimum,maximum", [(5, 20), (2, 8), (12, 12)])
def test_config_realtime_round_limits_match_save_validation(session_client, monkeypatch, minimum, maximum):
    """The slider's advertised bounds match config validation, even before config generation."""
    monkeypatch.setattr(Config, "SIMULATION_MIN_ROUNDS", minimum)
    monkeypatch.setattr(Config, "SIMULATION_MAX_ROUNDS", maximum)
    sim_id = SimulationManager.create_simulation(project_id="proj_demo").simulation_id

    response = session_client.get(f"/api/simulation/{sim_id}/config/realtime")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["config"] is None
    assert data["round_limits"] == {"min": minimum, "max": maximum}

    _fake_config(sim_id)
    data = session_client.get(f"/api/simulation/{sim_id}/config/realtime").get_json()["data"]
    assert data["round_limits"] == {"min": minimum, "max": maximum}

    for rounds in (minimum, maximum):
        saved = session_client.put(
            f"/api/simulation/{sim_id}/config", json={"round_config": {"recommended_rounds": rounds}}
        )
        assert saved.status_code == 200
        assert SimulationManager.get_config(sim_id)["round_config"]["recommended_rounds"] == rounds
    for rounds in (minimum - 1, maximum + 1):
        rejected = session_client.put(
            f"/api/simulation/{sim_id}/config", json={"round_config": {"recommended_rounds": rounds}}
        )
        assert rejected.status_code == 400
        assert f"between {minimum} and {maximum}" in rejected.get_json()["error"]


@pytest.fixture()
def prepare_client(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", str(tmp_path / "uploads"))
    monkeypatch.setattr(
        SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "uploads" / "simulations")
    )
    monkeypatch.setattr(
        "app.api.simulation_routes.generate_and_save_profiles", _fake_profiles
    )
    monkeypatch.setattr(
        "app.api.simulation_routes.generate_and_save_config", _fake_config
    )
    app = create_app()
    app.config.update(TESTING=True)
    with app.test_client() as test_client:
        yield test_client


def _wait_ready(prepare_client, sim_id, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = prepare_client.get(f"/api/simulation/{sim_id}").get_json()["data"]
        if body["status"] in ("ready", "failed"):
            return body
        time.sleep(0.05)
    raise AssertionError("simulation did not reach a terminal prepare state in time")


def test_prepare_invalid_id(prepare_client):
    assert prepare_client.post("/api/simulation/prepare", json={"simulation_id": "x"}).status_code == 400


def test_prepare_missing_sim(prepare_client):
    resp = prepare_client.post("/api/simulation/prepare", json={"simulation_id": "sim_000000000000"})
    assert resp.status_code == 404


def test_prepare_generates_profiles_and_config(prepare_client):
    sim_id = SimulationManager.create_simulation(project_id="proj_demo").simulation_id

    resp = prepare_client.post("/api/simulation/prepare", json={"simulation_id": sim_id})
    assert resp.status_code == 202
    assert resp.get_json()["data"]["task_id"]

    body = _wait_ready(prepare_client, sim_id)
    assert body["status"] == "ready"
    assert body["has_profiles"] is True
    assert body["has_config"] is True

    # Profiles endpoints.
    profs = prepare_client.get(f"/api/simulation/{sim_id}/profiles")
    assert profs.status_code == 200
    assert len(profs.get_json()["data"]) == 3

    rt = prepare_client.get(f"/api/simulation/{sim_id}/profiles/realtime").get_json()["data"]
    assert rt["count"] == 3
    assert rt["profiles_generated"] is True


def test_prepare_is_idempotent_when_ready(prepare_client):
    sim_id = SimulationManager.create_simulation(project_id="proj_demo").simulation_id
    prepare_client.post("/api/simulation/prepare", json={"simulation_id": sim_id})
    _wait_ready(prepare_client, sim_id)

    again = prepare_client.post("/api/simulation/prepare", json={"simulation_id": sim_id})
    assert again.status_code == 200
    assert again.get_json()["data"]["already_prepared"] is True


def test_profiles_404_before_generation(prepare_client):
    sim_id = SimulationManager.create_simulation(project_id="proj_demo").simulation_id
    assert prepare_client.get(f"/api/simulation/{sim_id}/profiles").status_code == 404


# ---- Meeting control & monitoring API ----

def test_run_status_404_before_any_run(session_client):
    """A simulation that has never run has no run state to report."""
    sim_id = SimulationManager.create_simulation(project_id="proj_abcdef123456").simulation_id
    assert session_client.get(f"/api/simulation/{sim_id}/run-status").status_code == 404
    assert session_client.get("/api/simulation/not-a-valid-id/run-status").status_code == 404


def test_run_status_reports_saved_progress(session_client):
    """run-status reflects the persisted RunState and whether a process is alive here."""
    sim_id = SimulationManager.create_simulation(project_id="proj_abcdef123456").simulation_id
    # A live pid this server does not own: the run keeps running but no process is held here.
    RunStore(SimulationManager.sim_dir(sim_id)).save_state(
        RunState(sim_id, status=RunStatus.RUNNING, total_rounds=7, current_round=3, utterance_count=12, pid=os.getpid())
    )

    data = session_client.get(f"/api/simulation/{sim_id}/run-status").get_json()["data"]
    assert data["status"] == "running"
    assert data["current_round"] == 3 and data["total_rounds"] == 7
    assert data["utterance_count"] == 12 and data["process_alive"] is False


def test_stop_invalid_and_not_running(session_client):
    """Stopping needs a valid, existing simulation and only works while one is running."""
    stop = lambda body: session_client.post("/api/simulation/stop", json=body).status_code  # noqa: E731
    assert stop({"simulation_id": "not-a-valid-id"}) == 404
    assert stop({}) == 404
    assert stop({"simulation_id": "sim_000000000000"}) == 404

    sim_id = SimulationManager.create_simulation(project_id="proj_abcdef123456").simulation_id
    assert stop({"simulation_id": sim_id}) == 409
    assert session_client.post(f"/api/simulation/{sim_id}/stop").status_code == 404  # path form removed


def test_run_status_reports_consensus_index(session_client):
    """run-status computes consensus_index from confirmed and requirements."""
    sim_id = SimulationManager.create_simulation(project_id="proj_abcdef123456").simulation_id
    RunStore(SimulationManager.sim_dir(sim_id)).save_state(
        RunState(sim_id, status=RunStatus.RUNNING, total_rounds=5, current_round=2, requirements=4, specified=4, confirmed=3)
    )

    data = session_client.get(f"/api/simulation/{sim_id}/run-status").get_json()["data"]
    assert data["consensus_index"] == 0.75
    assert data["requirements"] == 4
    assert data["specified"] == 4
    assert data["confirmed"] == 3


def test_finish_resets_stale_alive_env_status_to_stopped(prepared_sim):
    """When a meeting process exits while env_status.json still says alive, finish() marks it stopped and logs env_closed."""
    import json

    store = RunStore(SimulationManager.sim_dir(prepared_sim))
    store.save_state(RunState(prepared_sim, status=RunStatus.COMPLETED, end_reason="recommended_rounds"))
    store.set_env_status("alive")

    assert SimulationRunner.finish(prepared_sim, 0) is SimulationStatus.COMPLETED
    assert store.env_status()["status"] == "stopped"
    with open(store.events_path, encoding="utf-8") as f:
        events = [json.loads(line) for line in f if line.strip()]
    assert events[-1]["event"] == "env_closed" and events[-1]["reason"] == "process_exited"


def test_event_config_supports_8_agenda_topics_and_validates_seed_agenda_topic():
    """MAX_HOT_TOPICS is 8; seed agenda_topic is validated against hot_topics or defaulted to 'other'."""
    assert SimulationConfigGenerator.MAX_HOT_TOPICS == 8
    topics = [f"Topic {i}" for i in range(14)]
    fake_llm = _FakeLLMClient([{
        "hot_topics": topics,
        "initial_posts": [
            {"content": "Need A", "poster_type": "Customer", "agenda_topic": "Topic 2"},
            {"content": "Need B", "poster_type": "Customer", "agenda_topic": "Unlisted topic"},
        ],
    }])
    event_cfg = SimulationConfigGenerator(llm_client=fake_llm)._generate_event_config("context")

    assert len(event_cfg["hot_topics"]) == 8
    assert [p["agenda_topic"] for p in event_cfg["initial_posts"]] == ["Topic 2", "other"]
    assigned = SimulationConfigGenerator.assign_initial_post_agents(event_cfg["initial_posts"], [{"agent_id": 0, "role": "Customer"}])
    assert [p["agenda_topic"] for p in assigned] == ["Topic 2", "other"]



def test_stop_flags_a_running_meeting_and_pause_routes_are_gone(session_client):
    """Stop sets the stop flag of a running meeting; the path-form stop, pause and resume routes no longer exist."""
    assert session_client.post("/api/simulation/not-a-valid-id/stop").status_code == 404
    assert session_client.post("/api/simulation/sim_000000000000/stop").status_code == 404

    sim_id = SimulationManager.create_simulation(project_id="proj_abcdef123456").simulation_id
    store = RunStore(SimulationManager.sim_dir(sim_id))
    for path in (f"/api/simulation/{sim_id}/pause", f"/api/simulation/{sim_id}/resume"):
        assert session_client.post(path).status_code == 404
    # "/pause" and "/resume" now only match GET /<sim_id>, so Flask answers 405 rather than 404.
    for path in ("/api/simulation/pause", "/api/simulation/resume"):
        assert session_client.post(path, json={"simulation_id": sim_id}).status_code in (404, 405)

    class DummyProc:
        def poll(self):
            return None
    SimulationRunner._processes[sim_id] = DummyProc()
    try:
        res_stop = session_client.post("/api/simulation/stop", json={"simulation_id": sim_id})
        assert res_stop.status_code == 202
        assert store.stop_requested() is True
    finally:
        SimulationRunner._processes.pop(sim_id, None)


def test_env_endpoints_run_detail_and_db_endpoints(session_client):
    """env-status and close-env take the id in the body, run-status/detail pages utterances, and posts/comments/actions work; events and timeline are gone."""
    sim_id = SimulationManager.create_simulation(project_id="proj_abcdef123456").simulation_id

    env = session_client.post("/api/simulation/env-status", json={"simulation_id": sim_id})
    assert env.status_code == 200 and env.get_json()["data"]["env_alive"] is False
    closed = session_client.post("/api/simulation/close-env", json={"simulation_id": sim_id})
    assert closed.status_code == 200 and closed.get_json()["data"]["closed"] is True
    assert session_client.post("/api/simulation/close-env", json={"simulation_id": sim_id, "timeout": 0}).status_code == 400
    assert session_client.post("/api/simulation/env-status", json={"simulation_id": "sim_000000000000"}).status_code == 404
    assert session_client.post(f"/api/simulation/{sim_id}/close-env").status_code == 404  # path form removed

    # The former transcript endpoint now answers as run-status/detail.
    assert session_client.get(f"/api/simulation/{sim_id}/transcript").status_code == 404
    detail = session_client.get(f"/api/simulation/{sim_id}/run-status/detail?after_rowid=0").get_json()["data"]
    assert detail == {"simulation_id": sim_id, "utterances": [], "next_rowid": 0}

    posts = session_client.get(f"/api/simulation/{sim_id}/posts").get_json()["data"]
    assert posts["posts"] == []

    comments = session_client.get(f"/api/simulation/{sim_id}/comments").get_json()["data"]
    assert comments["comments"] == []

    actions = session_client.get(f"/api/simulation/{sim_id}/actions").get_json()["data"]
    assert actions["actions"] == []

    for path in ("events", "timeline"):
        assert session_client.get(f"/api/simulation/{sim_id}/{path}").status_code == 404

def test_profile_names_follow_the_document_language():
    from app.services.persona_generator import _clean_name, build_profile

    persona = get_base_persona("BA")
    assert build_profile(persona, {}, "fallback", "vi")["name"] == "Trần Thị Lan"
    assert build_profile(persona, {}, "fallback")["name"] == "Emily Turner"
    assert _clean_name("TS. Nguyễn Văn An") == "Nguyễn Văn An"
    assert _clean_name("Bà Trần Thị Lan") == "Trần Thị Lan"
