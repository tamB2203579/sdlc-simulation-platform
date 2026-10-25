"""Unit tests for the requirements-meeting engine: transcript, roles, platform and agents, loop and graph services."""

import asyncio
import json
import os
from types import SimpleNamespace

import pytest

from app.models.simulation_model import SimulationManager
from app.services.meeting.agent import MeetingAgent, Turn, create_meeting_model, verify_evidence
from app.services.meeting.engine import MeetingRun
from app.services.meeting.graph import GraphContextRetriever, GraphMemoryUpdater, MeetingActivity
from app.services.meeting.ipc import CommandClient, CommandStatus, CommandType
from app.services.meeting.platform import MeetingAction, MeetingPlatform
from app.services.meeting.roles import MEETING_SYSTEM_TEMPLATE, complete_profile, system_profile
from app.services.meeting.run_state import RunStatus, RunStore
from app.services.meeting.srs import EVIDENCE_ACTIONS, Phase, SrsAction, allowed_actions
from app.services.meeting.transcript import (
    Utterance,
    build_threads,
    fetch_utterances,
    render_meeting_state,
    spec_coverage,
)
from app.services.persona_generator import get_base_persona


# ---- Transcript, threads and specification coverage ----

def _u(rowid, agent_id, action, post_id, content="text"):
    roles = {0: "Customer", 1: "BA", 2: "Domain Expert"}
    return Utterance(
        rowid=rowid,
        agent_id=agent_id,
        speaker=f"Agent{agent_id}",
        role=roles[agent_id],
        action=action.value,
        content=content,
        post_id=post_id,
    )


def _specified_thread():
    return [
        _u(1, 0, SrsAction.PROPOSE_REQUIREMENT, 1, "Hourly booking"),
        _u(2, 1, SrsAction.CLARIFY_QUESTION, 1, "Max duration?"),
        _u(3, 0, SrsAction.ELABORATE_DETAIL, 1, "One hour at most"),
        _u(4, 1, SrsAction.SYNTHESIZE_SPEC, 1, "One hour slots, AC: no overlap"),
    ]


def test_build_threads_groups_replies_under_their_proposal():
    """Replies attach to the proposal they reference; replies to unknown posts are dropped."""
    threads = build_threads(_specified_thread() + [_u(7, 1, SrsAction.CLARIFY_QUESTION, 9)])

    assert [t.post_id for t in threads] == [1]
    assert [r.rowid for r in threads[0].replies] == [2, 3, 4]


def test_a_thread_is_specified_until_the_discussion_goes_on():
    """A thread ending with a specification is specified; any later statement makes the spec outdated."""
    thread = build_threads(_specified_thread())[0]
    assert thread.is_specified() and not thread.needs_spec()

    reopened = build_threads(_specified_thread() + [_u(5, 2, SrsAction.ASSERT_CONSTRAINT, 1, "Lock on the server")])[0]
    assert reopened.needs_spec()
    assert build_threads([_u(1, 0, SrsAction.PROPOSE_REQUIREMENT, 1)])[0].needs_spec()


def test_spec_coverage_counts_requirements_and_specified_ones():
    """Coverage reports every requirement raised and those whose latest statement is a specification."""
    utterances = _specified_thread() + [
        _u(10, 0, SrsAction.PROPOSE_REQUIREMENT, 2, "Refunds"),
        _u(11, 1, SrsAction.SYNTHESIZE_SPEC, 2, "Refund 24h before"),
        _u(12, 2, SrsAction.CHALLENGE_ASSUMPTION, 2, "What about rain?"),
    ]

    coverage = spec_coverage(utterances)

    assert (coverage.requirements, coverage.specified) == (2, 1)
    assert spec_coverage([]) == type(coverage)(0, 0)


