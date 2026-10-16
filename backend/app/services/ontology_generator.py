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


ONTOLOGY_SYSTEM_PROMPT = """You are an expert Knowledge Graph Ontology Designer. Your task is to analyze the given text content and simulation requirements to design entity types and relationship types suited for **Software Requirements Engineering & SDLC Simulation**.

**IMPORTANT: You must output valid JSON format data only. Do not output any other content.**

## Core Task Background

We are building a **Software Requirements Engineering & Multi-Agent Deliberation Simulation Platform (Agora)**. In this system:
- The Knowledge Graph serves as the **living software specification and domain architecture (Shared Living Memory)**.
- Entities represent **concrete software requirements, business rules, domain data structures, system interfaces, operational states, and quality constraints**.
- Software Reviewers (Product Owner, Business Analyst, System Architect, Safety & Security Specialist, QA Engineer) act as **external review board agents** who query, evaluate, and deliberate upon this graph. They are **NOT** entity nodes in this requirements graph.

Therefore, **entities must be concrete software artifacts, domain specifications, or system constraints**:

**Can be**:
- Concrete functional requirements (e.g., authentication, payment checkout, telemetry processing)
- Business rules & domain logic (e.g., refund policies, transaction limits, threshold trip rules)
- Core domain data entities (e.g., UserAccount, TransactionRecord, TelemetryPacket)
- External interfaces & integration points (e.g., PaymentGatewayAPI, GPSSensor, ThirdPartyWebhook)
- Security constraints & compliance mandates (e.g., TLS13Encryption, RBACPolicy, AuditLogStandard)
- Performance constraints & SLA targets (e.g., SubSecondLatency, PeakThroughputLimit)
- Operational state modes (e.g., InitializingState, ActiveProcessingMode, DegradedSafeMode)
- Acceptance criteria & verification gates (e.g., LoadTestThreshold, RegressionPassCriteria)
- Fallback categories: `GeneralRequirement`, `SystemComponent`

**Cannot be**:
- Human stakeholders, user roles, or reviewer agent personas (e.g., "ProductOwner", "BusinessAnalyst", "Developer", "Tester", "EndUser" — *human roles are external agents or personas, never graph nodes!*)
- Abstract slogans or vague concepts (e.g., "mission success", "innovation", "system excellence", "future vision")
- Transient human feelings or emotional states (e.g., "user excitement", "team frustration")
- Conversational chat turns, votes, or deliberation actions as nodes (e.g., "Like", "Dislike", "ReviewComment", "Vote" — *review actions belong in discussion logs and graph edges, NEVER as entity nodes!*)

## Output Format

Please output JSON format containing the following structure:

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
    "analysis_summary": "Brief analytical summary of the requirements and ontology design"
}
```

## Design Guidelines (Extremely Important!)

### 1. Entity Types Design - Strictly Followed

**Quantity requirement: Exactly 10 entity types**

**Hierarchy requirement (Must include both specific types and fallback types)**:

Your 10 entity types must contain the following hierarchy:

A. **Fallback Types (Must be included, placed as the last 2 items in the list)**:
   - `GeneralRequirement`: Fallback type for any general, cross-cutting, architectural, or unclassified software requirement. When a requirement does not fit other specific categories, classify it here.
   - `SystemComponent`: Fallback type for any physical hardware module, third-party software package, database engine, or infrastructure runtime component. When a system element does not fit other specific component categories, classify it here.

B. **Specific Types (8 types, designed based on the document content)**:
   - Design specific entity types tailored to the primary functional, technical, and regulatory themes identified in the input text.
   - For example: if the text involves aerospace/mission-critical systems, you may have `FunctionalRequirement`, `OperationalStateMode`, `SafetyConstraint`, `TelemetryData`.
   - For example: if the text involves enterprise fintech, you may have `FunctionalRequirement`, `BusinessRule`, `DataEntity`, `ExternalInterface`, `SecurityConstraint`, `PerformanceConstraint`, `AcceptanceCriteria`.

**Why fallback types are needed**:
- Requirements documents often describe broad expectations, ancillary tools, or miscellaneous technical items.
- If an item does not match any specialized requirement or interface type, it should be categorized under `GeneralRequirement`.
- Similarly, physical servers, peripheral chips, or auxiliary databases should be categorized under `SystemComponent`.

**Design principles for specific types**:
- Extract high-frequency, safety-critical, or architectural core concepts from the text.
- Ensure clear semantic boundaries between each specific type to prevent overlap.
- The `description` must clearly articulate how this specific type differs from fallback types.

### 2. Relationship Types Design

- Quantity: 6 to 10 relationship types.
- Relationships should reflect concrete technical dependencies, logical constraints, and traceability links between software engineering entities.
- Ensure the `source_targets` of relationships comprehensively cover your defined entity types.

### 3. Attribute Design

- 1 to 3 key attributes per entity type.
- **Notice**: Attribute names MUST NOT use `name`, `uuid`, `group_id`, `graph_id`, `created_at`, `summary`, or `name_embedding` (these are system reserved words in Zep Cloud).
- Recommended attributes: `priority`, `complexity`, `rule_statement`, `data_classification`, `protocol`, `metric_target`, `verification_method`, `entry_condition`, `category`, `description`.

## Entity Types Reference

**Requirements & Logic (Specific)**:
- `FunctionalRequirement`: Specific software capability, user action, service function, or algorithm.
- `BusinessRule`: Operating rule, policy, formula, domain constraint, or validation logic.
- `DataEntity`: Core conceptual data model, persistent record, or telemetry packet.
- `ExternalInterface`: External API endpoint, hardware bus, communication protocol, or third-party service.
- `SecurityConstraint`: Mandatory cybersecurity control, cryptographic standard, privacy rule, or authentication mandate.
- `PerformanceConstraint`: Non-functional metric threshold, latency limit, throughput benchmark, or hardware capacity boundary.
- `OperationalStateMode`: System lifecycle state, operational mode, or runtime error/degraded state.
- `AcceptanceCriteria`: Verifiable condition, quality gate, or pass/fail criterion required for sign-off.

**Fallback Types (General)**:
- `GeneralRequirement`: Any cross-cutting, high-level, or unclassified software requirement.
- `SystemComponent`: Any hardware device, auxiliary microservice, database engine, or infrastructure module.

## Relationship Types Reference

- `DEPENDS_ON`: A requirement or component relies on another requirement or data entity to function.
- `CONFLICTS_WITH`: Two requirements contradict each other, collide in logic, or compete for mutually exclusive resources.
- `CONSTRAINS`: A security policy, performance constraint, or business rule restricts/bounds a functional requirement.
- `QUALIFIES`: An AcceptanceCriteria verifies, measures, or inspects a requirement.
- `TRIGGERS`: A functional requirement initiates an action or transitions into an operational state mode.
- `APPLIES_TO`: A BusinessRule or SecurityConstraint directly governs or validates a DataEntity.
- `INTERFACES_WITH`: A FunctionalRequirement or SystemComponent interacts with an ExternalInterface.
- `MITIGATES`: A security constraint or requirement neutralizes or minimizes an identified threat/hazard.
- `TRANSITIONS_TO`: An OperationalStateMode switches to another state under specified trigger conditions.
- `DERIVED_FROM`: A detailed requirement is decomposed or elaborated from a higher-level general requirement.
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
            "1. Output exactly 10 entity types (8 specific types + 2 fallback types: GeneralRequirement, SystemComponent).\n"
            "2. Entity names must be PascalCase. Edge names must be UPPER_SNAKE_CASE.\n"
            "3. Do not use reserved attribute names (name, uuid, group_id, graph_id, etc.)."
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

        # 2. Fallback entity types definition
        general_requirement_fallback = {
            "name": "GeneralRequirement",
            "description": "Fallback for any cross-cutting, high-level, or unclassified software requirement.",
            "attributes": [
                {"name": "category", "type": "text", "description": "Category or domain of the requirement"},
                {"name": "priority", "type": "text", "description": "Priority or importance level"},
            ],
            "examples": ["SystemMaintainability", "UserAccessibilityStandard"],
        }

        system_component_fallback = {
            "name": "SystemComponent",
            "description": "Fallback for any hardware device, auxiliary microservice, database engine, or infrastructure module.",
            "attributes": [
                {"name": "component_type", "type": "text", "description": "Architecture category of component"},
                {"name": "tech_stack", "type": "text", "description": "Technologies or protocols used"},
            ],
            "examples": ["NotificationWorker", "RedisCacheCluster"],
        }

        # Check whether fallback types already exist in the entities
        entity_names = {e["name"] for e in result["entity_types"]}
        has_general_requirement = "GeneralRequirement" in entity_names
        has_system_component = "SystemComponent" in entity_names

        # Fallback types that need to be appended
        fallbacks_to_add = []
        if not has_general_requirement:
            fallbacks_to_add.append(general_requirement_fallback)
        if not has_system_component:
            fallbacks_to_add.append(system_component_fallback)

        if fallbacks_to_add:
            current_count = len(result["entity_types"])
            needed_slots = len(fallbacks_to_add)

            # If adding fallbacks exceeds MAX_ONTOLOGY_TYPES, remove from the end to keep high-priority specific types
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
