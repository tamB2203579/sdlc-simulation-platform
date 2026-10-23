"""OASIS meeting participant that chooses its action by tool calling, like an OASIS social agent."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import re
from typing import Any, Callable, Dict, List, Optional, Sequence

from app.services.meeting import oasis_logs
from camel.messages import BaseMessage
from camel.models import ModelFactory
from camel.toolkits import FunctionTool
from camel.types import ModelPlatformType
from oasis.social_agent.agent import SocialAgent
from oasis.social_agent.agent_environment import SocialEnvironment
from oasis.social_platform.config import UserInfo
from oasis.social_platform.typing import ActionType

from app.config import Config
from app.services.meeting.platform import MeetingAction
from app.services.meeting.roles import MEETING_SYSTEM_TEMPLATE, participant_name, participant_role_group, system_profile
from app.services.meeting.srs import ACTION_GUIDE, EVIDENCE_ACTIONS, Phase, SrsAction
from app.services.meeting.transcript import RequirementThread, Utterance, build_threads, fetch_utterances, render_meeting_state
from app.services.simulation_config_generator import agent_role

logger = logging.getLogger(__name__)
agent_log = logging.getLogger("social.agent")

AGENT_TEMPERATURE = 0.4
TARGETED_ACTIONS = frozenset(action for action in SrsAction if action is not SrsAction.PROPOSE_REQUIREMENT)
MIN_EVIDENCE_CHARS = 12
_QUOTE_CHARS = "\"'“”‘’«»`*"


def _normalize_quote(text: str) -> str:
    return " ".join(text.translate({ord(ch): " " for ch in _QUOTE_CHARS}).casefold().split())


def _evidence_fragments(evidence: str) -> List[str]:
    """Quoted passages of the evidence, or its parts split on ellipses, semicolons and line breaks."""
    def keep(parts: List[str]) -> List[str]:
        cleaned = (_normalize_quote(part).strip(" .,;:") for part in parts)
        return [part for part in cleaned if len(part) >= MIN_EVIDENCE_CHARS]

    # Short quoted words inside a passage are not quotes of their own.
    return keep(re.findall(r"[\"“«]([^\"”»]+)[\"”»]", evidence)) or keep(re.split(r"\.\.\.|…|;|\n", evidence))


def verify_evidence(evidence: str, observation: str) -> bool:
    """True when every fragment of the quoted evidence occurs verbatim in what the speaker was shown."""
    seen = _normalize_quote(observation)

    def found(fragment: str) -> bool:
        # Accept a leading speaker label such as "Domain Expert: <quote>".
        label, _, rest = fragment.partition(": ")
        return fragment in seen or (bool(rest) and len(label) <= 40 and len(rest) >= MIN_EVIDENCE_CHARS and rest in seen)

    fragments = _evidence_fragments(evidence or "")
    return bool(fragments) and all(found(fragment) for fragment in fragments)


@dataclass
class Turn:
    """What a participant may do on its current turn."""

    round_num: int
    phase: Phase
    actions: List[SrsAction]
    graph_context: str = ""


class _MaxTokensWarningFilter(logging.Filter):
    """Drops CAMEL's warning about the unset max_tokens, which is left unset on purpose."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        return not ("max_tokens" in message and "Invalid or missing" in message)


logging.getLogger().addFilter(_MaxTokensWarningFilter())


def create_meeting_model() -> Any:
    """CAMEL model backend through which participants pick their action by tool calling."""
    return ModelFactory.create(
        model_platform=ModelPlatformType.OPENAI_COMPATIBLE_MODEL,
        model_type=Config.LLM_MODEL_NAME,
        url=Config.LLM_BASE_URL,
        api_key=Config.LLM_API_KEY,
        model_config_dict={"temperature": AGENT_TEMPERATURE},
    )


def action_targets(action: SrsAction, threads: Sequence[RequirementThread]) -> List[int]:
    """Requirement ids an action may target this turn; a specification only where one is missing or outdated."""
    if action is SrsAction.SYNTHESIZE_SPEC:
        return [thread.post_id for thread in threads if thread.needs_spec()]
    return [thread.post_id for thread in threads]