def test_render_meeting_state_lists_threads_and_trims_from_the_start():
    """Rendered state shows each thread with its replies, keeping the newest text when trimmed."""
    text = render_meeting_state(_specified_thread())

    assert "Requirement #1 by Agent0 (Customer): Hourly booking" in text
    assert "Agent1 (BA) synthesize_spec on #1: One hour slots" in text
    trimmed = render_meeting_state(_specified_thread(), max_chars=40)
    assert trimmed.startswith("... [earlier discussion omitted]")
    assert render_meeting_state([]) == "No requirements have been raised yet."


def test_allowed_actions_follow_the_turn_phase():
    """Each phase offers its role's actions; the closing phase lets the BA only write specifications."""
    assert allowed_actions(Phase.CUSTOMER, "customer")[0] is SrsAction.PROPOSE_REQUIREMENT
    assert SrsAction.CLARIFY_QUESTION in allowed_actions(Phase.BA, "ba")
    assert SrsAction.ASSERT_CONSTRAINT in allowed_actions(Phase.DOMAIN_EXPERT, "domainexpert")
    assert allowed_actions(Phase.CLOSING, "ba") == [SrsAction.SYNTHESIZE_SPEC]


def test_statements_without_verified_evidence_are_flagged_unsupported():
    """A statement whose evidence was not found is shown as unsupported to the other participants."""
    supported = Utterance(1, 2, "Agent2", "Domain Expert", SrsAction.ASSERT_CONSTRAINT.value, "Lock on the server",
                          post_id=1, evidence="held for 5 to 10 minutes", evidence_verified=True)
    made_up = Utterance(2, 2, "Agent2", "Domain Expert", SrsAction.ASSERT_CONSTRAINT.value, "Decree 99 limits locks",
                        post_id=1, evidence="", evidence_verified=False)

    assert not supported.unsupported and "[unsupported]" not in supported.to_line()
    assert made_up.unsupported and "assert_constraint on #1 [unsupported]: Decree 99" in made_up.to_line()
    state = render_meeting_state([_u(0, 0, SrsAction.PROPOSE_REQUIREMENT, 1, "Hold a slot"), supported, made_up])
    assert state.count("[unsupported]") == 1


# ---- Participant profiles and system message ----

def test_system_message_carries_persona_and_role_framework():
    """The template is filled with the persona, profession, role stance and thinking rules only."""
    ba = get_base_persona("BA")
    profile = complete_profile({
        "agent_id": 1, "role": "BA", "name": "Minh", "bio": "Analyst at a court chain.",
        "persona": "Minh asks for numbers.", "profession": "Analyst",
        "goals": ["Clear acceptance criteria"],
    })

    values = system_profile(profile, 1)
    message = MEETING_SYSTEM_TEMPLATE.format(**values)

    assert set(values) == set(MEETING_SYSTEM_TEMPLATE.key_words)
    assert "You are Minh, the BA" in message
    assert "Analyst at a court chain. Minh asks for numbers." in message
    assert "Profession: Analyst." in message
    assert "MBTI" not in message and "years old" not in message
    assert ba.system_prompt in message and f"- {ba.thinking_rules[0]}" in message
    assert "Attitude:" not in message and "Tone:" not in message
    assert "Clear acceptance criteria" in message


def test_profile_without_persona_takes_the_base_role_framework():
    """A bare default agent gets the base persona and framework of its role."""
    profile = complete_profile({"agent_id": 0, "role": "Customer"})

    customer = get_base_persona("Customer")
    assert profile["persona"] == customer.system_prompt
    assert profile["thinking_rules"] == customer.thinking_rules
    values = system_profile(profile, 0)
    assert values["profession"] == customer.profession and values["role_stance"] == customer.system_prompt


def test_unknown_role_keeps_its_profile():
    """A role outside the three meeting roles is left as given."""
    assert complete_profile({"agent_id": 3, "role": "Observer", "name": "Kim"}) == {"agent_id": 3, "role": "Observer", "name": "Kim"}


