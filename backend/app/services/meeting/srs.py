"""SRS meeting actions, turn phases and which roles may use which action."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Dict, List, Optional, Tuple


class SrsAction(str, Enum):
    """Actions a participant can take in a requirements-analysis meeting."""

    PROPOSE_REQUIREMENT = "propose_requirement"
    CLARIFY_QUESTION = "clarify_question"
    ELABORATE_DETAIL = "elaborate_detail"
    ASSERT_CONSTRAINT = "assert_constraint"
    CHALLENGE_ASSUMPTION = "challenge_assumption"
    SYNTHESIZE_SPEC = "synthesize_spec"
    CONFIRM_SPEC = "confirm_spec"


SRS_ACTION_VALUES: Tuple[str, ...] = tuple(action.value for action in SrsAction)
TURNS_PER_ROUND = 3

# Actions that answer an existing requirement thread (stored as comments).
REPLY_ACTIONS = frozenset({
    SrsAction.CLARIFY_QUESTION,
    SrsAction.ELABORATE_DETAIL,
    SrsAction.ASSERT_CONSTRAINT,
    SrsAction.CHALLENGE_ASSUMPTION,
    SrsAction.SYNTHESIZE_SPEC,
    SrsAction.CONFIRM_SPEC,
})

# Statements that must quote their evidence from the meeting or the knowledge graph context.
EVIDENCE_ACTIONS = frozenset({
    SrsAction.ELABORATE_DETAIL,
    SrsAction.ASSERT_CONSTRAINT,
    SrsAction.CHALLENGE_ASSUMPTION,
    SrsAction.SYNTHESIZE_SPEC,
})

ACTION_GUIDE: Dict[SrsAction, str] = {
    SrsAction.PROPOSE_REQUIREMENT: "open a new requirement thread with a need, goal or feature",
    SrsAction.CLARIFY_QUESTION: "ask a probing question about scope, flow, preconditions or acceptance criteria",
    SrsAction.ELABORATE_DETAIL: "add concrete detail, scenarios or examples to a requirement",
    SrsAction.ASSERT_CONSTRAINT: "state a business rule, regulation, standard or feasibility constraint",
    SrsAction.CHALLENGE_ASSUMPTION: "question an assumption or point out a conflict or risk",
    SrsAction.SYNTHESIZE_SPEC: "write a plain-prose specification for one requirement that covers purpose and rationale, actors and main flow, behaviour in abnormal states (error, offline, overload), external systems touched, stated constraints and thresholds (else [TBD]), and Given/When/Then acceptance criteria; it settles every conflict or challenge raised on the requirement, or marks it [TBD]",
    SrsAction.CONFIRM_SPEC: "confirm the latest specification matches your need and settles the points raised on it",
}


class Phase(str, Enum):
    """Turn phases of the meeting: three per round in speaking order, then the BA's closing and Customer review."""

    CUSTOMER = "customer"
    BA = "ba"
    DOMAIN_EXPERT = "domain_expert"
    CLOSING = "closing"
    CLOSING_REVIEW = "closing_review"


@dataclass(frozen=True)
class PhaseRule:
    """Who speaks in a phase, what they may do, and which meeting duties the engine gives them."""

    role_group: str  # role alias group (see simulation_config_generator.ROLE_ALIASES)
    actions: Tuple[SrsAction, ...]
    # Speaks for the need: answers open questions, opens agenda topics, confirms specifications.
    holds_need: bool = False
    # Drives the meeting toward specifications: proposes while the agenda is uncovered, specifies answered focuses, probes off-agenda proposals.
    facilitates: bool = False
    # Discussion replies keep to the round's focus requirement.
    works_focus: bool = False


@dataclass(frozen=True)
class MeetingProtocol:
    """Meeting rules as data: the engine and agents read duties from here, so a new meeting kind is a new protocol."""

    name: str
    round_phases: Tuple[Phase, ...]
    rules: Dict[Phase, PhaseRule]
    # Closing: the phase that writes missing specifications and the one that reviews them.
    closing_writer: Phase
    closing_reviewer: Phase

    def rule(self, phase: Phase) -> PhaseRule:
        """The rule of a phase."""
        return self.rules[phase]

    def role_groups(self, duty: str) -> frozenset:
        """Role groups that hold a duty (holds_need, facilitates or works_focus) in some phase."""
        return frozenset(rule.role_group for rule in self.rules.values() if getattr(rule, duty))

    @property
    def need_phase(self) -> Phase:
        """The round phase whose speaker holds the need; closing uses it to answer open questions."""
        return next(phase for phase in self.round_phases if self.rule(phase).holds_need)


SRS_PROTOCOL = MeetingProtocol(
    name="srs",
    # Three turns per round in speaking order, then the BA's closing and the Customer's review.
    round_phases=(Phase.CUSTOMER, Phase.BA, Phase.DOMAIN_EXPERT),
    rules={
        Phase.CUSTOMER: PhaseRule(
            "customer",
            (SrsAction.PROPOSE_REQUIREMENT, SrsAction.ELABORATE_DETAIL, SrsAction.CONFIRM_SPEC),
            holds_need=True,
        ),
        Phase.BA: PhaseRule(
            "ba",
            (
                SrsAction.PROPOSE_REQUIREMENT,
                SrsAction.CLARIFY_QUESTION,
                SrsAction.CHALLENGE_ASSUMPTION,
                SrsAction.SYNTHESIZE_SPEC,
            ),
            facilitates=True,
            works_focus=True,
        ),
        Phase.DOMAIN_EXPERT: PhaseRule(
            "domainexpert",
            (SrsAction.ASSERT_CONSTRAINT, SrsAction.CHALLENGE_ASSUMPTION, SrsAction.ELABORATE_DETAIL),
            works_focus=True,
        ),
        Phase.CLOSING: PhaseRule("ba", (SrsAction.SYNTHESIZE_SPEC,), facilitates=True),
        Phase.CLOSING_REVIEW: PhaseRule(
            "customer", (SrsAction.CONFIRM_SPEC, SrsAction.ELABORATE_DETAIL), holds_need=True
        ),
    },
    closing_writer=Phase.CLOSING,
    closing_reviewer=Phase.CLOSING_REVIEW,
)

ROUND_PHASES: Tuple[Phase, ...] = SRS_PROTOCOL.round_phases
PHASE_ROLE_GROUP: Dict[Phase, Optional[str]] = {phase: rule.role_group for phase, rule in SRS_PROTOCOL.rules.items()}


def allowed_actions(phase: Phase) -> List[SrsAction]:
    """Actions the speaker of a phase may take."""
    return list(SRS_PROTOCOL.rule(phase).actions)
