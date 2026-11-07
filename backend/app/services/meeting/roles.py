"""Meeting participants as OASIS users: completed profiles, role framework and the system message template."""

from __future__ import annotations

from typing import Any, Dict, Optional

from camel.prompts import TextPrompt

from app.services.persona_generator import BasePersona, build_profile, get_base_personas
from app.services.simulation_config_generator import agent_role, normalize_role, role_group
from app.utils.language import LANGUAGE_NAMES

# System message of a participant, laid out like the OASIS Reddit user prompt (objective, self-description,
# response method) but for a requirements workshop; filled by UserInfo.to_custom_system_message.
MEETING_SYSTEM_TEMPLATE = TextPrompt(
    "# OBJECTIVE\n"
    "You are {name}, the {role} in a software requirements workshop with a Customer, a Business Analyst "
    "and a Domain Expert. Each turn you see the meeting so far and take exactly one meeting action.\n\n"
    "# SELF-DESCRIPTION\n"
    "Your actions should be consistent with your self-description and personality.\n"
    "{user_char}\n"
    "Profession: {profession}.\n"
    "Your goals in this workshop: {goals}\n\n"
    "# YOUR ROLE\n"
    "{role_stance}\n"
    "How you think:\n"
    "{thinking_rules}\n\n"
    "# GROUNDING RULES\n"
    "Everything you say must come from the meeting so far, the knowledge graph context you are shown, or your "
    "own self-description. Do not use outside knowledge to add laws, standards, figures or product names. "
    "When something has not been said or is not in the context, say that it is not known yet or ask about it; "
    "never make it up. Any figure, law, standard or business rule you cannot quote from the meeting or the "
    "knowledge graph context must be written [TBD] or asked about as a question. Support each statement with a "
    "verbatim quote from the meeting or the knowledge graph context as its evidence; a statement without such a "
    "quote is flagged as unsupported.\n\n"
    "# RESPONSE METHOD\n"
    "Perform exactly one action by tool calling. {language_instruction} Write plain prose with "
    "no Markdown. Keep a statement under 150 words; a specification may use up to 400 words."
)

_BASE_BY_GROUP: Dict[Optional[str], BasePersona] = {
    role_group(normalize_role(persona.role)): persona for persona in get_base_personas()
}


def participant_role_group(profile: Dict[str, Any]) -> Optional[str]:
    """Alias group (customer, ba, domainexpert) of a participant profile, if known."""
    return role_group(normalize_role(agent_role(profile)))


def participant_name(profile: Dict[str, Any], agent_id: int) -> str:
    """Display name of a participant, falling back to its role."""
    for key in ("name", "realname", "username", "user_name"):
        value = str(profile.get(key) or "").strip()
        if value:
            return value
    return agent_role(profile) or f"Participant {agent_id}"


def complete_profile(profile: Dict[str, Any]) -> Dict[str, Any]:
    """Profile with every persona and role-framework field, filled from the base persona of its role."""
    base = _BASE_BY_GROUP.get(participant_role_group(profile))
    if base is None:
        return dict(profile)
    filled = build_profile(base, {}, "fallback", str(profile.get("language") or "en"))
    given = {key: value for key, value in profile.items() if value not in (None, "", [])}
    filled.update(given)
    if "user_char" not in given:
        # Keep user_char in step with the bio and persona actually used.
        filled["user_char"] = " ".join(f"{filled['bio']} {filled['persona']}".split())
    return filled


def _lines(value: Any) -> str:
    items = value if isinstance(value, list) else [value]
    return "\n".join(f"- {item}" for item in items if str(item or "").strip()) or "- Stay true to your role."


def system_profile(
    profile: Dict[str, Any], agent_id: int, language: Optional[str] = None
) -> Dict[str, str]:
    """Values for MEETING_SYSTEM_TEMPLATE, keyed exactly by its placeholders."""
    name = participant_name(profile, agent_id)
    bio = str(profile.get("bio") or "").strip()
    persona = str(profile.get("persona") or "").strip()
    user_char = str(profile.get("user_char") or "").strip() or " ".join(part for part in (bio, persona) if part)
    goals = profile.get("goals") or []
    lang = language or str(profile.get("language") or "en")
    return {
        "name": name,
        "role": agent_role(profile) or "Participant",
        "user_char": user_char or f"{name} takes part in the workshop.",
        "profession": str(profile.get("profession") or agent_role(profile) or "participant"),
        "goals": "; ".join(str(goal) for goal in goals) if isinstance(goals, list) else str(goals),
        "role_stance": str(profile.get("system_prompt") or "").strip(),
        "thinking_rules": _lines(profile.get("thinking_rules")),
        "language_instruction": (
            f"Write every statement, question and specification in "
            f"{LANGUAGE_NAMES.get(lang, LANGUAGE_NAMES['en'])}; never switch language mid-meeting."
        ),
    }