def test_system_message_sets_grounding_rules():
    """The system message closes the world: only the meeting, graph context and own profile may be used."""
    values = system_profile(complete_profile({"agent_id": 2, "role": "Domain Expert"}), 2)
    message = MEETING_SYSTEM_TEMPLATE.format(**values)

    assert "# GROUNDING RULES" in message and "Do not use outside knowledge" in message
    assert "needs legal verification" in message


# ---- Platform, tool-calling agents and the meeting loop ----

# Preferred action when several tools are offered on a turn.
_PREFERENCE = [
    SrsAction.SYNTHESIZE_SPEC,
    SrsAction.ASSERT_CONSTRAINT,
    SrsAction.CLARIFY_QUESTION,
    SrsAction.ELABORATE_DETAIL,
    SrsAction.PROPOSE_REQUIREMENT,
]


def _install_fake_astep(monkeypatch, calls_per_turn=1, seen=None, evidence="Players book courts by the hour"):
    """Replace the CAMEL model step: pick the preferred offered tool, fill its schema and call the real tool."""

    async def fake_astep(self, user_msg):
        if seen is not None:
            seen.append({"role": self.role, "system": self.system_message.content, "prompt": user_msg.content,
                         "schemas": {name: tool.get_openai_tool_schema() for name, tool in self.tool_dict.items()}})
        name = next(action.value for action in _PREFERENCE if action.value in self.tool_dict)
        tool = self.tool_dict[name]
        params = tool.get_openai_tool_schema()["function"]["parameters"]["properties"]
        args = {}
        if "post_id" in params:
            args["post_id"] = params["post_id"]["enum"][0]
        args["content"] = f"{name} statement"
        if "evidence" in params:
            args["evidence"] = evidence
        results =[await tool.async_call(**args) for _ in range(calls_per_turn)]
        return SimpleNamespace(info={"tool_calls": [SimpleNamespace(tool_name=name, args=args, result=r) for r in results]})

    monkeypatch.setattr(MeetingAgent, "astep", fake_astep)


class _RecordingRetriever:
    def __init__(self):
        self.calls = []

    def retrieve(self, utterances):
        self.calls.append([u.action for u in utterances])
        return "Facts:\n- Courts are booked per hour"


class _RecordingMemory:
    def __init__(self):
        self.calls, self.added = [], []

    def start(self):
        self.calls.append("start")

    def add(self, utterance, round_num, timestamp=None):
        self.added.append((round_num, utterance.action))

    def stats(self, **extra):
        return {"items_sent": len(self.added), **extra}

    def stop(self):
        self.calls.append("stop")
        return self.stats(unprocessed_episodes=0)


class _LossyMemory(_RecordingMemory):
    def stop(self):
        self.calls.append("stop")
        return self.stats(unprocessed_episodes=1, failed_batches=2)


@pytest.fixture(scope="module")
def model():
    return create_meeting_model()


def _agent_configs(customer_activity=1.0):
    return [
        {"agent_id": 0, "role": "Customer", "activity_level": customer_activity},
        {"agent_id": 1, "role": "BA", "activity_level": 1.0},
        {"agent_id": 2, "role": "Domain Expert", "activity_level": 1.0},
    ]


@pytest.fixture()
def simulation(tmp_path, monkeypatch):
    """A simulation with one seed post by the Customer, the default three agents and full activity."""
    monkeypatch.setattr(SimulationManager, "SIMULATIONS_DIR", str(tmp_path / "simulations"))
    state = SimulationManager.create_simulation("proj_abcdef123456", None)
    SimulationManager.save_config(state.simulation_id, {
        "round_config": {"max_rounds": 3},
        "event_config": {"initial_posts": [{"post_id": "seed_1", "content": "Players book courts by the hour", "poster_type": "Customer", "poster_agent_id": 0}]},
        "agent_configs": _agent_configs(),
    })
    return state.simulation_id


