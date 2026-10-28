"""SRS meeting actions, turn phases and which roles may use which action."""

from __future__ import annotations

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
    SrsAction.SYNTHESIZE_SPEC: "write a plain-prose specification for one requirement that covers purpose and rationale, actors and main flow, behaviour in abnormal states (error, offline, overload), external systems touched, stated constraints and thresholds (else [TBD]), and Given/When/Then acceptance criteria",
    SrsAction.CONFIRM_SPEC: "confirm the latest specification matches your need",
}


class Phase(str, Enum):
    """Turn phases of the meeting: three per round in speaking order, then the BA's closing and Customer review."""

    CUSTOMER = "customer"
    BA = "ba"
    DOMAIN_EXPERT = "domain_expert"
    CLOSING = "closing"
    CLOSING_REVIEW = "closing_review"


ROUND_PHASES: Tuple[Phase, ...] = (Phase.CUSTOMER, Phase.BA, Phase.DOMAIN_EXPERT)

# Role alias group (see simulation_config_generator.ROLE_ALIASES) that speaks in each phase.
PHASE_ROLE_GROUP: Dict[Phase, Optional[str]] = {
    Phase.CUSTOMER: "customer",
    Phase.BA: "ba",
    Phase.DOMAIN_EXPERT: "domainexpert",
    Phase.CLOSING: "ba",
    Phase.CLOSING_REVIEW: "customer",
}

_PHASE_ACTIONS: Dict[Phase, List[SrsAction]] = {
    Phase.CUSTOMER: [SrsAction.PROPOSE_REQUIREMENT, SrsAction.ELABORATE_DETAIL, SrsAction.CONFIRM_SPEC],
    Phase.BA: [
        SrsAction.PROPOSE_REQUIREMENT,
        SrsAction.CLARIFY_QUESTION,
        SrsAction.CHALLENGE_ASSUMPTION,
        SrsAction.SYNTHESIZE_SPEC,
    ],
    Phase.DOMAIN_EXPERT: [SrsAction.ASSERT_CONSTRAINT, SrsAction.CHALLENGE_ASSUMPTION, SrsAction.ELABORATE_DETAIL],
    # After the last round the BA writes the specifications still missing or outdated, then the Customer reviews.
    Phase.CLOSING: [SrsAction.SYNTHESIZE_SPEC],
    Phase.CLOSING_REVIEW: [SrsAction.CONFIRM_SPEC, SrsAction.ELABORATE_DETAIL],
}


def allowed_actions(phase: Phase, role_group: Optional[str]) -> List[SrsAction]:
    """Actions a participant of role_group may take in phase."""
    return list(_PHASE_ACTIONS[phase])
