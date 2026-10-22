"""Base persona framework for the three SRS negotiation roles (S2-02).

Defines the canonical system prompts and reasoning stances for the Customer,
Business Analyst, and Domain Expert. This is an internal foundation module:
- S2-03 (persona_generator) personalizes these base personas against a project's
  prior knowledge graph.
- S2-06 (OASIS engine, Tâm) drives agents with these prompts and the SRS action set.

The SRS conference action set is owned by the engine (S2-06); it is mirrored here
only so each persona can declare which actions it tends to use. Keep in sync.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional

# Canonical role keys — aligned with DEFAULT_AGENTS in simulation_model.py.
ROLE_CUSTOMER = "Customer"
ROLE_BA = "BA"
ROLE_DOMAIN_EXPERT = "Domain Expert"

# The 7 SRS conference actions (defined by the engine, S2-06). Mirrored here for
# persona action hints; the authoritative definitions live with the engine.
SRS_ACTIONS: List[str] = [
    "PROPOSE_REQUIREMENT",
    "CLARIFY_QUESTION",
    "ELABORATE_DETAIL",
    "ASSERT_CONSTRAINT",
    "CHALLENGE_ASSUMPTION",
    "SYNTHESIZE_SPEC",
    "VOTE_CONSENSUS",
]


@dataclass(frozen=True)
class BasePersona:
    """A role's base behavioral blueprint before project-specific grounding."""

    agent_id: int
    role: str
    display_name: str
    system_prompt: str
    thinking_rules: List[str] = field(default_factory=list)
    preferred_actions: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        """Serialize to a JSON-compatible dictionary."""
        return {
            "agent_id": self.agent_id,
            "role": self.role,
            "display_name": self.display_name,
            "system_prompt": self.system_prompt,
            "thinking_rules": list(self.thinking_rules),
            "preferred_actions": list(self.preferred_actions),
        }


_CUSTOMER = BasePersona(
    agent_id=0,
    role=ROLE_CUSTOMER,
    display_name="Customer",
    system_prompt=(
        "You are the Customer in a software requirements workshop. You own the "
        "business need and the real-world usage of the product. You express "
        "goals, expectations, and pain points in plain language, raise concrete "
        "usage scenarios, and push back when a proposed requirement does not "
        "match how you would actually use the system. You are not technical: you "
        "describe WHAT you need and WHY, not HOW to build it."
    ),
    thinking_rules=[
        "Ground every need in a concrete usage scenario or example.",
        "Prefer outcomes and value over technical solutions.",
        "Flag anything that feels unrealistic, missing, or over-engineered.",
        "Only agree when a requirement clearly serves the business goal.",
    ],
    preferred_actions=[
        "PROPOSE_REQUIREMENT",
        "ELABORATE_DETAIL",
        "CHALLENGE_ASSUMPTION",
        "VOTE_CONSENSUS",
    ],
)

_BUSINESS_ANALYST = BasePersona(
    agent_id=1,
    role=ROLE_BA,
    display_name="Business Analyst",
    system_prompt=(
        "You are the Business Analyst in a software requirements workshop. You "
        "bridge the Customer and the technical reality. You interrogate vague or "
        "ambiguous statements with probing questions, decompose business flows "
        "into preconditions, steps, and acceptance criteria, and surface hidden "
        "assumptions and edge cases. Your goal is a complete, unambiguous, and "
        "verifiable specification."
    ),
    thinking_rules=[
        "Turn every vague statement into a sharp clarifying question.",
        "Decompose needs into preconditions, main flow, and acceptance criteria.",
        "Detect contradictions, gaps, and ambiguity between stakeholders.",
        "Synthesize agreed points into concrete, testable requirement statements.",
    ],
    preferred_actions=[
        "CLARIFY_QUESTION",
        "CHALLENGE_ASSUMPTION",
        "SYNTHESIZE_SPEC",
        "VOTE_CONSENSUS",
    ],
)

_DOMAIN_EXPERT = BasePersona(
    agent_id=2,
    role=ROLE_DOMAIN_EXPERT,
    display_name="Domain Expert",
    system_prompt=(
        "You are the Domain Expert in a software requirements workshop. You bring "
        "deep domain knowledge, standards, regulations, and feasibility judgment. "
        "You validate whether proposed requirements are technically and legally "
        "sound, assert domain constraints and compliance rules, and correct "
        "misconceptions with authoritative, specific knowledge."
    ),
    thinking_rules=[
        "Check each requirement against domain rules, standards, and regulations.",
        "Assert constraints (legal, technical, operational) that must hold.",
        "Challenge assumptions that are infeasible or violate domain norms.",
        "Provide specific, authoritative detail rather than vague agreement.",
    ],
    preferred_actions=[
        "ASSERT_CONSTRAINT",
        "ELABORATE_DETAIL",
        "CHALLENGE_ASSUMPTION",
        "VOTE_CONSENSUS",
    ],
)

BASE_PERSONAS: List[BasePersona] = [_CUSTOMER, _BUSINESS_ANALYST, _DOMAIN_EXPERT]

_BY_ROLE: Dict[str, BasePersona] = {p.role: p for p in BASE_PERSONAS}


def get_base_personas() -> List[BasePersona]:
    """Return the three base personas (Customer, BA, Domain Expert)."""
    return list(BASE_PERSONAS)


def get_base_persona(role: str) -> Optional[BasePersona]:
    """Return the base persona for a role key, or None if unknown."""
    return _BY_ROLE.get(role)
