"""Tests for the type checks on the editable part of a simulation config."""

import pytest

from app.models.simulation_config_model import config_type_error


def _config():
    return {
        "round_config": {"recommended_rounds": 10, "complexity": "low", "reasoning": ""},
        "event_config": {
            "hot_topics": ["Booking"],
            "narrative_direction": "",
            "initial_posts": [{"post_id": "seed_1", "content": "Need X", "poster_type": "Customer", "poster_agent_id": 0}],
        },
    }


def test_a_valid_config_has_no_error():
    assert config_type_error(_config()) is None


def test_optional_text_fields_may_be_left_out():
    config = _config()
    del config["round_config"]["complexity"]
    del config["round_config"]["reasoning"]
    del config["event_config"]["narrative_direction"]

    assert config_type_error(config) is None


def test_topics_and_posts_may_be_empty():
    config = _config()
    config["event_config"]["hot_topics"] = []
    config["event_config"]["initial_posts"] = []

    assert config_type_error(config) is None


@pytest.mark.parametrize(
    "section, field, value, message",
    [
        ("round_config", "recommended_rounds", "10", "recommended_rounds"),
        ("round_config", "recommended_rounds", True, "recommended_rounds"),
        ("round_config", "recommended_rounds", 10.5, "recommended_rounds"),
        ("round_config", "recommended_rounds", None, "recommended_rounds"),
        ("round_config", "complexity", 3, "complexity"),
        ("round_config", "reasoning", ["text"], "reasoning"),
        ("event_config", "narrative_direction", 5, "narrative_direction"),
        ("event_config", "hot_topics", "abc", "hot_topics"),
        ("event_config", "hot_topics", [1], "hot_topics"),
        ("event_config", "initial_posts", "post", "initial_posts"),
        ("event_config", "initial_posts", ["post"], "initial post"),
    ],
)
def test_a_wrong_type_is_named(section, field, value, message):
    config = _config()
    config[section][field] = value

    assert message in config_type_error(config)


@pytest.mark.parametrize("section", ["round_config", "event_config"])
@pytest.mark.parametrize("value", [None, "text", []])
def test_a_section_that_is_not_an_object_is_refused(section, value):
    config = _config()
    config[section] = value

    assert config_type_error(config) is not None


@pytest.mark.parametrize("field", ["post_id", "content", "poster_type"])
def test_a_seed_post_needs_its_text_fields(field):
    config = _config()
    del config["event_config"]["initial_posts"][0][field]

    assert "post_id, content and poster_type" in config_type_error(config)


@pytest.mark.parametrize("value", ["0", True, None])
def test_a_seed_post_needs_an_integer_poster(value):
    config = _config()
    config["event_config"]["initial_posts"][0]["poster_agent_id"] = value

    assert "poster_agent_id" in config_type_error(config)


@pytest.mark.parametrize(
    "key, value",
    [("convergence_rounds", 0), ("convergence_rounds", 6), ("convergence_rounds", 2.5),
     ("extra_rounds", -1), ("extra_rounds", 11), ("convergence_epsilon", -0.1),
     ("convergence_epsilon", 0.6), ("convergence_epsilon", True), ("convergence_epsilon", "0.1")],
)
def test_adaptive_stop_settings_outside_their_range_are_rejected(key, value):
    config = _config()
    config["round_config"][key] = value
    assert key in config_type_error(config)


def test_adaptive_stop_settings_within_range_are_accepted():
    config = _config()
    config["round_config"].update(convergence_rounds=3, convergence_epsilon=0.1, extra_rounds=0)
    assert config_type_error(config) is None
