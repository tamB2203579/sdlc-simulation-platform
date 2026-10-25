"""Turn-based requirements-analysis meeting loop on the OASIS environment: fixed rounds, then the BA closes."""

from __future__ import annotations

import asyncio
from dataclasses import asdict
import logging
import os
import random
from typing import Any, Dict, List, Optional, Tuple

from app.services.meeting.oasis_logs import use_simulation_log_dir
import oasis
from oasis import AgentGraph, LLMAction, ManualAction

from app.config import Config
from app.models.simulation_model import SimulationManager
from app.services.meeting.agent import MeetingAgent, Turn, create_meeting_model
from app.services.meeting.graph import GraphContextRetriever, GraphMemoryUpdater
from app.services.meeting.ipc import CommandServer, CommandStatus, CommandType
from app.services.meeting.platform import MeetingPlatform
from app.services.meeting.roles import complete_profile
from app.services.meeting.run_state import RunState, RunStatus, RunStore
from app.services.meeting.srs import PHASE_ROLE_GROUP, ROUND_PHASES, Phase, SrsAction, allowed_actions
from app.services.meeting.transcript import SpecCoverage, Utterance, build_threads, fetch_utterances, spec_coverage
from app.services.simulation_config_generator import agent_config_by_rule, agent_role
from app.utils.llm_client import LLMClient
from app.utils.timestamps import utc_now_iso

logger = logging.getLogger(__name__)

# Phases whose speaker gets knowledge-graph context retrieved from the previous turn.
CONTEXT_PHASES = frozenset({Phase.BA, Phase.DOMAIN_EXPERT})

# A participant left silent by its activity level for this many rounds speaks in the next one.
MAX_SILENT_ROUNDS = 2

# How often the environment kept open after the meeting checks for commands.
COMMAND_POLL_SECONDS = 0.5


def build_agent_graph(
    profiles: List[Dict[str, Any]],
    agent_configs: List[Dict[str, Any]],
    db_path: str,
    model: Any,
) -> Tuple[AgentGraph, List[MeetingAgent]]:
    """Agent graph built from the profile list, as OASIS generate_reddit_agent_graph does from its profile file."""
    configs = {item.get("agent_id"): item for item in agent_configs if isinstance(item, dict)}
    graph = AgentGraph()
    agents: List[MeetingAgent] = []
    # OASIS addresses agents by graph index, so agent ids run 0..N-1 in profile order.
    for index, raw in enumerate(profiles):
        profile = complete_profile(raw)
        config = configs.get(raw.get("agent_id")) or asdict(agent_config_by_rule(index, agent_role(profile)))
        agent = MeetingAgent(index, profile, config, db_path, model)
        graph.add_agent(agent)
        agents.append(agent)
    return graph, agents