def tool_schema(action: SrsAction, post_ids: Optional[List[int]]) -> Dict[str, Any]:
    """OpenAI tool schema of one meeting action, limiting post_id to this turn's valid targets."""
    properties: Dict[str, Any] = {}
    required: List[str] = []
    if action in TARGETED_ACTIONS:
        properties["post_id"] = {
            "type": "integer",
            "enum": list(post_ids or []),
            "description": "Id of the requirement this action refers to, as shown with # in the meeting.",
        }
        required.append("post_id")
    limit = 400 if action is SrsAction.SYNTHESIZE_SPEC else 150
    properties["content"] = {"type": "string", "description": f"What you say, plain prose under {limit} words."}
    required.append("content")
    if action in EVIDENCE_ACTIONS:
        properties["evidence"] = {
            "type": "string",
            "description": "A verbatim quote from the meeting or the knowledge graph context that supports what "
                           "you say; an empty string when nothing shown supports it.",
        }
        required.append("evidence")
    return {
        "type": "function",
        "function": {
            "name": action.value,
            "description": ACTION_GUIDE[action],
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


class MeetingEnvironment(SocialEnvironment):
    """What a participant observes on its turn: the meeting so far, graph context and its options."""

    async def to_text_prompt(  # type: ignore[override]
        self,
        turn: Turn,
        utterances: Sequence[Utterance],
        targets: Dict[SrsAction, Optional[List[int]]],
    ) -> str:
        options = []
        for action, post_ids in targets.items():
            where = f" (on {', '.join(f'#{i}' for i in post_ids)})" if post_ids else ""
            options.append(f"- {action.value}: {ACTION_GUIDE[action]}{where}")
        sections = [f"## Meeting so far\n{render_meeting_state(utterances)}"]
        if turn.graph_context:
            sections.append(f"## Knowledge graph context\n{turn.graph_context}")
        sections.append(
            f"## Your turn (round {turn.round_num}, {turn.phase.value} phase)\n"
            + "You may:\n" + "\n".join(options) + "\n"
            "Refer only to the requirement ids listed above and never number requirements yourself. "
            "Do not propose a requirement that repeats an existing one."
        )
        return "\n\n".join(sections)


class MeetingAgent(SocialAgent):
    """Meeting participant: an OASIS agent whose persona is its system message and whose actions are tools."""

    def __init__(
        self,
        agent_id: int,
        profile: Dict[str, Any],
        agent_config: Dict[str, Any],
        db_path: str,
        model: Any,
    ) -> None:
        self.profile = profile
        self.agent_config = agent_config
        self.role = agent_role(profile) or "Participant"
        self.role_group = participant_role_group(profile)
        self.display_name = participant_name(profile, agent_id)
        # user_name carries the role so the transcript can JOIN it from the user table.
        user_info = UserInfo(
            user_name=self.role,
            name=self.display_name,
            description=str(profile.get("bio") or self.display_name),
            profile=system_profile(profile, agent_id),
            recsys_type="reddit",
        )
        super().__init__(
            agent_id=agent_id,
            user_info=user_info,
            user_info_template=MEETING_SYSTEM_TEMPLATE,
            model=model,
            # Tools are replaced on every turn; do_nothing only keeps SocialAgent from loading all social actions.
            available_actions=[ActionType.DO_NOTHING],
        )
        agent_log.info(f"Agent {agent_id} ({self.role}) system message: {self.system_message.content}")
        self.env = MeetingEnvironment(MeetingAction(agent_id, self.channel))
        self.db_path = db_path
        self.turn: Optional[Turn] = None
        self.skip_reason: Optional[str] = None
        self._acted = False
        self._observation = ""

    def _guarded(self, action: SrsAction, post_ids: Optional[List[int]]) -> Callable[..., Any]:
        """Tool body that allows one valid action per turn before handing it to the platform."""
        method = getattr(self.env.action, action.value)

        async def run(**kwargs: Any) -> Dict[str, Any]:
            if self._acted:
                return {"success": False, "error": "Only one action per turn."}
            if post_ids is not None and kwargs.get("post_id") not in post_ids:
                return {"success": False, "error": f"Choose one of the requirements {post_ids}."}
            if action in EVIDENCE_ACTIONS:
                # The quote must exist in what this agent was shown; otherwise the statement is flagged unsupported.
                kwargs["evidence"] = str(kwargs.get("evidence") or "")
                kwargs["evidence_verified"] = verify_evidence(kwargs["evidence"], self._observation)
            self._acted = True
            return await method(**kwargs)

        run.__name__ = action.value
        return run

    def turn_targets(self, turn: Turn, threads: Sequence[RequirementThread]) -> Dict[SrsAction, Optional[List[int]]]:
        """Allowed actions of the turn and their valid targets; actions without a target are dropped."""
        targets: Dict[SrsAction, Optional[List[int]]] = {}
        for action in turn.actions:
            if action not in TARGETED_ACTIONS:
                targets[action] = None
                continue
            post_ids = action_targets(action, threads)
            if post_ids:
                targets[action] = post_ids
        return targets

    async def perform_action_by_llm(self) -> Any:
        """Observe the meeting and perform one SRS action through tool calling; None when the turn is skipped."""
        turn = self.turn
        self.skip_reason = None
        if turn is None:
            return None
        utterances = fetch_utterances(self.db_path)
        targets = self.turn_targets(turn, build_threads(utterances))
        if not targets:
            self.skip_reason = "no_valid_action"
            return None

        # The observation already holds the whole meeting, so each turn starts from the system message only.
        self.clear_memory()
        self.remove_tools(list(self.tool_dict))
        self.add_tools([
            FunctionTool(self._guarded(action, post_ids), openai_tool_schema=tool_schema(action, post_ids))
            for action, post_ids in targets.items()
        ])
        self._acted = False
        prompt = await self.env.to_text_prompt(turn, utterances, targets)
        # Evidence may quote the meeting, the graph context or the agent's own self-description.
        self._observation = f"{self.system_message.content}\n{prompt}"
        agent_log.info(f"Agent {self.social_agent_id} observing environment: {prompt}")
        try:
            response = await self.astep(BaseMessage.make_user_message(role_name="User", content=prompt))
        except Exception as error:
            agent_log.error(f"Agent {self.social_agent_id} error: {error}")
            logger.warning("Agent %s skipped its turn: %s", self.social_agent_id, error)
            self.skip_reason = "error"
            return None
        for tool_call in response.info.get("tool_calls") or []:
            agent_log.info(f"Agent {self.social_agent_id} performed action: {tool_call.tool_name} with args: {tool_call.args}")
        if not self._acted:
            self.skip_reason = "no_tool_call"
        return response