def _events(sim_id):
    path = os.path.join(SimulationManager.sim_dir(sim_id), "events.jsonl")
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def test_platform_records_srs_actions_and_survives_bad_ones(tmp_path):
    """SRS actions become posts/comments with their own trace action; bad actions return errors."""
    db_path = str(tmp_path / "meeting.db")

    async def scenario():
        platform = MeetingPlatform(db_path)
        task = asyncio.create_task(platform.running())
        customer, ba = MeetingAction(0, platform.channel), MeetingAction(1, platform.channel)
        await customer.sign_up("Customer", "Lan", "customer persona")
        await ba.sign_up("BA", "Minh", "ba persona")
        results = [
            await customer.propose_requirement("Players book courts by the hour"),
            await ba.clarify_question(1, "Can a booking span two courts?"),
            await ba.synthesize_spec(1, "One court per booking", "Can a booking span two courts?", True),
            await ba.clarify_question(42, "Unknown thread"),
            await customer.perform_action("x", "not_an_action"),
        ]
        await platform.channel.write_to_receive_queue((None, None, "exit"))
        await task
        return results

    results = asyncio.run(scenario())

    assert [r["success"] for r in results] == [True, True, True, False, False]
    utterances = fetch_utterances(db_path)
    assert [u.action for u in utterances] == ["propose_requirement", "clarify_question", "synthesize_spec"]
    assert utterances[1].speaker == "Minh" and utterances[1].role == "BA"
    assert utterances[1].post_content == "Players book courts by the hour"
    assert utterances[2].evidence_verified is True


def test_spec_tool_only_targets_requirements_without_an_up_to_date_spec(tmp_path, model):
    """Specifications target threads with no spec or with discussion after it; replies may target any thread."""
    db_path = str(tmp_path / "meeting.db")

    async def prepare():
        platform = MeetingPlatform(db_path)
        task = asyncio.create_task(platform.running())
        customer, ba = MeetingAction(0, platform.channel), MeetingAction(1, platform.channel)
        await customer.sign_up("Customer", "Lan", "customer")
        await ba.sign_up("BA", "Minh", "ba")
        for content in ("Hourly booking", "Refunds", "Reminders"):
            await customer.propose_requirement(content)
        await ba.synthesize_spec(2, "Refund until 24h before the slot")
        await ba.synthesize_spec(3, "Reminder one hour before")
        await customer.elaborate_detail(3, "Also by SMS")
        await platform.channel.write_to_receive_queue((None, None, "exit"))
        await task

    asyncio.run(prepare())
    ba = MeetingAgent(1, {"role": "BA"}, {}, db_path, model)
    threads = build_threads(fetch_utterances(db_path))

    turn = Turn(1, Phase.BA, [SrsAction.CLARIFY_QUESTION, SrsAction.SYNTHESIZE_SPEC])
    # #2 ends with its spec, so only #1 (no spec) and #3 (discussed after its spec) need one.
    assert ba.turn_targets(turn, threads) == {SrsAction.CLARIFY_QUESTION: [1, 2, 3], SrsAction.SYNTHESIZE_SPEC: [1, 3]}


