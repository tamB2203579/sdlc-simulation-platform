"""Persona grounding service (S2-03).

Personalizes the three base personas (S2-02) against a project's prior knowledge
graph and raw documents via the LiteLLM gateway, producing agent profiles saved
to profiles.json. These profiles feed the OASIS user table at run time (S2-06).
"""

from typing import Any, Callable, Dict, List, Optional

from app.models.project_model import ProjectManager
from app.models.simulation_model import SimulationManager, SimulationStatus
from app.services.personas import BasePersona, get_base_personas
from app.utils.llm_client import LLMClient
from app.utils.logger import get_logger

logger = get_logger(__name__)

ProgressCallback = Callable[[str, int], None]

_MAX_ENTITIES = 40
_MAX_TEXT_CHARS = 6000

PROFILE_SYSTEM_PROMPT = (
    "You are designing stakeholder personas for a software requirements workshop. "
    "Given three fixed roles (Customer, Business Analyst, Domain Expert) and a "
    "specific software project (its requirement brief, domain entities, and source "
    "text), craft a realistic, project-specific persona for EACH role. Keep each "
    "role's core stance, but ground the name, background, and concerns in THIS "
    "project's domain. Output valid JSON only."
)


def _profiles_schema() -> Dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "profiles": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "role": {"type": "string"},
                        "name": {"type": "string"},
                        "bio": {"type": "string"},
                        "persona": {"type": "string"},
                        "goals": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["role", "name", "bio", "persona"],
                },
            }
        },
        "required": ["profiles"],
    }


def _summarize_entities(entities: List[Dict[str, Any]], limit: int = _MAX_ENTITIES) -> str:
    """Compact 'name (type)' listing of the most relevant graph entities."""
    lines: List[str] = []
    for node in entities[:limit]:
        name = (node.get("name") or node.get("label") or "").strip()
        if not name:
            continue
        node_type = (node.get("type") or "Entity").strip()
        lines.append(f"- {name} ({node_type})")
    return "\n".join(lines) if lines else "(no entities extracted)"


class PersonaGenerator:
    """Generates project-grounded profiles for the three base personas."""

    def __init__(self, llm_client: Optional[LLMClient] = None) -> None:
        self.llm_client = llm_client or LLMClient()

    def generate(
        self,
        requirement: str,
        document_text: str,
        entities: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Return three personalized profiles aligned to the base roles."""
        base = get_base_personas()
        roles_block = "\n\n".join(
            f"Role: {p.role} ({p.display_name})\nStance: {p.system_prompt}"
            for p in base
        )
        user_message = (
            f"## Software project requirement\n{requirement.strip() or '(none)'}\n\n"
            f"## Domain entities (from the prior knowledge graph)\n"
            f"{_summarize_entities(entities)}\n\n"
            f"## Source text excerpt\n{document_text[:_MAX_TEXT_CHARS].strip()}\n\n"
            f"## Roles to personalize (keep each role's stance)\n{roles_block}\n\n"
            "Return JSON {\"profiles\": [one object per role above]}. Each object: "
            "role (exactly one of the role keys), name (a realistic person name), "
            "bio (2-3 sentences grounding them in this domain), persona (a concise "
            "project-specific behavioral description), goals (2-4 short goals)."
        )

        result = self.llm_client.chat_json(
            messages=[
                {"role": "system", "content": PROFILE_SYSTEM_PROMPT},
                {"role": "user", "content": user_message},
            ],
            temperature=0.4,
            json_schema=_profiles_schema(),
            schema_name="personas",
        )
        raw = result.get("profiles", []) if isinstance(result, dict) else []
        return self._merge_with_base(raw, base)

    @staticmethod
    def _merge_with_base(
        raw_profiles: List[Dict[str, Any]], base: List[BasePersona]
    ) -> List[Dict[str, Any]]:
        """Build exactly one profile per base role, overlaying LLM fields safely."""
        by_role: Dict[str, Dict[str, Any]] = {}
        for item in raw_profiles:
            if isinstance(item, dict) and isinstance(item.get("role"), str):
                by_role[item["role"].strip()] = item

        merged: List[Dict[str, Any]] = []
        for persona in base:
            overlay = by_role.get(persona.role, {})
            merged.append(
                {
                    "agent_id": persona.agent_id,
                    "role": persona.role,
                    "name": str(overlay.get("name") or persona.display_name).strip(),
                    "bio": str(overlay.get("bio") or "").strip(),
                    "persona": str(overlay.get("persona") or persona.system_prompt).strip(),
                    "goals": [
                        str(g).strip()
                        for g in (overlay.get("goals") or [])
                        if str(g).strip()
                    ],
                    "system_prompt": persona.system_prompt,
                    "preferred_actions": list(persona.preferred_actions),
                }
            )
        return merged


def generate_and_save_profiles(
    simulation_id: str,
    progress_callback: Optional[ProgressCallback] = None,
    llm_client: Optional[LLMClient] = None,
) -> List[Dict[str, Any]]:
    """Generate project-grounded profiles for a simulation and persist them.

    Sets generation_stage='generating_profiles', writes profiles.json, and marks
    profiles_generated=True. On error, marks the simulation failed and re-raises.
    """
    state = SimulationManager.get_simulation(simulation_id)
    if state is None:
        raise ValueError(f"Simulation not found: {simulation_id}")
    project = ProjectManager.get_project(state.project_id)
    if project is None:
        raise ValueError(f"Project not found: {state.project_id}")

    def _update(**fields: Any) -> None:
        with SimulationManager.sim_lock(simulation_id):
            current = SimulationManager.get_simulation(simulation_id)
            if current is None:
                return
            for key, value in fields.items():
                setattr(current, key, value)
            SimulationManager.save_simulation(current)

    _update(generation_stage="generating_profiles", profiles_generated=False)
    try:
        if progress_callback:
            progress_callback("Reading project knowledge graph...", 10)
        graph = ProjectManager.get_graph(project.project_id) or {}
        text = ProjectManager.get_extracted_text(project.project_id) or ""

        profiles = PersonaGenerator(llm_client=llm_client).generate(
            requirement=project.simulation_requirement or "",
            document_text=text,
            entities=graph.get("nodes", []),
        )

        if progress_callback:
            progress_callback("Saving personas...", 90)
        SimulationManager.save_profiles(simulation_id, profiles)
    except Exception as exc:
        _update(status=SimulationStatus.FAILED, generation_stage="failed", error=str(exc))
        raise

    _update(profiles_generated=True)
    if progress_callback:
        progress_callback("Personas ready.", 100)
    logger.info("Generated %d profiles for simulation %s", len(profiles), simulation_id)
    return profiles
