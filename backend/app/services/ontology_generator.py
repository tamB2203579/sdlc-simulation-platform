"""Ontology schema generation service for SDLC multi-agent simulation.

Analyzes product descriptions and requirements to generate structured
Entity Types and Edge Types definitions (Meta-Ontology Schema) compatible
with Zep Cloud Knowledge Graph.
"""

import logging
import re
from typing import Any, Dict, List, Optional

from app.utils.llm_client import LLMClient
from app.utils.ontology import (
    MAX_ONTOLOGY_TYPES,
    normalize_ontology_attributes,
    normalize_ontology_source_targets,
)

logger = logging.getLogger(__name__)


def _to_pascal_case(name: str) -> str:
    """Convert any free-form name or snake_case string to PascalCase."""
    parts = re.split(r"[^a-zA-Z0-9]+", name)
    words = []
    for part in parts:
        words.extend(re.sub(r"([a-z])([A-Z])", r"\1_\2", part).split("_"))
    result = "".join(word.capitalize() for word in words if word)
    return result if result else "Unknown"


def _to_upper_snake_case(name: str) -> str:
    """Convert free-form or camelCase names to UPPER_SNAKE_CASE."""
    separated = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name.strip())
    normalized = re.sub(r"[^a-zA-Z0-9]+", "_", separated).strip("_").upper()
    if not normalized:
        return "UNKNOWN"
    if normalized[0].isdigit():
        normalized = f"REL_{normalized}"
    return normalized