def test_meeting_runs_every_round_then_the_ba_closes(simulation, model, monkeypatch):
    """Turns follow Customer, BA, Domain Expert each round; after the last round the BA writes the missing specs."""
    seen = []
    _install_fake_astep(monkeypatch, seen=seen)
    retriever, memory = _RecordingRetriever(), _RecordingMemory()

    state = asyncio.run(MeetingRun(simulation, 1, retriever=retriever, graph_memory=memory, model=model).run())

    assert state.status is RunStatus.COMPLETED and state.end_reason == "max_rounds"
    assert state.current_round == 1 and (state.requirements, state.specified) == (1, 1)
    utterances = fetch_utterances(os.path.join(SimulationManager.sim_dir(simulation), "meeting.db"))
    assert [(u.role, u.action) for u in utterances] == [
        ("Customer", "propose_requirement"),
        ("Customer", "elaborate_detail"),
        ("BA", "synthesize_spec"),
        ("Domain Expert", "assert_constraint"),
        # Closing: the constraint came after the spec, so the BA writes it again.
        ("BA", "synthesize_spec"),
    ]
    assert len(retriever.calls) == 2  # before the BA and the Domain Expert only
    events = _events(simulation)
    round_end = next(e for e in events if e["event"] == "round_end" and e["round"] == 1)
    assert (round_end["requirements"], round_end["specified"]) == (1, 0)
    closing_end = next(e for e in events if e["event"] == "closing_end")
    assert (closing_end["requirements"], closing_end["specified"]) == (1, 1)
    # Every utterance, the seed included, goes to the graph memory as it happens; stop drains it at the end.
    assert memory.calls == ["start", "stop"]
    assert [round_num for round_num, _ in memory.added] == [0, 1, 1, 1, 1]
    assert next(e for e in events if e["event"] == "graph_memory")["items_sent"] == 5
    assert (state.graph_pending_episodes, state.graph_failed_batches) == (0, 0)
    # The persona and role framework sit in the OASIS system message; the observation lists the options.
    customer_turn = seen[0]
    assert customer_turn["role"] == "Customer"
    assert "# SELF-DESCRIPTION" in customer_turn["system"] and "You are the Customer in a software requirements" in customer_turn["system"]
    assert "Ground every need in a concrete usage scenario" in customer_turn["system"]
    assert "Requirement #1" in customer_turn["prompt"] and "never number requirements yourself" in customer_turn["prompt"]
    assert seen[-1]["role"] == "BA" and list(seen[-1]["schemas"]) == ["synthesize_spec"]
    assert [e["event"] for e in events][0] == "simulation_start" and events[-1]["event"] == "simulation_end"


def test_verify_evidence_needs_a_long_enough_quote_seen_by_the_speaker():
    """Quotes match after normalizing case, spaces and quote marks; short or unseen quotes fail."""
    seen = "Requirement #1 by Lan (Customer): Players book courts by the hour, paying “online” first."

    assert verify_evidence('players  BOOK courts by the hour', seen)
    assert verify_evidence('Players book courts ... paying "online" first', seen)
    assert verify_evidence('Lan said: "Players book courts by the hour" and "paying “online” first"', seen)
    assert verify_evidence("Customer: Players book courts by the hour; paying online first", seen)
    assert not verify_evidence("Players book courts by the hour; paying cash first at the desk", seen)
    assert not verify_evidence("by the hour", seen)  # too short to prove anything
    assert not verify_evidence("Decree 99 caps locks at three minutes", seen)
    assert not verify_evidence("", seen)


def test_statements_record_whether_their_evidence_was_seen(simulation, model, monkeypatch):
    """Quoting the meeting marks a statement verified; a made-up quote marks it unsupported."""
    _install_fake_astep(monkeypatch)
    asyncio.run(MeetingRun(simulation, 1, model=model).run())
    db_path = os.path.join(SimulationManager.sim_dir(simulation), "meeting.db")
    statements = [u for u in fetch_utterances(db_path) if u.action in {a.value for a in EVIDENCE_ACTIONS}]
    assert statements and all(u.evidence_verified is True for u in statements)

    _install_fake_astep(monkeypatch, evidence="Decree 99 caps slot locks at three minutes")
    asyncio.run(MeetingRun(simulation, 1, model=model).run())
    statements = [u for u in fetch_utterances(db_path) if u.action in {a.value for a in EVIDENCE_ACTIONS}]
    assert statements and all(u.unsupported for u in statements)
    assert all(u.evidence_verified is None for u in fetch_utterances(db_path) if u.action == "propose_requirement")


def test_each_turn_performs_a_single_action(simulation, model, monkeypatch):
    """A second tool call in the same turn is refused."""
    _install_fake_astep(monkeypatch, calls_per_turn=2)

    asyncio.run(MeetingRun(simulation, 1, model=model).run())

    utterances = fetch_utterances(os.path.join(SimulationManager.sim_dir(simulation), "meeting.db"))
    # Seed, one action for each of the three turns of round 1, and one closing specification.
    assert len(utterances) == 5


