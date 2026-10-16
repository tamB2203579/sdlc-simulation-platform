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


ONTOLOGY_SYSTEM_PROMPT = """You are an expert Knowledge Graph Ontology Designer for **Software Requirements Engineering & SDLC Simulation**. Your task is to analyze the given project specification and simulation requirements to design entity types and relationship types that accurately model both the **software architecture** and the **target business domain**.

**IMPORTANT: You must output valid JSON format data only. Do not output any other content.**

## Core Task Background

We are building a **Software Requirements Engineering & Multi-Agent Deliberation Simulation Platform (Agora)**. In this system:
- The Knowledge Graph serves as the **living software specification and domain ecosystem (Shared Living Memory)**.
- Entities represent **concrete domain actors/stakeholders, system modules/services, functional capabilities/workflows, domain resources/data entities, business rules/constraints, and external integrations** that interact within the software ecosystem.
- High graph connectivity is essential: every requirement, capability, domain entity, rule, and external integration should connect to the **domain actors** who interact with them and the **system components** that implement or govern them.

Therefore, **entities must be concrete actors, system modules, capabilities, rules, or domain resources grounded in the text**:

**Can be**:
- Domain actors, end-user roles, operator personas, & business stakeholders defined in the domain.
- Core platforms, applications, backend services, & system modules.
- Concrete functional capabilities, features, & operational workflows.
- Core domain entities, business records, physical/digital assets, & managed resources.
- External systems, third-party providers, APIs, & integration interfaces.
- Business rules, governance policies, security requirements, & operational constraints.
- Mandatory fallback categories: `GeneralRequirement`, `SystemComponent`

**Cannot be**:
- Abstract slogans or vague marketing concepts (e.g., "mission success", "innovation", "system excellence", "convenience")
- Transient human feelings or emotional states (e.g., "user excitement", "team frustration")
- Conversational chat turns, votes, or deliberation actions as schema nodes (e.g., "Like", "Dislike", "ReviewComment", "Vote")

## Output Format

Please output JSON format containing the following structure:

```json
{
    "entity_types": [
        {
            "name": "EntityTypeName (English, PascalCase)",
            "description": "Short description (English, max 100 characters)",
            "attributes": [
                {
                    "name": "attribute_name (English, snake_case)",
                    "type": "text",
                    "description": "Attribute description"
                }
            ],
            "examples": ["Concrete example 1 from text", "Concrete example 2 from text"]
        }
    ],
    "edge_types": [
        {
            "name": "RELATIONSHIP_NAME (English, UPPER_SNAKE_CASE)",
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
   - `SystemComponent`: Fallback type for any application platform, hardware module, third-party software package, database engine, or infrastructure runtime component. When a system element does not fit other specific component categories, classify it here.

B. **Specific Types (8 types, dynamically tailored to the input document)**:
   - Derive 8 specific entity types directly from the actual **actors, capabilities, domain objects, rules, and integrations** that appear in the input text.
   - Ensure balanced structural coverage across the domain ecosystem:
     1. *Actors & Stakeholders* (e.g., `UserRole`, `Stakeholder`, `Administrator`, `Operator`, or domain-specific actor roles grounded in the document).
     2. *Capabilities & Workflows* (e.g., `FunctionalRequirement`, `FeatureCapability`, `WorkflowProcess`, `UserStory`).
     3. *Domain Data & Resources* (e.g., `DataEntity`, `DomainResource`, `TransactionRecord`, `ManagedAsset`).
     4. *Rules & Integrations* (e.g., `BusinessRule`, `SecurityConstraint`, `PerformanceConstraint`, `ExternalInterface`, `ExternalService`).
   - Ensure every specific type is directly grounded in the document text with real instances (avoid inventing categories that have zero instances in the text).

### 2. Relationship Types Design (Critical for Connected Graph Topology!)

- Quantity: 6 to 10 relationship types.
- **Avoid isolated subgraphs**: Design relationships that link **Actors ↔ Capabilities/Workflows ↔ System Modules ↔ Domain Data/Resources ↔ Rules/Constraints ↔ External Integrations** into a single cohesive network!
- Prefer active, general-purpose relationships grounded in the text (e.g., `USES`, `MANAGES`, `PROVIDES`, `PROCESSES`, `DEPENDS_ON`, `GOVERNS`, `CONSTRAINS`, `INTEGRATES_WITH`, `TRIGGERS`, `VALIDATES`, `STORES`, `SUPPORTS`).
- For each relationship type, include **multiple valid `source_targets` pairs** so edges can connect across different entity types (e.g., an edge like `PROVIDES` or `SUPPORTS` can connect `SystemComponent -> FunctionalRequirement`, `SystemComponent -> DataEntity`, and `FunctionalRequirement -> DataEntity`).

### 3. Attribute Design

- 1 to 3 key attributes per entity type.
- **Notice**: Attribute names MUST NOT use `name`, `uuid`, `group_id`, `graph_id`, `created_at`, `summary`, or `name_embedding` (these are system reserved words in Zep Cloud).
- Recommended general attributes: `role`, `priority`, `status`, `complexity`, `rule_statement`, `data_classification`, `protocol`, `category`, `description`.

## Entity Types Reference (Adapt to the Target Domain)

**Domain & SDLC Archetypes (Specific)**:
- *Actors & Roles*: `UserRole`, `Stakeholder`, `Administrator`, `Operator`, `ServiceConsumer` (or concrete actor types from the domain)
- *Requirements & Capabilities*: `FunctionalRequirement`, `WorkflowProcess`, `FeatureCapability`, `BusinessRule`, `SecurityConstraint`, `PerformanceConstraint`
- *Data & Domain Resources*: `DataEntity`, `DomainResource`, `RecordEntity`, `ManagedAsset`
- *Integrations & Interfaces*: `ExternalInterface`, `ExternalService`, `ApiEndpoint`, `NotificationChannel`

**Fallback Types (General - Mandatory)**:
- `GeneralRequirement`: Any cross-cutting, high-level, or unclassified software requirement.
- `SystemComponent`: Any core platform, application module, microservice, database, or infrastructure component.

## Relationship Types Reference

- `PROVIDES` / `IMPLEMENTS`: A platform or system component provides or implements a functional requirement, capability, or interface.
- `USES` / `INTERACTS_WITH`: A domain actor or system uses a feature, platform, interface, or service.
- `MANAGES` / `PROCESSES`: An actor, workflow, or module manages, creates, or processes a domain resource, record, or data entity.
- `DEPENDS_ON` / `REQUIRES`: A requirement, workflow, or component relies on another requirement, interface, or data entity.
- `SUPPORTS`: A platform, component, or requirement supports a domain workflow, policy, or resource.
- `INTEGRATES_WITH` / `CONNECTS_TO`: A requirement or component integrates with an external service, API, or interface.
- `CONSTRAINS` / `GOVERNS`: A business rule, policy, or security constraint governs a requirement, workflow, or data entity.
- `TRIGGERS` / `DELIVERS`: A workflow or service triggers an action or delivers notifications, events, or data payloads.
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