class MeetingRun:
    """One meeting run; external services are injectable for tests."""

    def __init__(
        self,
        simulation_id: str,
        max_rounds: int,
        *,
        store: Optional[RunStore] = None,
        retriever: Optional[GraphContextRetriever] = None,
        graph_memory: Optional[GraphMemoryUpdater] = None,
        model: Any = None,
        seed: Optional[Any] = None,
        wait_for_commands: bool = False,
    ) -> None:
        self.simulation_id = simulation_id
        self.wait_for_commands = wait_for_commands
        self.max_rounds = max_rounds
        self.store = store or RunStore(SimulationManager.sim_dir(simulation_id))
        self.retriever = retriever
        self.graph_memory = graph_memory
        self.model = model
        self.state = RunState(simulation_id=simulation_id, total_rounds=max_rounds)
        self.cursor = 0
        # Seeded per simulation so a rerun draws the same speakers.
        self.rng = random.Random(simulation_id if seed is None else seed)
        self.silent_rounds: Dict[int, int] = {}

    def _save(self, **fields: Any) -> None:
        for key, value in fields.items():
            setattr(self.state, key, value)
        self.store.save_state(self.state)

    def _collect(self, round_num: int) -> List[Utterance]:
        """Utterances written since the last turn; logs each one and feeds it to the graph memory."""
        new = fetch_utterances(self.store.db_path, self.cursor)
        for utterance in new:
            self.store.append_event("utterance", round=round_num, **utterance.to_dict())
            if self.graph_memory is not None:
                self.graph_memory.add(utterance, round_num)
        if new:
            self.cursor = new[-1].rowid
            self._save(utterance_count=self.state.utterance_count + len(new))
        return new

    def _speakers(self, phase: Phase, agents: List[MeetingAgent]) -> List[Tuple[MeetingAgent, bool]]:
        """Agents of a phase and whether each takes its turn, drawn from its activity level."""
        group = PHASE_ROLE_GROUP[phase]
        speakers: List[Tuple[MeetingAgent, bool]] = []
        for agent in agents:
            if agent.role_group != group:
                continue
            silent = self.silent_rounds.get(agent.social_agent_id, 0)
            activity = agent.agent_config.get("activity_level")
            activity = 1.0 if activity is None else float(activity)
            speakers.append((agent, silent >= MAX_SILENT_ROUNDS or self.rng.random() < activity))
        return speakers

    async def _seed(self, env: Any, agents: List[MeetingAgent], config: Dict[str, Any], profiles: List[Dict[str, Any]]) -> None:
        """Round 0: each seed post opens a requirement thread for its poster."""
        index_by_profile_id = {profile.get("agent_id"): index for index, profile in enumerate(profiles)}
        self.store.append_event("round_start", round=0)
        for seed in (config.get("event_config") or {}).get("initial_posts") or []:
            content = str(seed.get("content") or "").strip()
            if not content:
                continue
            agent = agents[index_by_profile_id.get(seed.get("poster_agent_id"), 0)]
            await env.step({agent: ManualAction(SrsAction.PROPOSE_REQUIREMENT.value, {"content": content})})
        self._collect(0)
        self.store.append_event("round_end", round=0)

    async def _run_round(self, env: Any, agents: List[MeetingAgent], round_num: int) -> bool:
        """Run one round; returns False when a stop was requested mid-round."""
        previous: List[Utterance] = fetch_utterances(self.store.db_path, max(0, self.cursor - 3), self.cursor)
        for phase in ROUND_PHASES:
            for agent, active in self._speakers(phase, agents):
                if self.store.stop_requested():
                    return False
                agent_id = agent.social_agent_id
                if not active:
                    self.silent_rounds[agent_id] = self.silent_rounds.get(agent_id, 0) + 1
                    self.store.append_event("turn_skipped", round=round_num, agent_id=agent_id, phase=phase.value, reason="inactive")
                    continue
                context = ""
                if phase in CONTEXT_PHASES and self.retriever is not None and previous:
                    context = await asyncio.to_thread(self.retriever.retrieve, previous)
                    self.store.append_event("graph_context", round=round_num, agent_id=agent_id, chars=len(context))
                agent.turn = Turn(round_num, phase, allowed_actions(phase, agent.role_group), context)
                self._save(phase=phase.value, speaker=agent.display_name)
                await env.step({agent: LLMAction()})
                agent.turn = None
                new = self._collect(round_num)
                if new:
                    previous = new
                    self.silent_rounds[agent_id] = 0
                else:
                    reason = agent.skip_reason or "no_action"
                    self.store.append_event("turn_skipped", round=round_num, agent_id=agent_id, phase=phase.value, reason=reason)
        return True

    def _coverage(self) -> SpecCoverage:
        """Requirements raised so far and how many end with a specification, saved as run progress."""
        coverage = spec_coverage(fetch_utterances(self.store.db_path))
        self._save(requirements=coverage.requirements, specified=coverage.specified)
        return coverage

    async def _close(self, env: Any, agents: List[MeetingAgent]) -> bool:
        """After the last round the BA writes every missing or outdated specification; False when stopped."""
        ba = next((agent for agent in agents if agent.role_group == PHASE_ROLE_GROUP[Phase.CLOSING]), None)
        if ba is None:
            return True
        pending = sum(1 for thread in build_threads(fetch_utterances(self.store.db_path)) if thread.needs_spec())
        self.store.append_event("closing_start", requirements_without_spec=pending)
        # One specification per turn; the bound keeps a BA that never writes one from looping.
        for _ in range(pending):
            if self.store.stop_requested():
                return False
            ba.turn = Turn(self.max_rounds, Phase.CLOSING, allowed_actions(Phase.CLOSING, ba.role_group))
            self._save(phase=Phase.CLOSING.value, speaker=ba.display_name)
            await env.step({ba: LLMAction()})
            ba.turn = None
            if not self._collect(self.max_rounds):
                self.store.append_event("turn_skipped", round=self.max_rounds, agent_id=ba.social_agent_id,
                                        phase=Phase.CLOSING.value, reason=ba.skip_reason or "no_action")
                if ba.skip_reason == "no_valid_action":
                    break
        coverage = self._coverage()
        self.store.append_event("closing_end", requirements=coverage.requirements, specified=coverage.specified)
        return True

    async def _serve_commands(self) -> None:
        """Keep the environment open after the meeting until a close_env command or a stop request arrives."""
        server = CommandServer(self.store)
        self.store.set_env_status("alive")
        self.store.append_event("env_waiting")
        try:
            while not self.store.stop_requested():
                command = server.poll()
                if command is None:
                    await asyncio.sleep(COMMAND_POLL_SECONDS)
                elif command.command_type == CommandType.CLOSE_ENV.value:
                    server.respond(command, CommandStatus.COMPLETED, {"message": "Environment is closing"})
                    break
                else:
                    server.respond(command, CommandStatus.FAILED, error=f"Unknown command: {command.command_type}")
        finally:
            self.store.set_env_status("stopped")
            self.store.append_event("env_closed")

    async def run(self) -> RunState:
        """Seed, run every round unless stopped, let the BA close, keep the environment open if asked, then close it."""
        config = SimulationManager.get_config(self.simulation_id)
        if config is None:
            raise ValueError(f"Simulation config not found: {self.simulation_id}")
        profiles = SimulationManager.get_agents(self.simulation_id)
        use_simulation_log_dir(self.store.oasis_log_dir)

        if os.path.exists(self.store.db_path):
            os.remove(self.store.db_path)
        self._save(status=RunStatus.RUNNING, pid=os.getpid(), started_at=utc_now_iso(), error=None, end_reason=None)
        self.store.append_event(
            "simulation_start", total_rounds=self.max_rounds, agents=len(profiles), graph_memory=self.graph_memory is not None
        )
        if self.graph_memory is not None:
            self.graph_memory.start()

        graph, agents = build_agent_graph(
            profiles, config.get("agent_configs") or [], self.store.db_path, self.model or create_meeting_model()
        )
        env = oasis.make(agent_graph=graph, platform=MeetingPlatform(self.store.db_path))
        await env.reset()
        try:
            await self._meet(env, agents, config, profiles)
            # A finished meeting keeps its environment open for later commands
            if self.wait_for_commands and self.state.status is RunStatus.COMPLETED:
                await self._serve_commands()
        finally:
            # Closing the environment stops the platform loop and closes the SQLite connection.
            await env.close()
        return self.state

    async def _meet(self, env: Any, agents: List[MeetingAgent], config: Dict[str, Any], profiles: List[Dict[str, Any]]) -> None:
        """The meeting itself; records its end, whether it completed, stopped or failed."""
        end_reason = "max_rounds"
        try:
            await self._seed(env, agents, config, profiles)
            for round_num in range(1, self.max_rounds + 1):
                if self.store.stop_requested():
                    end_reason = "stopped"
                    break
                self._save(current_round=round_num)
                self.store.append_event("round_start", round=round_num)
                if not await self._run_round(env, agents, round_num):
                    end_reason = "stopped"
                    break
                coverage = self._coverage()
                memory = self.graph_memory.stats() if self.graph_memory is not None else {}
                self.store.append_event(
                    "round_end", round=round_num, requirements=coverage.requirements, specified=coverage.specified,
                    graph_items_sent=memory.get("items_sent"),
                )
                if self.store.pause_requested() and not self.store.stop_requested():
                    self._save(status=RunStatus.PAUSED)
                    self.store.append_event("round_paused", round=round_num)
                    while self.store.pause_requested() and not self.store.stop_requested():
                        await asyncio.sleep(0.5)
                    if not self.store.stop_requested():
                        self._save(status=RunStatus.RUNNING)
                        self.store.append_event("round_resumed", round=round_num)
            else:
                if not await self._close(env, agents):
                    end_reason = "stopped"
        except Exception as error:
            logger.exception("Meeting %s failed", self.simulation_id)
            self._save(status=RunStatus.FAILED, error=str(error))
            raise
        finally:
            if self.graph_memory is not None:
                # Send the tail batch and wait until Zep has folded the meeting into the graph.
                self._save(phase="graph_ingestion", speaker=None)
                ingestion = await asyncio.to_thread(self.graph_memory.stop)
                self.store.append_event("graph_memory", **ingestion)
                self._save(
                    graph_pending_episodes=ingestion.get("unprocessed_episodes", 0),
                    graph_failed_batches=ingestion.get("failed_batches", 0),
                )
            if self.state.status is not RunStatus.FAILED:
                final = RunStatus.STOPPED if end_reason == "stopped" else RunStatus.COMPLETED
                self._save(status=final, end_reason=end_reason, phase=None, speaker=None, completed_at=utc_now_iso())
            else:
                self._save(phase=None, speaker=None, completed_at=utc_now_iso())
            self.store.append_event("simulation_end", status=self.state.status.value, end_reason=self.state.end_reason)