def test_meeting_always_runs_every_round(simulation, model, monkeypatch):
    """Nothing ends the meeting early: it runs to max_rounds and then closes."""
    _install_fake_astep(monkeypatch)

    state = asyncio.run(MeetingRun(simulation, 2, model=model).run())

    assert state.status is RunStatus.COMPLETED and state.end_reason == "max_rounds"
    assert state.current_round == 2
    assert [e["round"] for e in _events(simulation) if e["event"] == "round_end"] == [0, 1, 2]


def test_inactive_participant_speaks_after_two_silent_rounds(simulation, model, monkeypatch):
    """A Customer with no activity skips its phase until it has been silent for two rounds."""
    _install_fake_astep(monkeypatch)
    config = SimulationManager.get_config(simulation)
    SimulationManager.save_config(simulation, {**config, "agent_configs": _agent_configs(customer_activity=0.0)})

    asyncio.run(MeetingRun(simulation, 3, model=model, seed=7).run())

    skipped = [(e["round"], e["reason"]) for e in _events(simulation) if e["event"] == "turn_skipped" and e["agent_id"] == 0]
    assert skipped == [(1, "inactive"), (2, "inactive")]
    customer_phase = [
        e["round"] for e in _events(simulation)
        if e["event"] == "utterance" and e["role"] == "Customer" and e["round"] > 0
    ]
    assert customer_phase == [3]


def test_meeting_stops_when_requested(simulation, model):
    """A stop request ends the meeting as stopped after the seed round."""
    run = MeetingRun(simulation, 3, model=model)
    run.store.request_stop()

    state = asyncio.run(run.run())

    assert state.status is RunStatus.STOPPED and state.end_reason == "stopped"
    assert [u.action for u in fetch_utterances(run.store.db_path)] == ["propose_requirement"]


def test_finished_meeting_keeps_its_environment_open_until_close_env(simulation, model, monkeypatch):
    """With wait_for_commands the completed meeting answers commands, closing its environment on close_env."""
    _install_fake_astep(monkeypatch)
    run = MeetingRun(simulation, 1, model=model, wait_for_commands=True)
    client = CommandClient(run.store)
    answers = []

    async def meet_then_close():
        meeting = asyncio.create_task(run.run())
        while run.store.env_status().get("status") != "alive":
            await asyncio.sleep(0.02)
        assert run.state.status is RunStatus.COMPLETED  # the meeting recorded its end before waiting
        answers.append(await asyncio.to_thread(client.send, CommandType.CLOSE_ENV, timeout=5, poll_interval=0.02))
        return await meeting

    state = asyncio.run(meet_then_close())

    assert state.status is RunStatus.COMPLETED
    assert answers[0].status is CommandStatus.COMPLETED
    assert run.store.env_status()["status"] == "stopped"
    names = [event["event"] for event in _events(simulation)]
    assert names[-3:] == ["simulation_end", "env_waiting", "env_closed"]


def test_stopped_meeting_never_keeps_its_environment_open(simulation, model):
    """A stopped meeting closes its environment at once, whatever wait_for_commands says."""
    run = MeetingRun(simulation, 3, model=model, wait_for_commands=True)
    run.store.request_stop()

    assert asyncio.run(run.run()).status is RunStatus.STOPPED
    assert run.store.env_status() == {}


# ---- Graph context retrieval and live graph memory ----

class _FakeLLM:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result or {}, error, []

    def chat_json_with_retry(self, messages, **kwargs):
        self.calls.append(kwargs.get("schema_name"))
        if self.error:
            raise self.error
        return dict(self.result)


class _FakeEpisodes:
    def __init__(self, polls_until_processed=0):
        self.polls_until_processed, self.polls = polls_until_processed, 0

    def get(self, uuid_):
        self.polls += 1
        return SimpleNamespace(uuid_=uuid_, processed=self.polls > self.polls_until_processed)


