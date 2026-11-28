"""OASIS platform and agent action set extended with the SRS meeting actions."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from app.services.meeting import oasis_logs
from camel.toolkits import FunctionTool
from oasis.social_agent.agent_action import SocialAction
from oasis.social_platform.platform import Platform
from oasis.social_platform.typing import ActionType

from app.services.meeting.srs import SRS_ACTION_VALUES, SrsAction


class MeetingPlatform(Platform):
    """OASIS platform that also dispatches SRS actions and records them in trace."""

    def __init__(self, db_path: str, channel: Any = None) -> None:
        # The random recommender avoids downloading the twhin-bert model.
        super().__init__(
            db_path=db_path,
            channel=channel,
            recsys_type="random",
            refresh_rec_post_count=1,
            max_rec_post_len=1,
        )

    async def running(self) -> None:
        """Dispatch channel messages until EXIT, closing the SQLite connection on exit."""
        while True:
            message_id, data = await self.channel.receive_from()
            agent_id, message, action = data
            name = action.value if isinstance(action, ActionType) else str(action)

            if name == ActionType.EXIT.value:
                self.db_cursor.close()
                self.db.close()
                break

            try:
                if name in SRS_ACTION_VALUES:
                    result = await getattr(self, name)(agent_id, message)
                else:
                    result = await self._dispatch_builtin(name, agent_id, message)
            except Exception as error:
                result = {"success": False, "error": str(error)}
            await self.channel.send_to((message_id, agent_id, result))

    async def _dispatch_builtin(self, name: str, agent_id: int, message: Any) -> Dict[str, Any]:
        """Run a stock OASIS action the same way Platform.running binds its parameters."""
        try:
            action_type = ActionType(name)
        except ValueError:
            return {"success": False, "error": f"Unsupported action: {name}"}
        handler = getattr(self, action_type.value, None)
        if handler is None:
            return {"success": False, "error": f"Unsupported action: {name}"}
        param_names = handler.__code__.co_varnames[:handler.__code__.co_argcount]
        params: Dict[str, Any] = {}
        if len(param_names) >= 2:
            params["agent_id"] = agent_id
        if len(param_names) == 3:
            params[param_names[2]] = message
        return await handler(**params)

    def _now(self) -> str:
        return self.sandbox_clock.get_time_step()

    def _post_exists(self, post_id: Any) -> bool:
        self.db_cursor.execute("SELECT 1 FROM post WHERE post_id = ?", (post_id,))
        return self.db_cursor.fetchone() is not None

    def _record(self, agent_id: int, action: SrsAction, info: Dict[str, Any], now: str) -> None:
        self.pl_utils._record_trace(agent_id, action.value, info, now)

    async def propose_requirement(self, agent_id: int, message: Any) -> Dict[str, Any]:
        """Open a requirement thread as a post."""
        if isinstance(message, tuple):
            if len(message) == 3:
                content, agenda_topic, priority = message
            elif len(message) == 2:
                content, agenda_topic = message
                priority = "should"
            else:
                content = str(message[0]) if message else ""
                agenda_topic, priority = "", "should"
        else:
            content, agenda_topic, priority = str(message), "", "should"
        priority = str(priority or "should").lower().strip()
        if priority not in ("must", "should", "could"):
            priority = "should"
        now = self._now()
        with self.db:
            self.pl_utils._execute_db_command(
                "INSERT INTO post (user_id, content, created_at, num_likes, num_dislikes, num_shares) "
                "VALUES (?, ?, ?, 0, 0, 0)",
                (agent_id, content, now),
            )
            post_id = self.db_cursor.lastrowid
            info: Dict[str, Any] = {
                "content": content,
                "post_id": post_id,
                "agenda_topic": agenda_topic,
                "priority": priority,
            }
            self._record(agent_id, SrsAction.PROPOSE_REQUIREMENT, info, now)
        return {"success": True, "post_id": post_id}

    async def _reply(
        self,
        agent_id: int,
        action: SrsAction,
        post_id: Any,
        content: str,
        evidence: str = "",
        evidence_verified: Optional[bool] = None,
        spec_rowid: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not self._post_exists(post_id):
            return {"success": False, "error": f"Requirement #{post_id} does not exist"}
        now = self._now()
        with self.db:
            self.pl_utils._execute_db_command(
                "INSERT INTO comment (post_id, user_id, content, created_at) VALUES (?, ?, ?, ?)",
                (post_id, agent_id, content, now),
            )
            comment_id = self.db_cursor.lastrowid
            info: Dict[str, Any] = {"content": content, "post_id": post_id, "comment_id": comment_id}
            if evidence_verified is not None:
                info.update(evidence=evidence, evidence_verified=evidence_verified)
            if spec_rowid is not None:
                info["spec_rowid"] = spec_rowid
            self._record(agent_id, action, info, now)
        return {"success": True, "post_id": post_id, "comment_id": comment_id}

    async def clarify_question(self, agent_id: int, message: Tuple[int, str]) -> Dict[str, Any]:
        """Ask a probing question on a requirement thread."""
        return await self._reply(agent_id, SrsAction.CLARIFY_QUESTION, *message)

    async def elaborate_detail(self, agent_id: int, message: Tuple[Any, ...]) -> Dict[str, Any]:
        """Add detail to a requirement thread."""
        return await self._reply(agent_id, SrsAction.ELABORATE_DETAIL, *message)

    async def assert_constraint(self, agent_id: int, message: Tuple[Any, ...]) -> Dict[str, Any]:
        """State a rule or constraint on a requirement thread."""
        return await self._reply(agent_id, SrsAction.ASSERT_CONSTRAINT, *message)

    async def challenge_assumption(self, agent_id: int, message: Tuple[Any, ...]) -> Dict[str, Any]:
        """Question an assumption on a requirement thread."""
        return await self._reply(agent_id, SrsAction.CHALLENGE_ASSUMPTION, *message)

    async def synthesize_spec(self, agent_id: int, message: Tuple[Any, ...]) -> Dict[str, Any]:
        """Write the specification of a requirement thread."""
        return await self._reply(agent_id, SrsAction.SYNTHESIZE_SPEC, *message)

    async def confirm_spec(self, agent_id: int, message: Tuple[Any, ...]) -> Dict[str, Any]:
        """Record the specification version the participant reviewed."""
        post_id, content, *version = message
        self.db_cursor.execute(
            "SELECT rowid FROM trace WHERE action = ? "
            "AND CASE WHEN json_valid(info) THEN json_extract(info, '$.post_id') END = ? "
            "ORDER BY rowid DESC LIMIT 1",
            (SrsAction.SYNTHESIZE_SPEC.value, post_id),
        )
        latest = self.db_cursor.fetchone()
        if not latest or (version and version[0] is not None and version[0] != latest[0]):
            return {"success": False, "error": "The specification changed before confirmation"}
        return await self._reply(agent_id, SrsAction.CONFIRM_SPEC, post_id, content, spec_rowid=latest[0])


class MeetingAction(SocialAction):
    """Agent-side SRS actions sent to the MeetingPlatform over the OASIS channel."""

    def get_openai_function_list(self) -> List[FunctionTool]:
        """The SRS actions, looked up by name when an action is performed."""
        return [FunctionTool(func) for func in (
            self.propose_requirement,
            self.clarify_question,
            self.elaborate_detail,
            self.assert_constraint,
            self.challenge_assumption,
            self.synthesize_spec,
            self.confirm_spec,
        )]

    async def propose_requirement(self, content: str, agenda_topic: str = "", priority: str = "should") -> Dict[str, Any]:
        """Open a new requirement thread."""
        return await self.perform_action((content, agenda_topic, priority), SrsAction.PROPOSE_REQUIREMENT.value)

    async def clarify_question(self, post_id: int, content: str) -> Dict[str, Any]:
        """Ask a probing question about a requirement."""
        return await self.perform_action((post_id, content), SrsAction.CLARIFY_QUESTION.value)

    async def elaborate_detail(
        self, post_id: int, content: str, evidence: str = "", evidence_verified: Optional[bool] = None
    ) -> Dict[str, Any]:
        """Add concrete detail to a requirement, with the quoted evidence and whether it was found."""
        return await self.perform_action((post_id, content, evidence, evidence_verified), SrsAction.ELABORATE_DETAIL.value)

    async def assert_constraint(
        self, post_id: int, content: str, evidence: str = "", evidence_verified: Optional[bool] = None
    ) -> Dict[str, Any]:
        """State a business rule or constraint on a requirement, with the quoted evidence and whether it was found."""
        return await self.perform_action((post_id, content, evidence, evidence_verified), SrsAction.ASSERT_CONSTRAINT.value)

    async def challenge_assumption(
        self, post_id: int, content: str, evidence: str = "", evidence_verified: Optional[bool] = None
    ) -> Dict[str, Any]:
        """Challenge an assumption behind a requirement, with the quoted evidence and whether it was found."""
        return await self.perform_action((post_id, content, evidence, evidence_verified), SrsAction.CHALLENGE_ASSUMPTION.value)

    async def synthesize_spec(
        self, post_id: int, content: str, evidence: str = "", evidence_verified: Optional[bool] = None
    ) -> Dict[str, Any]:
        """Write the specification of a requirement, with the quoted evidence and whether it was found."""
        return await self.perform_action((post_id, content, evidence, evidence_verified), SrsAction.SYNTHESIZE_SPEC.value)

    async def confirm_spec(
        self, post_id: int, content: str, spec_rowid: Optional[int] = None
    ) -> Dict[str, Any]:
        """Confirm the specification of a requirement matches your need."""
        return await self.perform_action((post_id, content, spec_rowid), SrsAction.CONFIRM_SPEC.value)