def build_graph_services(simulation_id: str, llm_client: LLMClient, graph_memory: bool) -> Dict[str, Any]:
    """Zep retriever, plus the live graph memory when enabled, for the simulation's graph; nothing without Zep."""
    state = SimulationManager.get_simulation(simulation_id)
    config = SimulationManager.get_config(simulation_id) or {}
    graph_id = config.get("graph_id") or (state.graph_id if state else None)
    if not graph_id or not Config.ZEP_API_KEY:
        return {}
    from app.utils.zep_client import get_zep_client

    zep_client = get_zep_client()
    services: Dict[str, Any] = {"retriever": GraphContextRetriever(graph_id, llm_client, zep_client)}
    if graph_memory:
        services["graph_memory"] = GraphMemoryUpdater(graph_id, simulation_id, zep_client)
    return services


async def run_meeting(
    simulation_id: str,
    max_rounds: int,
    store: Optional[RunStore] = None,
    graph_memory: bool = True,
    wait_for_commands: bool = True,
) -> RunState:
    """Run a meeting with the configured LLM gateway and Zep graph; graph_memory feeds utterances into the graph, wait_for_commands keeps the environment open afterwards."""
    services = build_graph_services(simulation_id, LLMClient(), graph_memory)
    return await MeetingRun(simulation_id, max_rounds, store=store, wait_for_commands=wait_for_commands, **services).run()