class _FakeGraph:
    def __init__(self, fail_add=False, fail_search=False, polls_until_processed=0):
        self.searches, self.added = [], []
        self.fail_add, self.fail_search = fail_add, fail_search
        self.episode = _FakeEpisodes(polls_until_processed)

    def search(self, **kwargs):
        self.searches.append(kwargs)
        if self.fail_search:
            raise ValueError("search down")
        if kwargs["scope"] == "edges":
            return SimpleNamespace(edges=[SimpleNamespace(fact="Bookings last one hour"), SimpleNamespace(fact="Bookings last one hour")])
        return SimpleNamespace(nodes=[SimpleNamespace(name="Court", summary="A bookable tennis court")])

    # Mirrors the required keywords of zep_cloud GraphClient.add.
    def add(self, *, data, type, graph_id=None, created_at=None, metadata=None, source_description=None):
        if self.fail_add:
            raise ValueError("add down")
        self.added.append({"data": data, "type": type, "graph_id": graph_id, "metadata": metadata, "created_at": created_at})
        return SimpleNamespace(uuid_=f"ep{len(self.added)}")


def _zep(**kwargs):
    return SimpleNamespace(graph=_FakeGraph(**kwargs))


def _utterances():
    return [
        Utterance(1, 0, "Lan", "Customer", SrsAction.PROPOSE_REQUIREMENT.value, "Book courts hourly", post_id=1, post_content="Book courts hourly"),
        Utterance(2, 1, "Minh", "BA", SrsAction.CLARIFY_QUESTION.value, "Can a slot be shorter?", post_id=1, post_content="Book courts hourly"),
    ]


def test_retriever_searches_edges_and_nodes_and_dedupes_facts():
    """Each generated query searches edges and nodes; duplicate facts appear once."""
    zep = _zep()
    retriever = GraphContextRetriever("g1", _FakeLLM({"queries": ["court booking duration"]}), zep)

    context = retriever.retrieve(_utterances())

    assert [s["scope"] for s in zep.graph.searches] == ["edges", "nodes"]
    assert all(s["graph_id"] == "g1" and s["reranker"] == "rrf" for s in zep.graph.searches)
    assert context.count("Bookings last one hour") == 1
    assert "Court: A bookable tennis court" in context


def test_retriever_falls_back_and_tolerates_failures():
    """Query generation failure searches the last statement; search failure yields no context."""
    zep = _zep()
    GraphContextRetriever("g1", _FakeLLM(error=RuntimeError("llm down")), zep).retrieve(_utterances())
    assert zep.graph.searches[0]["query"] == "Can a slot be shorter?"

    assert GraphContextRetriever("g1", _FakeLLM({"queries": ["x"]}), _zep(fail_search=True)).retrieve(_utterances()) == ""
    assert GraphContextRetriever(None, _FakeLLM(), _zep()).retrieve(_utterances()) == ""


class _QuickUpdater(GraphMemoryUpdater):
    SEND_INTERVAL = 0
    POLL_INTERVAL = 0


def _statement(rowid, verified=True, action=SrsAction.ASSERT_CONSTRAINT, content="Locks are kept on the server"):
    return Utterance(rowid, 2, "Hoa", "Domain Expert", action.value, content, post_id=1,
                     post_content="Book courts hourly", evidence="Book courts hourly", evidence_verified=verified)


