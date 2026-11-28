"""Turn-based requirements meeting on OASIS, with round budgets and explicit finalization."""

from __future__ import annotations

import asyncio
from collections import Counter
import logging
import os
import time
from typing import Any, Dict, List, Optional, Tuple

from app.services.meeting.oasis_logs import use_simulation_log_dir
import oasis
from oasis import AgentGraph, LLMAction, ManualAction

from app.config import Config
from app.models.project_model import ProjectManager
from app.models.simulation_model import SimulationManager
from app.services.meeting.agent import DuplicateChecker, MeetingAgent, Turn, create_meeting_model
from app.services.meeting.graph import GraphContextRetriever, GraphMemoryUpdater
from app.services.meeting.ipc import CommandServer, CommandStatus, CommandType
from app.services.meeting.platform import MeetingPlatform
from app.services.meeting.roles import complete_profile
from app.services.meeting.run_state import RunState, RunStatus, RunStore, meeting_round_limit
from app.services.meeting.schedule import (
    MAX_ASSIGNMENT_ATTEMPTS,
    MeetingWork,
    open_meeting_work,
    turn_candidates,
)
from app.services.meeting.srs import SRS_PROTOCOL, TURNS_PER_ROUND, Phase, SrsAction, allowed_actions
from app.services.requirements import RequirementNormalizer
from app.services.simulation_continuation import simulation_brief, simulation_graph_id
from app.services.meeting.transcript import (
    SpecCoverage,
    Utterance,
    build_threads,
    fetch_utterances,
    spec_coverage,
    uncovered_agenda,
)
from app.utils.language import project_language
from app.utils.llm_client import LLMClient
from app.utils.timestamps import utc_now_iso

logger = logging.getLogger(__name__)

# Phases whose speaker gets knowledge-graph context retrieved from the previous turn and uncovered agenda.
CONTEXT_PHASES = frozenset(SRS_PROTOCOL.round_phases)

# Closing reviews; a review that outdates a specification gets the rewrite reviewed once more.
CLOSING_REVIEW_PASSES = 2

def round_metrics(
    coverage: SpecCoverage, agenda_total: int, agenda_covered: int, previous: Optional[Dict[str, Any]]
) -> Dict[str, Any]:
    """Convergence snapshot of one round: counts, rates (0..1) and their gain over the previous round."""
    total = coverage.requirements
    snapshot: Dict[str, Any] = {
        "requirements": total,
        "new_requirements": total - (previous["requirements"] if previous else 0),
        "spec_rate": round(coverage.specified / total, 4) if total else 0.0,
        "confirm_rate": round(coverage.confirmed / total, 4) if total else 0.0,
        "agenda_rate": round(agenda_covered / agenda_total, 4) if agenda_total else 1.0,
        "agenda_total": agenda_total,
        "agenda_covered": agenda_covered,
    }
    for rate, gain in (("spec_rate", "d_spec"), ("confirm_rate", "d_confirm"), ("agenda_rate", "d_agenda")):
        snapshot[gain] = round(snapshot[rate] - (previous[rate] if previous else 0.0), 4)
    return snapshot


def _max_gain(snapshot: Dict[str, Any]) -> float:
    # A falling rate (a specification outdated by new discussion) is not progress.
    return max(snapshot["d_spec"], snapshot["d_confirm"], snapshot["d_agenda"], 0.0)


def still_improving(snapshot: Dict[str, Any], epsilon: float) -> bool:
    """True when the round raised a requirement or moved a rate by at least epsilon."""
    gain = _max_gain(snapshot)
    return (
        any(snapshot.get("work", {}).values()) or snapshot["new_requirements"] > 0
        or (gain > 0 and gain >= epsilon)
    )


def converged(history: List[Dict[str, Any]], rounds: int, epsilon: float) -> bool:
    """The scheduled work is complete, or a historical rate snapshot meets the legacy rule."""
    if history and "open_work_count" in history[-1]:
        return history[-1]["open_work_count"] == 0
    recent = history[-rounds:]
    if rounds < 1 or len(recent) < rounds:
        return False
    agenda_done = recent[-1]["agenda_total"] == 0 or recent[-1]["agenda_covered"] >= recent[-1]["agenda_total"]
    return agenda_done and not any(still_improving(snapshot, epsilon) for snapshot in recent)


# Safety valve: rounds without a new proposal after which the Customer must open an uncovered agenda topic.
AGENDA_STALL_ROUNDS = 3

# How often the environment kept open after the meeting checks for commands.
COMMAND_POLL_SECONDS = 0.5

# A finished meeting exits after this long without a command, so a closed tab cannot leave it running forever.
ENV_IDLE_TIMEOUT_SECONDS = 900.0