ONTOLOGY_SYSTEM_PROMPT = """You are an expert Knowledge Graph Ontology Designer specializing in NASA Software Engineering Requirements (NPR 7150.2 / NASA SWE-109). Your task is to analyze the provided project documentation, specifications, and simulation objectives, and design entity types and relationship types tailored for **NASA SWE-109 Software Requirements Specification (SRS) Multi-Agent Deliberation and Review Simulation**.

**IMPORTANT: You must output valid JSON format data only. Do not output markdown fences, commentary, or any other content.**

## Core Task Background

We are building an **Autonomous Multi-Agent NASA SWE-109 Requirements Deliberation & Engineering System**. In this system:
- Each agent roleplays a key multidisciplinary stakeholder defined by NASA NPR 7150.2 and standard systems engineering practices (e.g., Project Sponsor/Acquirer, Business Analyst, Software Architect, Safety Engineer, Security Specialist, Verification & Test Engineer, End-User/Operator).
- Agents actively review specifications across all 18 NASA Computer Software Configuration Item (CSCI) requirement domains, debate functional logic, interrogate timing and performance boundaries, challenge safety hazards and security vulnerabilities, negotiate resource budgets, define qualification provisions, and reach consensus.
- We simulate a formal NASA Requirements Review Board (e.g., System Requirements Review - SRR, Software Specification Review - SSR) to discover omissions, hazardous contradictions, interface mismatches, and unverified assumptions before architectural baselining.

Therefore, **entities must be real, concrete participants (speaking roles) or concrete requirement items/artifacts adhering to NASA SWE-109**:

**Valid entities include**:
- Specific stakeholder & reviewer roles capable of speaking, evaluating, and debating:
  - Acquirer & Project Governance (ProjectAcquirer, ProductOwner, ComplianceAuditor)
  - Requirements & Domain Specialists (BusinessAnalyst, DomainExpert)
  - Engineering & Technical Authorities (SoftwareArchitect, TechLead, SystemsEngineer)
  - Safety & Mission Assurance (SafetySpecialist, SMAOfficer)
  - Security & Cybersecurity Specialists (SecuritySpecialist)
  - Verification & Test Engineers (VerificationEngineer, QualityAssurance)
  - Operations & Human Factors (SystemOperator, EndUserRepresentative, HumanFactorsSpecialist)
- Concrete requirement items & technical artifacts adhering to NASA SWE-109:
  - Functional & Operational Requirements (FunctionalRequirement, OperationalStateMode)
  - Interface Requirements (ExternalInterface, InternalInterface, InternalDataRequirement)
  - Safety & Security Requirements (SafetyRequirement, SecurityRequirement)
  - Performance, Timing & Resource Constraints (PerformanceRequirement, ComputerResourceConstraint)
  - Design & Quality Constraints (DesignConstraint, QualityCharacteristic)
  - Human & Operational Requirements (PersonnelRequirement, TrainingRequirement)
  - Verification Provisions & Precedence (QualificationProvision, PrecedenceCriticality)

**Invalid entities include**:
- Abstract, vague concepts (e.g., "mission success", "software excellence", "system quality", "efficiency", "future vision")
- Transient emotional states or moods (e.g., "frustration", "satisfaction", "doubt", "excitement")
- Stances, opinions, or conversational replies as entities (e.g., "supporters", "opponents", "approval", "rejection", "objection", "speaking turn", "chat message" — **these must be represented as relationships/edges, NEVER as entity nodes!**)

## Output Format

Please output in JSON format with the following structure:

```json
{
    "entity_types": [
        {
            "name": "Entity type name (English, PascalCase)",
            "description": "Short description (English, max 100 characters)",
            "attributes": [
                {
                    "name": "Attribute name (English, snake_case)",
                    "type": "text",
                    "description": "Attribute description"
                }
            ],
            "examples": ["Example entity 1", "Example entity 2"]
        }
    ],
    "edge_types": [
        {
            "name": "Relationship type name (English, UPPER_SNAKE_CASE)",
            "description": "Short description (English, max 100 characters)",
            "source_targets": [
                {"source": "SourceEntityType", "target": "TargetEntityType"}
            ],
            "attributes": []
        }
    ],
    "analysis_summary": "Brief analytical summary of the requirements document and deliberation schema design"
}
```

## Design Guidelines (Strictly Enforced!)

### 1. Entity Types Design - Must Strictly Follow

**Quantity Requirement: Must output exactly 10 entity types**

**Hierarchical Structure (Specific Types + Fallback Types)**:

Your 10 entity types must contain the following hierarchy:

A. **Fallback Types (MUST BE included, placed in the last 2 positions of the list)**:
   - `Stakeholder`: Fallback for any human, participant, external reviewer, committee member, or agency representative in the NASA SDLC when they do not fit more specific stakeholder roles.
   - `SystemComponent`: Fallback for any Computer Software Configuration Item (CSCI), hardware subsystem, microservice, database, external interface, or ground equipment component.

B. **Specific Types (8 types, designed based on the input text and NASA SWE-109 context)**:
   - Identify pivotal debating roles and primary requirement artifacts directly from the project materials.
   - For safety-critical or flight software: emphasize `SafetySpecialist`, `SafetyRequirement`, `OperationalStateMode`, `VerificationEngineer`.
   - For mission ground systems or enterprise data platforms: emphasize `BusinessAnalyst`, `FunctionalRequirement`, `SecurityRequirement`, `ExternalInterface`.
   - For real-time embedded or distributed systems: emphasize `SoftwareArchitect`, `PerformanceRequirement`, `ComputerResourceConstraint`, `DesignConstraint`.

**Why fallback types are needed**:
- In real-world software documentation, peripheral actors appear (e.g., "independent review team", "center director", "third-party vendor", "occasional operator"). Without a dedicated type, they must be safely classified as `Stakeholder`.
- Similarly, miscellaneous hardware sensors, legacy telemetry buses, or auxiliary scripts must be classified as `SystemComponent`.

**Design principles for specific types**:
- Extract high-frequency, pivotal roles and core NASA SWE-109 requirement categories from the input materials.
- Each specific type must have clear, distinct semantic boundaries with zero overlap.
- The `description` field must explicitly clarify how this type differs from the fallback types (`Stakeholder` or `SystemComponent`).

### 2. Relationship Types Design (Edge Types)

- Quantity: 6 to 10 relationship types.
- Must reflect real-world dynamics of NASA SWE-109 requirements review, debate, verification, and traceability:
  - **Deliberation & Review Actions**:
    - `PROPOSES`: A role submits a requirement, operational mode, or interface specification.
    - `OBJECTS_TO`: A role rejects, dissents, or raises technical objections citing hazard analysis, performance bottlenecks, or feasibility limits (with rationale).
    - `APPROVES`: A role formally signs off, baseline-endorses, or accepts a requirement into the specification.
    - `CHALLENGES`: A role interrogates assumptions, edge cases, timing margins, human error risks, or testability.
    - `AMENDS`: A role suggests a revised specification, compromise, or mitigation to resolve an impasse.
  - **NASA Traceability & Verification Relationships**:
    - `QUALIFIES`: A QualificationProvision verifies a requirement (specifying Test, Demonstration, Analysis, or Inspection).
    - `CONFLICTS_WITH`: Two requirements contradict each other or compete for incompatible system resources or safety margins.
    - `CONSTRAINS`: A safety constraint, security policy, or physical resource limit restricts a functional requirement.
    - `DEPENDS_ON`: A requirement or CSCI relies on another requirement or interface to operate.
    - `MITIGATES`: A software requirement controls, neutralizes, or eliminates an identified hazard or risk.
- Ensure all `source_targets` pairs reference defined `entity_types` (or base `Entity`).

### 3. Attribute Design

- 1 to 3 key attributes per entity type.
- **Notice**: Attribute names MUST NEVER use `name`, `uuid`, `group_id`, `graph_id`, `name_embedding`, `summary`, or `created_at` (these are system reserved words in Zep Cloud).
- Recommended attribute names: `role_title`, `priority`, `criticality_level`, `qualification_method`, `timing_constraint`, `hazard_id`, `rationale`, `csci_identifier`.

## Entity Types Reference

**Stakeholder Roles (Specific)**:
- ProjectAcquirer: Defines high-level mission goals, funding boundaries, and operational concepts.
- BusinessAnalyst: Elicits detailed functional flows, use cases, and bidirectional requirements traceability.
- SoftwareArchitect: Evaluates CSCI architecture, timing budgets, resource utilization, and interface designs.
- SafetySpecialist: Identifies software-contributed hazards, failure modes, and safety-critical constraints.
- SecuritySpecialist: Specifies cryptographic standards, access controls, vulnerability mitigations, and audit logging.
- VerificationEngineer: Formulates qualification provisions (Test, Demonstration, Analysis, Inspection) and testability criteria.
- SystemOperator: Represents flight crew or ground operators, evaluating usability, workload, and human error prevention.
- DomainExpert: Provides deep specialized scientific, aerospace, or business domain rules.

**Stakeholder Roles (Fallback)**:
- Stakeholder: Any human, role, or committee participant not fitting the specific roles above.

**Requirements & Technical Artifacts (NASA SWE-109 Specific)**:
- FunctionalRequirement: Specifies core actions, input validity checks, operational sequences, and error recovery.
- OperationalStateMode: Defines operational states (e.g., Idle, Ready, Active, Degraded, Emergency, Testing, Backup).
- ExternalInterface: Specifies hardware, software, or communications interface inputs, outputs, formats, and protocols.
- SafetyRequirement: Specifies mandatory mitigations and controls for system and software hazards.
- SecurityRequirement: Specifies protection against unauthorized access, data integrity checks, and privacy rules.
- PerformanceRequirement: Defines measurable throughput, latency bounds, timing constraints, and peak capacity.
- ComputerResourceConstraint: Specifies processor utilization, memory capacity, storage limits, and network bandwidth.
- DesignConstraint: Imposes mandatory architectural standards, implementation limits, or programming language rules.
- PersonnelRequirement: Defines user skill levels, responsibilities, ergonomics, and human error mitigation.
- QualificationProvision: Specifies the mandatory verification method (Test, Demo, Analysis, Inspection) for a requirement.

**Requirements & Technical Artifacts (Fallback)**:
- SystemComponent: Any CSCI, hardware device, subsystem, database, external service, or infrastructure component.

## Relationship Types Reference

- PROPOSES: A stakeholder proposes a functional requirement, operational mode, or interface specification.
- OBJECTS_TO: A stakeholder rejects or raises technical objections against a proposal with justifications.
- APPROVES: A stakeholder agrees with, endorses, and baselines a requirement into the specification.
- CHALLENGES: A stakeholder questions assumptions, edge cases, timing margins, or testability feasibility.
- AMENDS: A stakeholder proposes an improved formulation, compromise, or refinement for a requirement.
- CONFLICTS_WITH: Two requirements contradict, collide, or compete for mutually exclusive system resources.
- CONSTRAINS: A safety, security, resource, or design constraint restricts a functional requirement.
- DEPENDS_ON: A requirement or CSCI relies on another requirement or interface to function correctly.
- QUALIFIES: A qualification provision (Test, Demo, Analysis, Inspection) verifies a requirement.
- MITIGATES: A software requirement neutralizes or controls a recognized safety hazard or security risk.
"""