def test_graph_memory_sends_batches_of_three_as_timestamped_episodes():
    """Utterances go to the graph in batches of three plus a tail batch, each line stamped with time and round."""
    zep = _zep()
    updater = _QuickUpdater("g1", "sim_1", zep)
    updater.start()
    for index in range(7):
        updater.add(_statement(index + 1, content=f"Rule {index}"), round_num=2, timestamp=f"2026-10-23T08:00:0{index}+00:00")

    stats = updater.stop(timeout=5)

    assert [len(episode["data"].splitlines()) for episode in zep.graph.added] == [3, 3, 1]
    first = zep.graph.added[0]
    assert first["graph_id"] == "g1" and first["type"] == "text"
    assert first["data"].startswith("[2026-10-23T08:00:00+00:00] [meeting round 2] Hoa (Domain Expert) stated a constraint on requirement #1")
    assert first["created_at"] == "2026-10-23T08:00:02+00:00"
    assert first["metadata"]["source"] == "agora_meeting" and first["metadata"]["simulation_id"] == "sim_1"
    assert first["metadata"]["activity_count"] == 3 and first["metadata"]["first_round"] == 2
    assert (stats["items_sent"], stats["batches_sent"], stats["unprocessed_episodes"]) == (7, 3, 0)


def test_graph_memory_skips_unsupported_statements_and_never_replays_failures():
    """Statements without verified evidence never reach the graph; a failed batch is reported once."""
    zep = _zep(fail_add=True)
    updater = _QuickUpdater("g1", "sim_1", zep)
    updater.start()
    updater.add(_statement(1, verified=False, content="Decree 99 caps locks at 3 minutes"), round_num=1)
    updater.add(_statement(2), round_num=1)

    stats = updater.stop(timeout=5)

    assert stats["skipped_unsupported"] == 1 and stats["activities"] == 1
    assert stats["failed_batches"] == 1 and stats["errors"] == ["add down"] and zep.graph.added == []


def test_graph_memory_waits_for_zep_to_process_episodes():
    """Stopping polls each sent episode until Zep reports it processed."""
    zep = _zep(polls_until_processed=2)
    updater = _QuickUpdater("g1", "sim_1", zep)
    updater.start()
    updater.add(_statement(1), round_num=1)

    stats = updater.stop(timeout=5)

    assert zep.graph.episode.polls == 3 and stats["unprocessed_episodes"] == 0


def test_episode_text_describes_proposals_and_statements():
    """Proposals and replies read as plain statements with their requirement."""
    proposal = MeetingActivity(0, "t0", _utterances()[0]).to_episode_text()
    question = MeetingActivity(3, "t3", _utterances()[1]).to_episode_text()

    assert proposal == "[t0] [meeting round 0] Lan (Customer) proposed requirement #1: Book courts hourly"
    assert question == "[t3] [meeting round 3] Minh (BA) asked about requirement #1 (Book courts hourly): Can a slot be shorter?"


def test_meeting_run_records_what_the_graph_memory_could_not_ingest(simulation, model, monkeypatch):
    """Episodes Zep had not processed and batches it refused are kept on the run state for the UI."""
    _install_fake_astep(monkeypatch)

    state = asyncio.run(MeetingRun(simulation, 1, retriever=_RecordingRetriever(), graph_memory=_LossyMemory(), model=model).run())

    assert state.status is RunStatus.COMPLETED
    assert (state.graph_pending_episodes, state.graph_failed_batches) == (1, 2)
    saved = RunStore(SimulationManager.sim_dir(simulation)).load_state()
    assert (saved.graph_pending_episodes, saved.graph_failed_batches) == (1, 2)


def test_utterance_details_map_each_rowid_to_its_round_time_and_closing(tmp_path):
    """The transcript can place every utterance in its round and at its logged time, closing turns included."""
    store = RunStore(str(tmp_path))
    store.append_event("round_start", round=0)
    store.append_event("utterance", round=0, rowid=4)
    store.append_event("round_start", round=1)
    store.append_event("utterance", round=1, rowid=7)
    store.append_event("closing_start")
    store.append_event("utterance", round=1, rowid=9)

    details = store.utterance_details()

    assert {rowid: (d["round"], d["closing"]) for rowid, d in details.items()} == {
        4: (0, False),
        7: (1, False),
        9: (1, True),
    }
    assert all(d["timestamp"] for d in details.values())  # stamped when the event was logged
    assert RunStore(str(tmp_path / "empty")).utterance_details() == {}