def build_agent_graph(
    profiles: List[Dict[str, Any]],
    db_path: str,
    model: Any,
    duplicate_checker: Optional[Any] = None,
) -> Tuple[AgentGraph, List[MeetingAgent]]:
    """Agent graph built from the profile list, as OASIS generate_reddit_agent_graph does from its profile file."""
    graph = AgentGraph()
    agents: List[MeetingAgent] = []
    # OASIS addresses agents by graph index, so agent ids run 0..N-1 in profile order.
    for index, raw in enumerate(profiles):
        profile = complete_profile(raw)
        agent = MeetingAgent(index, profile, db_path, model, duplicate_checker=duplicate_checker)
        graph.add_agent(agent)
        agents.append(agent)
    return graph, agents


class MeetingRun:
    """One meeting run; external services are injectable for tests."""

    def __init__(
        self,
        simulation_id: str,
        recommended_rounds: int,
        *,
        store: Optional[RunStore] = None,
        retriever: Optional[GraphContextRetriever] = None,
        graph_memory: Optional[GraphMemoryUpdater] = None,
        duplicate_checker: Optional[Any] = None,
        normalizer: Optional[RequirementNormalizer] = None,
        model: Any = None,
        wait_for_commands: bool = False,
    ) -> None:
        self.simulation_id = simulation_id
        self.wait_for_commands = wait_for_commands
        self.recommended_rounds = recommended_rounds
        # The round the meeting actually ended on; closing turns carry it.
        self.last_round = recommended_rounds
        # Adaptive stop, read from round_config; a config without these settings runs exactly recommended_rounds.
        self.convergence_rounds: Optional[int] = None
        self.convergence_epsilon = 0.05
        self.extra_rounds = 0
        self.store = store or RunStore(SimulationManager.sim_dir(simulation_id))
        self.retriever = retriever
        self.graph_memory = graph_memory
        self.duplicate_checker = duplicate_checker
        self.normalizer = normalizer
        self.model = model
        self.state = RunState(
            simulation_id=simulation_id, total_rounds=recommended_rounds, recommended_rounds=recommended_rounds,
        )
        self._assignment_attempts: Counter = Counter()
        self._consulted: set = set()
        self._agent_turns: Counter = Counter()
        self._round_work: Counter = Counter()
        self._round_performance: Counter = Counter()
        self.cursor = 0
        self.agenda: List[str] = []
        self._last_proposal_round = 0
        # A requirement that was ready to specify last round; still ready now means the BA let it pass once.
        self._ready_focus: Optional[int] = None
        # The configured narrative direction: what the workshop should settle.
        self.goal: str = ""

    def _save(self, **fields: Any) -> None:
        for key, value in fields.items():
            setattr(self.state, key, value)
        self.store.save_state(self.state)

    def _log_rejections(self, agent: MeetingAgent, round_num: int, phase: Phase) -> None:
        for rejection in agent.rejections:
            self.store.append_event(
                "statement_rejected",
                round=round_num,
                agent_id=agent.social_agent_id,
                role=agent.role,
                phase=phase.value,
                **rejection,
            )

    def _collect(
        self, round_num: int, phase: str = "seed", turn_id: Optional[str] = None,
    ) -> List[Utterance]:
        """Utterances written since the last turn; logs each one and feeds it to the graph memory."""
        new = fetch_utterances(self.store.db_path, self.cursor)
        for utterance in new:
            self.store.append_event("utterance", round=round_num, phase=phase, turn_id=turn_id, **utterance.to_dict())
            if self.graph_memory is not None:
                self.graph_memory.add(utterance, round_num)
        if new:
            self.cursor = new[-1].rowid
            self._save(utterance_count=self.state.utterance_count + len(new))
        return new

    def _speakers(self, phase: Phase, agents: List[MeetingAgent]) -> List[MeetingAgent]:
        """Agents belonging to the role group that speaks in this phase."""
        group = SRS_PROTOCOL.rule(phase).role_group
        return [agent for agent in agents if agent.role_group == group]

    async def _seed(self, env: Any, agents: List[MeetingAgent], config: Dict[str, Any], profiles: List[Dict[str, Any]]) -> None:
        """Round 0: each seed post opens a requirement thread for its poster."""
        index_by_profile_id = {profile.get("agent_id"): index for index, profile in enumerate(profiles)}
        self.store.append_event("round_start", round=0)
        for seed in (config.get("event_config") or {}).get("initial_posts") or []:
            if self.convergence_rounds and self.store.stop_requested():
                break
            content = str(seed.get("content") or "").strip()
            if not content:
                continue
            topic = str(seed.get("agenda_topic") or "").strip()
            priority = str(seed.get("priority") or "should").strip()
            agent = agents[index_by_profile_id.get(seed.get("poster_agent_id"), 0)]
            await env.step({
                agent: ManualAction(
                    SrsAction.PROPOSE_REQUIREMENT.value,
                    {"content": content, "agenda_topic": topic, "priority": priority},
                )
            })
        self._collect(0)
        coverage = self._coverage()
        self.store.append_event(
            "round_end",
            round=0,
            requirements=coverage.requirements,
            specified=coverage.specified,
            confirmed=coverage.confirmed,
            agenda_total=self.state.agenda_total,
            agenda_covered=self.state.agenda_covered,
        )

    async def _run_round(self, env: Any, agents: List[MeetingAgent], round_num: int) -> bool:
        """Run a round using the configured schedule; False means a stop was requested."""
        if self.convergence_rounds:
            return await self._run_scheduled_round(env, agents, round_num)
        previous: List[Utterance] = fetch_utterances(self.store.db_path, max(0, self.cursor - 3), self.cursor)
        focus: Optional[Tuple[Optional[int], bool]] = None
        turns = errors = spoken = 0
        for phase in SRS_PROTOCOL.round_phases:
            rule = SRS_PROTOCOL.rule(phase)
            if rule.works_focus and focus is None:
                # Picked after the Customer spoke, so an answer or a proposal of this round counts.
                focus = self._round_focus()
            focus_post_id, focus_ready = focus or (None, False)
            for agent in self._speakers(phase, agents):
                if self.store.stop_requested():
                    return False
                agent_id = agent.social_agent_id
                uncovered = uncovered_agenda(fetch_utterances(self.store.db_path), self.agenda)
                topics = tuple(uncovered[:2]) if rule.holds_need else ()
                context = ""
                if phase in CONTEXT_PHASES and self.retriever is not None and (previous or topics):
                    if topics:
                        context = await asyncio.to_thread(self.retriever.retrieve, previous, topics)
                    else:
                        context = await asyncio.to_thread(self.retriever.retrieve, previous)
                    self.store.append_event("graph_context", round=round_num, agent_id=agent_id, chars=len(context))
                actions = allowed_actions(phase)
                quiet_rounds = round_num - self._last_proposal_round
                # Safety valves only: the board shows both situations first and the agents choose freely.
                pin_spec = rule.facilitates and focus_ready and focus_post_id == self._ready_focus
                force_topic = rule.holds_need and bool(uncovered) and quiet_rounds > AGENDA_STALL_ROUNDS
                if pin_spec:
                    actions = [SrsAction.SYNTHESIZE_SPEC]
                elif force_topic:
                    actions = [SrsAction.PROPOSE_REQUIREMENT, SrsAction.CONFIRM_SPEC]
                if pin_spec or force_topic:
                    self.store.append_event(
                        "valve_forced",
                        round=round_num,
                        agent_id=agent_id,
                        phase=phase.value,
                        valve="pin_spec" if pin_spec else "force_topic",
                        post_id=focus_post_id if pin_spec else None,
                        quiet_rounds=quiet_rounds,
                    )
                agent.turn = Turn(
                    round_num,
                    phase,
                    actions,
                    context,
                    agenda=tuple(uncovered),
                    full_agenda=tuple(self.agenda),
                    goal=self.goal,
                    focus_post_id=focus_post_id if rule.works_focus else None,
                    pin_focus=pin_spec,
                    focus_topic=uncovered[0] if rule.holds_need and uncovered else "",
                    quiet_rounds=quiet_rounds,
                    may_pass=not (pin_spec or force_topic),
                )
                self._save(phase=phase.value, speaker=agent.display_name)
                await env.step({agent: LLMAction()})
                self._log_rejections(agent, round_num, phase)
                agent.turn = None
                new = self._collect(round_num, phase.value)
                turns += 1
                spoken += len(new)
                if not new and agent.skip_reason in ("error", "transient_error"):
                    errors += 1
                if any(u.action == SrsAction.PROPOSE_REQUIREMENT.value for u in new):
                    self._last_proposal_round = round_num
                if new:
                    previous = new
                else:
                    reason = agent.skip_reason or "no_action"
                    self.store.append_event("turn_skipped", round=round_num, agent_id=agent_id, phase=phase.value, reason=reason)
        if turns and errors == turns and not spoken:
            self._save(end_reason="llm_unavailable")
            raise RuntimeError("Cannot call LLM: every turn in the round failed.")
        self._ready_focus = focus[0] if focus and focus[1] else None
        return True

    async def _scheduled_turn(
        self, env: Any, agent: MeetingAgent, work: MeetingWork, round_num: int, turn_num: int,
        utterances: List[Utterance], uncovered: List[str],
    ) -> tuple[List[Utterance], str]:
        turn_id = f"{round_num}:{turn_num}"
        assignment = {
            "round": round_num, "turn_id": turn_id, "agent_id": agent.social_agent_id,
            "phase": work.phase.value, "post_id": work.post_id, "topic": work.topic or None,
            "reason": work.reason,
        }
        self._save(phase=work.phase.value, speaker=agent.display_name)
        self.store.append_event("turn_selected", **assignment)
        started = time.monotonic()
        context = ""
        if self.retriever is not None:
            relevant = (
                [entry for entry in utterances if entry.post_id == work.post_id] if work.post_id is not None else []
            )
            topic = self.goal if work.topic == "other" else work.topic
            topics = (topic,) if topic else ()
            query_context = [relevant[0], *relevant[1:][-2:]] if relevant else (utterances[-1:] if not topics else [])
            if query_context or topics:
                context = await asyncio.to_thread(self.retriever.retrieve, query_context, topics)
        graph_ms = round((time.monotonic() - started) * 1000)
        if self.retriever is not None:
            self.store.append_event(
                "graph_context", round=round_num, agent_id=agent.social_agent_id,
                turn_id=turn_id, chars=len(context), duration_ms=graph_ms,
            )
        turn = Turn(
            round_num, work.phase, list(work.actions), context,
            agenda=tuple(uncovered), full_agenda=tuple(self.agenda), goal=self.goal,
            focus_post_id=work.post_id, focus_topic=work.topic, may_pass=work.optional, scheduled=True,
        )
        new: List[Utterance] = []
        outcome = "stopped"
        calls = 0
        model_seconds = 0.0
        for attempt in (1, 2):
            if self.store.stop_requested():
                break
            agent.turn = turn
            try:
                await env.step({agent: LLMAction()})
            finally:
                agent.turn = None
            calls += agent.model_calls
            model_seconds += agent.model_seconds
            self._log_rejections(agent, round_num, work.phase)
            new = self._collect(round_num, work.phase.value, turn_id)
            outcome = "recorded" if new else agent.skip_reason or "no_action"
            # A provider error after a tool commit must never repeat the committed turn.
            if outcome != "transient_error" or attempt == 2 or self.store.stop_requested():
                break
            self.store.append_event("turn_retry", **assignment, attempt=attempt + 1, cause=outcome)
            await asyncio.sleep(0.25)
        performance = {"model_calls": calls, "model_ms": round(model_seconds * 1000), "graph_ms": graph_ms}
        self._round_performance.update(performance)
        self.store.append_event(
            "turn_end", **assignment, **performance, outcome=outcome,
            duration_ms=round((time.monotonic() - started) * 1000),
        )
        if not new:
            self.store.append_event("turn_skipped", **{**assignment, "reason": outcome})
        return new, outcome

    async def _run_scheduled_round(self, env: Any, agents: List[MeetingAgent], round_num: int) -> bool:
        utterances = fetch_utterances(self.store.db_path)
        roster = {phase: self._speakers(phase, agents) for phase in SRS_PROTOCOL.round_phases}
        available_phases = {phase for phase, speakers in roster.items() if speakers}
        attempted = set()
        outcomes = []
        agenda_turn_taken = False
        for turn_num in range(1, TURNS_PER_ROUND + 1):
            if self.store.stop_requested():
                return False
            threads = build_threads(utterances)
            uncovered = uncovered_agenda(utterances, self.agenda)
            candidates = turn_candidates(threads, uncovered, self._consulted, agenda_turn_taken, available_phases)
            work = next((
                item for item in candidates
                if item.phase in available_phases and item.key not in attempted
                and self._assignment_attempts[item.key] < MAX_ASSIGNMENT_ATTEMPTS
            ), None)
            if work is None:
                break
            agent = min(
                roster[work.phase],
                key=lambda speaker: (self._agent_turns[speaker.social_agent_id], speaker.social_agent_id),
            )
            self._agent_turns[agent.social_agent_id] += 1
            attempted.add(work.key)
            agenda_turn_taken |= bool(work.topic)
            new, outcome = await self._scheduled_turn(env, agent, work, round_num, turn_num, utterances, uncovered)
            outcomes.append(outcome)
            if work.optional and outcome not in ("error", "transient_error", "stopped"):
                self._consulted.add(work.key)
                self._round_work["completed_consultation"] += 1
            if not new:
                self._assignment_attempts[work.key] += 1
                if work.optional and self._assignment_attempts[work.key] >= MAX_ASSIGNMENT_ATTEMPTS:
                    self._consulted.add(work.key)
                continue
            utterances.extend(new)
            updated = {thread.post_id: thread for thread in build_threads(utterances)}
            prior = next((thread for thread in threads if thread.post_id == work.post_id), None)
            current = updated.get(work.post_id)
            if prior is not None and current is not None:
                if prior.is_specified() and current.needs_spec():
                    self._round_work["reopened_specification"] += 1
                answered = len(prior.pending_questions()) - len(current.pending_questions())
                if answered > 0:
                    self._round_work["answered_questions"] += answered
                elif work.reason == "answer_question":
                    self._assignment_attempts[work.key] += 1
                    continue
            for entry in new:
                if not entry.unsupported:
                    self._round_work[entry.action] += 1
        if self.store.stop_requested():
            return False
        if outcomes and all(outcome in ("error", "transient_error") for outcome in outcomes):
            self._save(end_reason="llm_unavailable")
            raise RuntimeError("Cannot call LLM: every turn in the round failed.")
        return True

    def _coverage(self) -> SpecCoverage:
        """Requirements raised so far, specifications, confirmations and agenda progress, saved as run progress."""
        utterances = fetch_utterances(self.store.db_path)
        coverage = spec_coverage(utterances)
        uncovered = uncovered_agenda(utterances, self.agenda)
        self._save(
            requirements=coverage.requirements,
            specified=coverage.specified,
            confirmed=coverage.confirmed,
            agenda_total=len(self.agenda),
            agenda_covered=len(self.agenda) - len(uncovered),
        )
        return coverage

    def _round_focus(self) -> Tuple[Optional[int], bool]:
        """Focus requirement and whether it is ready to specify: one the Customer just answered on first, else the least discussed unspecified one."""
        threads = [t for t in build_threads(fetch_utterances(self.store.db_path)) if t.needs_spec()]
        if not threads:
            return None, False
        focus = min(threads, key=lambda t: (not t.ready_for_spec(), len(t.replies), t.post_id))
        return focus.post_id, focus.ready_for_spec()

    def _pending_spec_ids(self) -> List[int]:
        """Requirements whose thread has no current specification, in thread order."""
        return [
            thread.post_id
            for thread in build_threads(fetch_utterances(self.store.db_path))
            if thread.needs_spec()
        ]

    async def _write_specs(self, env: Any, ba: MeetingAgent) -> bool:
        """One closing turn per requirement still missing a specification; False when stopped."""
        for post_id in self._pending_spec_ids():
            if self.store.stop_requested():
                return False
            if post_id not in self._pending_spec_ids():
                continue  # an earlier turn already specified it
            ba.turn = Turn(
                self.last_round,
                SRS_PROTOCOL.closing_writer,
                allowed_actions(SRS_PROTOCOL.closing_writer),
                focus_post_id=post_id,
                pin_focus=True,
            )
            self._save(phase=SRS_PROTOCOL.closing_writer.value, speaker=ba.display_name)
            await env.step({ba: LLMAction()})
            self._log_rejections(ba, self.last_round, SRS_PROTOCOL.closing_writer)
            ba.turn = None
            if not self._collect(self.last_round, SRS_PROTOCOL.closing_writer.value):
                self.store.append_event(
                    "turn_skipped",
                    round=self.last_round,
                    agent_id=ba.social_agent_id,
                    phase=SRS_PROTOCOL.closing_writer.value,
                    post_id=post_id,
                    reason=ba.skip_reason or "no_action",
                )
                if ba.skip_reason == "no_valid_action":
                    break
        return True

    async def _review_specs(self, env: Any, customer: MeetingAgent) -> bool:
        """One Customer review turn per specification not yet confirmed; False when stopped."""
        unconfirmed = sum(
            1 for thread in build_threads(fetch_utterances(self.store.db_path))
            if thread.is_specified() and not thread.is_confirmed()
        )
        for _ in range(unconfirmed):
            if self.store.stop_requested():
                return False
            customer.turn = Turn(
                self.last_round, SRS_PROTOCOL.closing_reviewer, allowed_actions(SRS_PROTOCOL.closing_reviewer)
            )
            self._save(phase=SRS_PROTOCOL.closing_reviewer.value, speaker=customer.display_name)
            await env.step({customer: LLMAction()})
            self._log_rejections(customer, self.last_round, SRS_PROTOCOL.closing_reviewer)
            customer.turn = None
            if not self._collect(self.last_round, SRS_PROTOCOL.closing_reviewer.value):
                self.store.append_event("turn_skipped", round=self.last_round, agent_id=customer.social_agent_id,
                                        phase=SRS_PROTOCOL.closing_reviewer.value, reason=customer.skip_reason or "no_action")
                if customer.skip_reason == "no_valid_action":
                    break
        return True

    async def _close(self, env: Any, agents: List[MeetingAgent]) -> bool:
        """After the last round the Customer answers open questions, the BA writes every missing or outdated specification, then the Customer reviews; False when stopped."""
        ba = next((agent for agent in agents if agent.role_group == SRS_PROTOCOL.rule(SRS_PROTOCOL.closing_writer).role_group), None)
        customer = next((agent for agent in agents if agent.role_group == SRS_PROTOCOL.rule(SRS_PROTOCOL.closing_reviewer).role_group), None)
        pending = sum(1 for thread in build_threads(fetch_utterances(self.store.db_path)) if thread.needs_spec()) if ba else 0
        self.store.append_event("closing_start", requirements_without_spec=pending)
        if customer is not None:
            unanswered = sum(
                1 for thread in build_threads(fetch_utterances(self.store.db_path))
                if thread.needs_customer_reply()
            )
            for _ in range(unanswered):
                if self.store.stop_requested():
                    return False
                customer.turn = Turn(self.last_round, SRS_PROTOCOL.need_phase, [SrsAction.ELABORATE_DETAIL])
                self._save(phase=SRS_PROTOCOL.need_phase.value, speaker=customer.display_name)
                await env.step({customer: LLMAction()})
                self._log_rejections(customer, self.last_round, SRS_PROTOCOL.need_phase)
                customer.turn = None
                if not self._collect(self.last_round, SRS_PROTOCOL.closing_reviewer.value):
                    self.store.append_event("turn_skipped", round=self.last_round, agent_id=customer.social_agent_id,
                                            phase=SRS_PROTOCOL.need_phase.value, reason=customer.skip_reason or "no_action")
                    if customer.skip_reason == "no_valid_action":
                        break
        if ba is not None and not await self._write_specs(env, ba):
            return False

        # A review that adds detail outdates a spec; re-review at most CLOSING_REVIEW_PASSES times so closing always ends.
        for _ in range(CLOSING_REVIEW_PASSES):
            before = set(self._pending_spec_ids())
            if customer is not None and not await self._review_specs(env, customer):
                return False
            if ba is None or not set(self._pending_spec_ids()) - before:
                break
            if not await self._write_specs(env, ba):
                return False

        remaining = self._pending_spec_ids()
        if remaining:
            self.store.append_event("closing_incomplete", missing=remaining)

        coverage = self._coverage()
        self.store.append_event(
            "closing_end",
            requirements=coverage.requirements,
            specified=coverage.specified,
            confirmed=coverage.confirmed,
        )
        return True

    async def _serve_commands(self) -> None:
        """Keep the environment open after the meeting until a close_env command or a stop request arrives."""
        server = CommandServer(self.store)
        self.store.set_env_status("alive")
        self.store.append_event("env_waiting")
        deadline = time.monotonic() + ENV_IDLE_TIMEOUT_SECONDS
        try:
            while not self.store.stop_requested():
                command = server.poll()
                if command is None:
                    if time.monotonic() >= deadline:
                        self.store.append_event("env_idle_timeout")
                        break
                    await asyncio.sleep(COMMAND_POLL_SECONDS)
                    continue
                deadline = time.monotonic() + ENV_IDLE_TIMEOUT_SECONDS
                if command.command_type == CommandType.CLOSE_ENV.value:
                    server.respond(command, CommandStatus.COMPLETED, {"message": "Environment is closing"})
                    break
                else:
                    server.respond(command, CommandStatus.FAILED, error=f"Unknown command: {command.command_type}")
        finally:
            self.store.set_env_status("stopped")
            self.store.append_event("env_closed")

    async def run(self) -> RunState:
        """Run and finalize the meeting, then optionally serve post-meeting commands."""
        config = SimulationManager.get_config(self.simulation_id)
        if config is None:
            raise ValueError(f"Simulation config not found: {self.simulation_id}")
        profiles = SimulationManager.get_agents(self.simulation_id)
        event_config = config.get("event_config") or {}
        self.agenda = [
            str(topic).strip()
            for topic in (event_config.get("hot_topics") or [])
            if isinstance(topic, str) and topic.strip()
        ]
        self.goal = str(event_config.get("narrative_direction") or "").strip()
        round_config = config.get("round_config") or {}
        self.convergence_rounds = round_config.get("convergence_rounds")
        self.convergence_epsilon = float(round_config.get("convergence_epsilon", self.convergence_epsilon))
        self.extra_rounds = int(round_config.get("extra_rounds", 0) or 0)
        use_simulation_log_dir(self.store.oasis_log_dir)

        if os.path.exists(self.store.db_path):
            os.remove(self.store.db_path)
        self._save(
            status=RunStatus.RUNNING,
            pid=os.getpid(),
            started_at=utc_now_iso(),
            error=None,
            end_reason=None,
            agenda_total=len(self.agenda),
            agenda_covered=0,
            agent_count=len(profiles),
            stage="seeding",
            round_limit=meeting_round_limit(self.recommended_rounds, self.extra_rounds),
        )
        self.store.append_event(
            "simulation_start",
            total_rounds=self.recommended_rounds,
            round_limit=self.state.round_limit,
            agents=len(profiles),
            graph_memory=self.graph_memory is not None,
            narrative_direction=self.goal,
        )
        if self.graph_memory is not None:
            self.graph_memory.start()

        # Anchor every participant to one language so threads do not drift between VI and EN.
        simulation = SimulationManager.get_simulation(self.simulation_id)
        project = (
            ProjectManager.get_project(simulation.project_id)
            if simulation is not None and simulation.project_id else None
        )
        brief = simulation_brief(simulation, project)
        documents = ProjectManager.get_extracted_text(project.project_id) if project is not None else ""
        meeting_language = project_language(documents or "", brief or self.goal)
        for profile in profiles:
            profile["language"] = meeting_language

        graph, agents = build_agent_graph(
            profiles,
            self.store.db_path,
            self.model or create_meeting_model(),
            duplicate_checker=self.duplicate_checker,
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
            snapshot = round_metrics(self._coverage(), self.state.agenda_total, self.state.agenda_covered, None)
            history = [{"round": 0, **snapshot}]
            self._save(metrics_history=list(history))
            limit = self.state.round_limit or self.recommended_rounds
            quiet_rounds = 0
            round_num = 0
            while True:
                round_num += 1
                if self.store.stop_requested():
                    end_reason = "stopped"
                    break
                self.last_round = round_num
                self._round_work.clear()
                self._round_performance.clear()
                self._save(current_round=round_num, stage="discussion", phase=None, speaker=None)
                self.store.append_event("round_start", round=round_num)
                if not await self._run_round(env, agents, round_num):
                    end_reason = "stopped"
                    break
                coverage = self._coverage()
                snapshot = round_metrics(coverage, self.state.agenda_total, self.state.agenda_covered, history[-1])
                if self.convergence_rounds:
                    utterances = fetch_utterances(self.store.db_path)
                    work = open_meeting_work(build_threads(utterances), uncovered_agenda(utterances, self.agenda))
                    snapshot.update(
                        work=dict(self._round_work), performance=dict(self._round_performance), open_work_count=len(work),
                    )
                history.append({"round": round_num, **snapshot})
                memory = self.graph_memory.stats() if self.graph_memory is not None else {}
                self.store.append_event(
                    "round_end",
                    round=round_num,
                    requirements=coverage.requirements,
                    specified=coverage.specified,
                    confirmed=coverage.confirmed,
                    agenda_total=self.state.agenda_total,
                    agenda_covered=self.state.agenda_covered,
                    graph_items_sent=memory.get("items_sent"),
                    new_requirements=snapshot["new_requirements"],
                    d_spec=snapshot["d_spec"],
                    d_confirm=snapshot["d_confirm"],
                    d_agenda=snapshot["d_agenda"],
                    work=snapshot.get("work", {}), performance=snapshot.get("performance", {}),
                    open_work_count=snapshot.get("open_work_count"),
                )
                self._save(completed_rounds=round_num, metrics_history=list(history), phase=None, speaker=None)
                improving = still_improving(snapshot, self.convergence_epsilon)
                quiet_rounds = 0 if improving else quiet_rounds + 1
                if self.convergence_rounds and converged(history[1:], self.convergence_rounds, self.convergence_epsilon):
                    end_reason = "converged"
                elif self.convergence_rounds and quiet_rounds >= self.convergence_rounds:
                    end_reason = "blocked"
                elif round_num >= limit:
                    end_reason = "budget" if self.extra_rounds else "max_rounds"
                elif round_num < self.recommended_rounds:
                    continue
                elif improving or (self.convergence_rounds and quiet_rounds < self.convergence_rounds):
                    self._save(total_rounds=round_num + 1)
                    self.store.append_event("moderator", round=round_num, decision="extended", **snapshot)
                    continue
                self.store.append_event("moderator", round=round_num, decision=end_reason, **snapshot)
                break
            if end_reason != "stopped":
                self._save(stage="closing", phase="closing", speaker=None)
                if self.convergence_rounds:
                    # Scheduled rounds already include spec and review. Preserve unresolved work at the limit.
                    self.store.append_event(
                        "closing_start", requirements_without_spec=coverage.requirements - coverage.specified,
                    )
                    self.store.append_event(
                        "closing_end", requirements=coverage.requirements, specified=coverage.specified,
                        confirmed=coverage.confirmed, open_work_count=len(work),
                    )
                elif not await self._close(env, agents):
                    end_reason = "stopped"
        except Exception as error:
            logger.exception("Meeting %s failed", self.simulation_id)
            self._save(status=RunStatus.FAILED, error=str(error))
            raise
        finally:
            if self.graph_memory is not None:
                self._save(stage="graph_ingestion", phase="graph_ingestion", speaker=None)
                started = time.monotonic()
                ingestion = await asyncio.to_thread(self.graph_memory.stop)
                self.store.append_event("graph_memory", **ingestion, duration_ms=round((time.monotonic() - started) * 1000))
                self._save(
                    graph_pending_episodes=ingestion.get("unprocessed_episodes", 0),
                    graph_failed_batches=ingestion.get("failed_batches", 0),
                )
            if self.store.stop_requested():
                end_reason = "stopped"
            if self.normalizer is not None and self.state.status is not RunStatus.FAILED and end_reason != "stopped":
                self._save(stage="normalizing", phase="normalizing", speaker=None)
                started = time.monotonic()
                try:
                    req_set = await asyncio.to_thread(self.normalizer.normalize, self.simulation_id)
                    if self.store.stop_requested():
                        end_reason = "stopped"
                    else:
                        self.store.save_requirements(req_set.to_dict())
                        self._save(normalized_items=len(req_set.items))
                        self.store.append_event(
                            "requirements_normalized",
                            total_items=len(req_set.items),
                            open_items=len(req_set.open_items),
                            fallbacks=req_set.stats.get("fallbacks", 0),
                            duration_ms=round((time.monotonic() - started) * 1000),
                        )
                except Exception as norm_err:
                    logger.warning("Requirements normalization failed for %s: %s", self.simulation_id, norm_err)
                    self._save(normalization_error=str(norm_err))
                    self.store.append_event(
                        "normalization_error", error=str(norm_err),
                        duration_ms=round((time.monotonic() - started) * 1000),
                    )
            utterances = fetch_utterances(self.store.db_path)
            work = open_meeting_work(build_threads(utterances), uncovered_agenda(utterances, self.agenda))
            final = self.state.status
            if final is not RunStatus.FAILED:
                final = RunStatus.STOPPED if end_reason == "stopped" else RunStatus.COMPLETED
            self._save(
                status=final,
                end_reason=self.state.end_reason if final is RunStatus.FAILED else end_reason,
                stage=None, phase=None, speaker=None, open_work=work, completed_at=utc_now_iso(),
            )
            self.store.append_event("simulation_end", status=self.state.status.value, end_reason=self.state.end_reason)


def build_graph_services(simulation_id: str, llm_client: LLMClient, graph_memory: bool) -> Dict[str, Any]:
    """Duplicate checker, normalizer, plus the Zep retriever and live graph memory when Zep is configured."""
    services: Dict[str, Any] = {
        "duplicate_checker": DuplicateChecker(llm_client),
        "normalizer": RequirementNormalizer(llm_client),
    }
    state = SimulationManager.get_simulation(simulation_id)
    config = SimulationManager.get_config(simulation_id) or {}
    graph_id = config.get("graph_id") or simulation_graph_id(state)
    if not graph_id or not Config.ZEP_API_KEY:
        return services
    from app.utils.zep_client import get_zep_client

    zep_client = get_zep_client()
    services["retriever"] = GraphContextRetriever(graph_id, llm_client, zep_client)
    if graph_memory:
        services["graph_memory"] = GraphMemoryUpdater(graph_id, simulation_id, zep_client)
    services["normalizer"] = RequirementNormalizer(llm_client, zep_client=zep_client, graph_id=graph_id)
    return services


async def run_meeting(
    simulation_id: str,
    recommended_rounds: int,
    store: Optional[RunStore] = None,
    graph_memory: bool = True,
    wait_for_commands: bool = True,
) -> RunState:
    """Run a meeting with the configured LLM gateway and Zep graph; graph_memory feeds utterances into the graph, wait_for_commands keeps the environment open afterwards."""
    services = build_graph_services(simulation_id, LLMClient(), graph_memory)
    return await MeetingRun(simulation_id, recommended_rounds, store=store, wait_for_commands=wait_for_commands, **services).run()
