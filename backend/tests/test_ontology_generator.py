"""Tests for Ontology Generator and schema validation using Pytest and real environment configuration."""

import ast
from unittest.mock import MagicMock
import pytest

from app.services.ontology_generator import (
    OntologyGenerator,
    _to_pascal_case,
    _to_upper_snake_case,
)
from app.utils.ontology import (
    MAX_ONTOLOGY_ATTRIBUTES,
    MAX_ONTOLOGY_SOURCE_TARGETS,
    MAX_ONTOLOGY_TYPES,
    RESERVED_ONTOLOGY_ATTRIBUTE_NAMES,
    normalize_ontology_attribute,
    normalize_ontology_attributes,
    normalize_ontology_source_targets,
)


@pytest.fixture
def dummy_generator():
    """Fixture providing an OntologyGenerator with a dummy LLM client for offline unit checks."""
    return OntologyGenerator(llm_client=object())


@pytest.fixture
def live_generator():
    """Fixture providing a live OntologyGenerator connected to the actual configured LLM."""
    return OntologyGenerator()


@pytest.mark.parametrize(
    "input_name,expected_pascal",
    [
        ("user_story", "UserStory"),
        ("functional requirement", "FunctionalRequirement"),
        ("software-component", "SoftwareComponent"),
        ("", "Unknown"),
    ],
)
def test_to_pascal_case(input_name, expected_pascal):
    """Verify PascalCase conversion for entities."""
    assert _to_pascal_case(input_name) == expected_pascal


@pytest.mark.parametrize(
    "input_name,expected_snake",
    [
        ("objects_to", "OBJECTS_TO"),
        ("conflictsWith", "CONFLICTS_WITH"),
        ("depends on", "DEPENDS_ON"),
        ("1st_order", "REL_1ST_ORDER"),
        ("", "UNKNOWN"),
    ],
)
def test_to_upper_snake_case(input_name, expected_snake):
    """Verify UPPER_SNAKE_CASE conversion for edges."""
    assert _to_upper_snake_case(input_name) == expected_snake


@pytest.mark.parametrize("reserved_name", RESERVED_ONTOLOGY_ATTRIBUTE_NAMES)
def test_reserved_attribute_filtering(reserved_name):
    """Verify that each reserved internal name is rejected by attribute normalization."""
    assert normalize_ontology_attribute(reserved_name) is None


@pytest.mark.parametrize(
    "invalid_attr",
    [
        123,
        None,
        [],
        {},
        {"name": ""},
        {"name": "   "},
        {"not_name": "value"},
    ],
)
def test_normalize_ontology_attribute_invalid_inputs(invalid_attr):
    """Verify normalize_ontology_attribute safely rejects non-string/non-dict or empty name structures."""
    assert normalize_ontology_attribute(invalid_attr) is None


def test_normalize_ontology_attribute_dict_options():
    """Verify dict attribute customization with explicit type and description fallback."""
    custom_attr = {"name": "risk_level", "type": "keyword", "description": "Risk severity scale"}
    normalized = normalize_ontology_attribute(custom_attr)
    assert normalized == custom_attr

    no_desc_attr = {"name": "criticality"}
    normalized_default = normalize_ontology_attribute(no_desc_attr)
    assert normalized_default["description"] == "criticality"
    assert normalized_default["type"] == "text"


def test_normalize_ontology_attributes_deduplication_and_capping():
    """Verify attribute deduplication, limit capping, and fallback when non-list is passed."""
    duplicates = [
        {"name": "priority", "description": "Priority 1"},
        {"name": "Priority", "description": "Priority 2"},
        {"name": "PRIORITY", "description": "Priority 3"},
    ]
    deduped = normalize_ontology_attributes(duplicates)
    assert len(deduped) == 1
    assert deduped[0]["name"] == "priority"

    # Limit capping at MAX_ONTOLOGY_ATTRIBUTES
    many_attrs = [{"name": f"attr_{i}"} for i in range(MAX_ONTOLOGY_ATTRIBUTES + 5)]
    capped = normalize_ontology_attributes(many_attrs)
    assert len(capped) == MAX_ONTOLOGY_ATTRIBUTES

    # Non-list input fallback
    fallback = normalize_ontology_attributes("not-a-list")
    assert len(fallback) == 1
    assert fallback[0]["name"] == "details"


def test_normalize_ontology_source_targets():
    """Verify source_targets validation, deduplication, invalid skipping, and capping."""
    assert normalize_ontology_source_targets(None) == []

    raw_pairs = [
        {"source": "Stakeholder", "target": "Requirement"},
        {"source": "Stakeholder", "target": "Requirement"},  # Duplicate
        {"source": "", "target": "Requirement"},              # Invalid source
        {"source": "Stakeholder", "target": ""},              # Invalid target
        "invalid_non_dict_entry",                             # Invalid type
    ]
    normalized = normalize_ontology_source_targets(raw_pairs)
    assert len(normalized) == 1
    assert normalized[0] == {"source": "Stakeholder", "target": "Requirement"}

    # Limit capping
    many_pairs = [{"source": f"S_{i}", "target": f"T_{i}"} for i in range(MAX_ONTOLOGY_SOURCE_TARGETS + 5)]
    assert len(normalize_ontology_source_targets(many_pairs)) == MAX_ONTOLOGY_SOURCE_TARGETS