class OntologyGenerator:
    """Ontology schema generator for SDLC domain modeling."""

    def __init__(self, llm_client: Optional[LLMClient] = None):
        self.llm_client = llm_client or LLMClient()

    def generate(
        self,
        document_text: str | List[str],
        simulation_requirement: Optional[str] = None,
        additional_context: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Generate an SDLC ontology schema definition (entity_types and edge_types).

        Args:
            document_text: Raw text or list of texts of the requirements/project background.
            simulation_requirement: Specific simulation or SDLC objectives.
            additional_context: Optional additional domain notes.

        Returns:
            Dictionary containing 'entity_types', 'edge_types', and 'analysis_summary'.
        """
        user_message = self._build_user_message(
            document_text=document_text,
            simulation_requirement=simulation_requirement,
            additional_context=additional_context,
        )

        messages = [
            {"role": "system", "content": ONTOLOGY_SYSTEM_PROMPT},
            {"role": "user", "content": user_message},
        ]

        logger.info("Calling LLM to generate SDLC ontology schema...")
        result = self.llm_client.chat_json(
            messages=messages,
            temperature=0.3,
            max_tokens=None,
        )

        validated_result = self._validate_and_process(result)
        return validated_result

    def _build_user_message(
        self,
        document_text: str | List[str],
        simulation_requirement: Optional[str],
        additional_context: Optional[str],
    ) -> str:
        """Construct the prompt payload."""
        sections = []

        if simulation_requirement:
            sections.append(f"## SDLC Simulation Objectives\n{simulation_requirement.strip()}")

        if isinstance(document_text, list):
            doc_str = "\n\n---\n\n".join([t.strip() for t in document_text if isinstance(t, str) and t.strip()])
        else:
            doc_str = str(document_text).strip()

        sections.append(f"## Project Specifications & Documentation\n{doc_str}")

        if additional_context:
            sections.append(f"## Additional Context\n{additional_context.strip()}")

        sections.append(
            "Please design the SDLC domain ontology schema based on the above materials.\n"
            "Remember:\n"
            "1. Output exactly 10 entity types.\n"
            "2. The last 2 entity types must be `Stakeholder` and `SystemComponent` as fallbacks.\n"
            "3. Entity names must be PascalCase. Edge names must be UPPER_SNAKE_CASE.\n"
            "4. Do not use reserved attribute names (name, uuid, group_id, graph_id, etc.)."
        )

        return "\n\n".join(sections)

    def _validate_and_process(self, result: Dict[str, Any]) -> Dict[str, Any]:
        """Validate, normalize, and enforce Zep Cloud schema constraints."""
        if not isinstance(result, dict):
            raise ValueError("Ontology result must be a JSON object")

        raw_entities = result.get("entity_types", [])
        raw_edges = result.get("edge_types", [])
        if not isinstance(raw_entities, list):
            raw_entities = []
        if not isinstance(raw_edges, list):
            raw_edges = []
        if not isinstance(result.get("analysis_summary"), str):
            result["analysis_summary"] = ""

        # 1. Process entity types
        entity_name_map: Dict[str, str] = {}
        processed_entities: List[Dict[str, Any]] = []
        seen_entity_names = set()

        for raw_entity in raw_entities:
            if isinstance(raw_entity, str):
                entity = {"name": raw_entity}
            elif isinstance(raw_entity, dict):
                entity = dict(raw_entity)
            else:
                continue

            original_name = entity.get("name")
            if not isinstance(original_name, str) or not original_name.strip():
                continue

            normalized_name = _to_pascal_case(original_name)
            if normalized_name == "Unknown":
                continue

            if normalized_name in seen_entity_names:
                entity_name_map[original_name] = normalized_name
                continue

            entity["name"] = normalized_name
            entity["attributes"] = normalize_ontology_attributes(entity.get("attributes", []))
            if not isinstance(entity.get("examples"), list):
                entity["examples"] = []

            desc = entity.get("description")
            if not isinstance(desc, str) or not desc:
                desc = f"Represents {normalized_name} in the SDLC system."
            entity["description"] = desc[:97] + "..." if len(desc) > 100 else desc

            seen_entity_names.add(normalized_name)
            processed_entities.append(entity)
            entity_name_map[original_name] = normalized_name
            entity_name_map[original_name.lower()] = normalized_name
            entity_name_map[normalized_name] = normalized_name

        result["entity_types"] = processed_entities

        # 2. Enforce SDLC fallback types (Stakeholder and SystemComponent)
        stakeholder_fallback = {
            "name": "Stakeholder",
            "description": "Any human, team, or organization role participating in the SDLC.",
            "attributes": [
                {"name": "role_title", "type": "text", "description": "Title or designation of the stakeholder"},
                {"name": "priority", "type": "text", "description": "Priority or influence level"}
            ],
            "examples": ["Business Sponsor", "External Auditor"]
        }

        system_component_fallback = {
            "name": "SystemComponent",
            "description": "Any software service, module, or technical unit not fitting other specific types.",
            "attributes": [
                {"name": "component_type", "type": "text", "description": "Architecture category of component"},
                {"name": "tech_stack", "type": "text", "description": "Technologies or protocols used"}
            ],
            "examples": ["NotificationWorker", "CacheLayer"]
        }

        existing_names = {e["name"] for e in result["entity_types"]}
        fallbacks_to_add = []
        if "Stakeholder" not in existing_names:
            fallbacks_to_add.append(stakeholder_fallback)
        if "SystemComponent" not in existing_names:
            fallbacks_to_add.append(system_component_fallback)

        if fallbacks_to_add:
            current_count = len(result["entity_types"])
            needed_slots = len(fallbacks_to_add)
            if current_count + needed_slots > MAX_ONTOLOGY_TYPES:
                to_remove = current_count + needed_slots - MAX_ONTOLOGY_TYPES
                result["entity_types"] = result["entity_types"][:-to_remove]
            result["entity_types"].extend(fallbacks_to_add)

        result["entity_types"] = result["entity_types"][:MAX_ONTOLOGY_TYPES]

        # 3. Process edge types
        valid_entity_names = {e["name"] for e in result["entity_types"]}
        for name in valid_entity_names:
            entity_name_map[name] = name
            entity_name_map[name.lower()] = name

        def resolve_entity_name(value: str) -> Optional[str]:
            stripped = value.strip()
            if stripped == "Entity":
                return stripped
            if stripped in valid_entity_names:
                return stripped
            mapped = entity_name_map.get(stripped) or entity_name_map.get(stripped.lower())
            if mapped in valid_entity_names:
                return mapped
            pascal = _to_pascal_case(stripped)
            return pascal if pascal in valid_entity_names else None

        processed_edges: List[Dict[str, Any]] = []
        seen_edge_names = set()

        for raw_edge in raw_edges:
            if not isinstance(raw_edge, dict):
                continue

            original_name = raw_edge.get("name")
            if not isinstance(original_name, str) or not original_name.strip():
                continue

            normalized_name = _to_upper_snake_case(original_name)
            if normalized_name == "UNKNOWN" or normalized_name in seen_edge_names:
                continue

            edge = dict(raw_edge)
            edge["name"] = normalized_name

            normalized_targets = []
            for pair in normalize_ontology_source_targets(edge.get("source_targets", []), limit=None):
                src = resolve_entity_name(pair["source"])
                tgt = resolve_entity_name(pair["target"])
                if src and tgt:
                    normalized_targets.append({"source": src, "target": tgt})

            edge["source_targets"] = normalize_ontology_source_targets(normalized_targets)
            edge["attributes"] = normalize_ontology_attributes(edge.get("attributes", []))

            desc = edge.get("description")
            if not isinstance(desc, str) or not desc:
                desc = f"A {normalized_name} relationship in the SDLC model."
            edge["description"] = desc[:97] + "..." if len(desc) > 100 else desc

            seen_edge_names.add(normalized_name)
            processed_edges.append(edge)
            if len(processed_edges) == MAX_ONTOLOGY_TYPES:
                break

        result["edge_types"] = processed_edges
        return result

    def generate_python_code(self, ontology: Dict[str, Any]) -> str:
        """Convert the ontology schema dictionary into Zep Cloud Python class definitions."""
        code_lines = [
            '"""',
            'SDLC Domain Ontology Schema Definitions',
            'Generated by Agora SDLC Simulation Engine for Zep Cloud Knowledge Graph',
            '"""',
            '',
            'from pydantic import Field',
            'from zep_cloud.external_clients.ontology import EntityModel, EntityText, EdgeModel',
            '',
            '',
            '# ============== ENTITY TYPE DEFINITIONS ==============',
            '',
        ]

        for entity in ontology.get("entity_types", []):
            name = entity["name"]
            desc = entity.get("description", f"A {name} entity.")
            code_lines.append(f'class {name}(EntityModel):')
            code_lines.append(f'    """{desc}"""')

            attrs = entity.get("attributes", [])
            if attrs:
                for attr in attrs:
                    attr_name = attr["name"]
                    attr_desc = attr.get("description", attr_name)
                    code_lines.append(f'    {attr_name}: EntityText = Field(')
                    code_lines.append(f'        description="{attr_desc}",')
                    code_lines.append('        default=None')
                    code_lines.append('    )')
            else:
                code_lines.append('    pass')

            code_lines.append('')
            code_lines.append('')

        code_lines.append('# ============== RELATIONSHIP TYPE DEFINITIONS ==============')
        code_lines.append('')

        for edge in ontology.get("edge_types", []):
            name = edge["name"]
            class_name = "".join(word.capitalize() for word in name.split("_"))
            desc = edge.get("description", f"A {name} relationship.")

            code_lines.append(f'class {class_name}(EdgeModel):')
            code_lines.append(f'    """{desc}"""')

            attrs = edge.get("attributes", [])
            if attrs:
                for attr in attrs:
                    attr_name = attr["name"]
                    attr_desc = attr.get("description", attr_name)
                    code_lines.append(f'    {attr_name}: EntityText = Field(')
                    code_lines.append(f'        description="{attr_desc}",')
                    code_lines.append('        default=None')
                    code_lines.append('    )')
            else:
                code_lines.append('    pass')

            code_lines.append('')
            code_lines.append('')

        code_lines.append('# ============== ZEP GRAPH CONFIGURATION ==============')
        code_lines.append('')
        code_lines.append('ENTITY_TYPES = {')
        for entity in ontology.get("entity_types", []):
            name = entity["name"]
            code_lines.append(f'    "{name}": {name},')
        code_lines.append('}')
        code_lines.append('')

        code_lines.append('EDGE_TYPES = {')
        for edge in ontology.get("edge_types", []):
            name = edge["name"]
            class_name = "".join(word.capitalize() for word in name.split("_"))
            code_lines.append(f'    "{name}": {class_name},')
        code_lines.append('}')
        code_lines.append('')

        code_lines.append('EDGE_SOURCE_TARGETS = {')
        for edge in ontology.get("edge_types", []):
            name = edge["name"]
            source_targets = edge.get("source_targets", [])
            if source_targets:
                st_list = ", ".join([
                    f'{{"source": "{st.get("source", "Entity")}", "target": "{st.get("target", "Entity")}"}}'
                    for st in source_targets
                ])
                code_lines.append(f'    "{name}": [{st_list}],')
        code_lines.append('}')

        return "\n".join(code_lines)