def test_schema_fallbacks_and_capping(dummy_generator):
    """Verify the 2 mandatory fallbacks (GeneralRequirement, SystemComponent) are anchored at the end and capped at 10."""
    raw_schema = {
        "entity_types": [{"name": f"entity_{i}"} for i in range(12)],
        "edge_types": [],
    }

    processed = dummy_generator._validate_and_process(raw_schema)
    names = [e["name"] for e in processed["entity_types"]]

    assert len(names) == MAX_ONTOLOGY_TYPES
    assert names[-2:] == ["GeneralRequirement", "SystemComponent"]


def test_edge_resolution_and_description_truncation(dummy_generator):
    """Verify edge types resolve fuzzy/cased entity references and truncate long descriptions."""
    long_desc = "X" * 150
    raw_schema = {
        "entity_types": [
            {"name": "FunctionalRequirement"},
            {"name": "SoftwareArchitect"},
        ],
        "edge_types": [
            {
                "name": "defines",
                "description": long_desc,
                "source_targets": [
                    {"source": "software_architect", "target": "functional requirement"},
                    {"source": "UnknownEntity", "target": "FunctionalRequirement"},
                ],
            }
        ],
    }
    processed = dummy_generator._validate_and_process(raw_schema)
    edges = processed["edge_types"]
    assert len(edges) == 1

    edge = edges[0]
    assert edge["name"] == "DEFINES"
    assert len(edge["description"]) <= 100
    assert edge["description"].endswith("...")

    # UnknownEntity is filtered out; valid fuzzy-matched pair is resolved
    assert len(edge["source_targets"]) == 1
    assert edge["source_targets"][0] == {"source": "SoftwareArchitect", "target": "FunctionalRequirement"}


def test_ontology_generator_document_text_as_list():
    """Verify generate handles document_text supplied as a List[str]."""
    mock_llm = MagicMock()
    mock_llm.chat_json.return_value = {
        "entity_types": [{"name": "SoftwareComponent"}],
        "edge_types": [],
    }
    generator = OntologyGenerator(llm_client=mock_llm)
    result = generator.generate(
        document_text=["Requirement chunk 1: telemetry", "Requirement chunk 2: flight controls"],
        simulation_requirement="Safety verification",
    )

    assert "entity_types" in result
    mock_llm.chat_json.assert_called_once()
    # Confirm the message sent to LLM concatenated the list
    prompt_sent = mock_llm.chat_json.call_args[1]["messages"][1]["content"]
    assert "Requirement chunk 1: telemetry" in prompt_sent
    assert "Requirement chunk 2: flight controls" in prompt_sent


def test_python_code_generation(dummy_generator):
    """Verify generated Python class definitions are syntactically valid with AST."""
    sample_schema = {
        "entity_types": [
            {
                "name": "FunctionalRequirement",
                "description": "A core software function.",
                "attributes": [{"name": "priority", "description": "Priority rating"}],
            },
            {
                "name": "GeneralRequirement",
                "description": "Cross-cutting requirement.",
                "attributes": [{"name": "category", "description": "Category"}],
            },
        ],
        "edge_types": [
            {
                "name": "DEPENDS_ON",
                "description": "Requirement depends on another.",
                "attributes": [{"name": "criticality", "description": "Criticality"}],
                "source_targets": [{"source": "FunctionalRequirement", "target": "GeneralRequirement"}],
            }
        ],
    }

    code = dummy_generator.generate_python_code(sample_schema)
    assert "class FunctionalRequirement(EntityModel):" in code
    assert "class GeneralRequirement(EntityModel):" in code
    assert "class DependsOn(EdgeModel):" in code
    assert "ENTITY_TYPES = {" in code

    # Validate AST syntax
    tree = ast.parse(code)
    assert tree is not None


def test_live_ontology_generation(live_generator):
    """Execute a real, live ontology generation call using the configured LLM."""
    result = live_generator.generate(
        document_text="The flight control software shall monitor pitch and roll angles every 50ms.",
        simulation_requirement="Analyze flight control stability and safety constraints.",
    )

    assert "entity_types" in result
    assert "edge_types" in result
    assert len(result["entity_types"]) <= MAX_ONTOLOGY_TYPES
    assert len(result["entity_types"]) > 0

    names = [e["name"] for e in result["entity_types"]]
    assert "GeneralRequirement" in names
    assert "SystemComponent" in names
    for name in names:
        assert name[0].isupper()  # PascalCase
