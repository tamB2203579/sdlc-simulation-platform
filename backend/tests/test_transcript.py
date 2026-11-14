"""Tests for reading meeting utterances from the meeting database."""

from dataclasses import replace
import json
import sqlite3

import pytest

from app.services.meeting.srs import SrsAction
from app.services.meeting.transcript import (
    RequirementThread,
    Utterance,
    build_threads,
    fetch_utterances,
    lookup_utterances,
)


def _trace(conn, user_id, action, info):
    conn.execute("INSERT INTO trace (user_id, action, info) VALUES (?, ?, ?)", (user_id, action, info))


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "meeting.db")
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE user (user_id INTEGER, name TEXT, user_name TEXT);
        CREATE TABLE post (post_id INTEGER, content TEXT);
        CREATE TABLE trace (user_id INTEGER, action TEXT, info TEXT);
        INSERT INTO user VALUES (0, 'Lan', 'Customer'), (1, 'Minh', 'BA');
        INSERT INTO post VALUES (1, 'Book a court');
        """
    )
    propose = SrsAction.PROPOSE_REQUIREMENT.value
    clarify = SrsAction.CLARIFY_QUESTION.value
    _trace(conn, 0, propose, json.dumps({"content": "Book a court", "post_id": 1}))
    _trace(conn, 1, "sign_up", json.dumps({"content": "Not part of the meeting"}))
    _trace(conn, 1, clarify, json.dumps({"content": "Which channel?", "post_id": 1, "evidence": "line 3", "evidence_verified": True}))
    _trace(conn, 0, clarify, json.dumps({"content": "By phone", "post_id": 1}))
    _trace(conn, 9, clarify, None)
    conn.commit()
    conn.close()
    return path


def test_a_missing_database_has_no_utterances(tmp_path):
    assert fetch_utterances(str(tmp_path / "missing.db")) == []


def test_only_meeting_actions_are_read_oldest_first(db_path):
    assert [utterance.rowid for utterance in fetch_utterances(db_path)] == [1, 3, 4, 5]


def test_each_utterance_carries_its_speaker_requirement_and_evidence(db_path):
    utterance = fetch_utterances(db_path)[1]

    assert (utterance.speaker, utterance.role, utterance.content) == ("Minh", "BA", "Which channel?")
    assert utterance.post_id == 1 and utterance.post_content == "Book a court"
    assert utterance.evidence == "line 3" and utterance.evidence_verified is True


def test_an_action_with_no_evidence_flag_stays_unset(db_path):
    assert fetch_utterances(db_path)[0].evidence_verified is None


def test_a_speaker_and_info_that_are_missing_get_defaults(db_path):
    utterance = fetch_utterances(db_path)[-1]

    assert utterance.speaker == "Agent 9" and utterance.role == "" and utterance.content == ""


@pytest.mark.parametrize("info", ["{not json", "", "[1, 2]", '"text"', "5", "null"])
def test_one_row_with_unusable_info_keeps_the_rest_readable(db_path, info):
    conn = sqlite3.connect(db_path)
    _trace(conn, 1, SrsAction.CLARIFY_QUESTION.value, info)
    conn.commit()
    conn.close()

    utterances = fetch_utterances(db_path)

    assert [utterance.rowid for utterance in utterances] == [1, 3, 4, 5, 6]
    assert utterances[-1].speaker == "Minh" and utterances[-1].content == "" and utterances[-1].post_id is None


def test_reading_starts_after_the_given_row(db_path):
    assert [utterance.rowid for utterance in fetch_utterances(db_path, after_rowid=3)] == [4, 5]


def test_reading_stops_at_the_given_row(db_path):
    assert [utterance.rowid for utterance in fetch_utterances(db_path, until_rowid=3)] == [1, 3]


def test_the_limit_returns_the_oldest_rows_of_the_page(db_path):
    assert [utterance.rowid for utterance in fetch_utterances(db_path, limit=2)] == [1, 3]


def test_paging_with_the_limit_reaches_every_row(db_path):
    seen = []
    after = 0
    while page := fetch_utterances(db_path, after_rowid=after, limit=2):
        seen.extend(utterance.rowid for utterance in page)
        after = page[-1].rowid

    assert seen == [1, 3, 4, 5]


def test_a_limit_larger_than_the_table_returns_everything(db_path):
    assert len(fetch_utterances(db_path, limit=100)) == 4


def test_reading_only_some_actions_happens_in_the_query(db_path):
    clarify = SrsAction.CLARIFY_QUESTION.value

    assert [u.rowid for u in fetch_utterances(db_path, actions=[clarify])] == [3, 4, 5]
    assert [u.rowid for u in fetch_utterances(db_path, actions=[clarify], limit=1)] == [3]


def test_actions_outside_the_meeting_are_never_read(db_path):
    assert fetch_utterances(db_path, actions=["sign_up"]) == []


def test_reading_one_requirement_skips_rows_without_one(db_path):
    assert [u.rowid for u in fetch_utterances(db_path, post_id=1)] == [1, 3, 4]
    assert fetch_utterances(db_path, post_id=2) == []


def test_reading_one_requirement_survives_a_row_with_unusable_info(db_path):
    conn = sqlite3.connect(db_path)
    _trace(conn, 1, SrsAction.CLARIFY_QUESTION.value, "{not json")
    conn.commit()
    conn.close()

    assert [u.rowid for u in fetch_utterances(db_path, post_id=1)] == [1, 3, 4]


def _rowids(page):
    return [utterance.rowid for utterance in page]


def test_lookup_without_filters_returns_every_utterance_and_the_total(db_path):
    utterances, total = lookup_utterances(db_path)

    assert _rowids(utterances) == [1, 3, 4, 5]
    assert total == 4


def test_lookup_filters_by_role_label_or_alias(db_path):
    by_label, _ = lookup_utterances(db_path, roles=["BA"])
    by_alias, _ = lookup_utterances(db_path, roles=["business analyst"])

    assert _rowids(by_label) == _rowids(by_alias) == [3]


def test_lookup_keeps_every_member_of_the_selected_role_groups(db_path):
    utterances, total = lookup_utterances(db_path, roles=["Customer", "Stakeholder"])

    assert _rowids(utterances) == [1, 4] and total == 2


def test_lookup_ignores_roles_it_cannot_map_to_a_group(db_path):
    utterances, total = lookup_utterances(db_path, roles=["Wizard"])

    assert _rowids(utterances) == [1, 3, 4, 5] and total == 4


def test_lookup_filters_by_action(db_path):
    utterances, total = lookup_utterances(db_path, actions=[SrsAction.CLARIFY_QUESTION.value])

    assert _rowids(utterances) == [3, 4, 5] and total == 3


def test_lookup_filters_by_requirement_thread(db_path):
    utterances, total = lookup_utterances(db_path, post_id=1)

    assert _rowids(utterances) == [1, 3, 4] and total == 3


def test_lookup_finds_a_case_insensitive_substring_of_the_statement_or_its_evidence(db_path):
    statement, _ = lookup_utterances(db_path, query="  by PHONE ")
    evidence, _ = lookup_utterances(db_path, query="LINE 3")

    assert _rowids(statement) == [4] and _rowids(evidence) == [3]


def test_lookup_searches_the_requirement_and_the_speaker_too(db_path):
    requirement, _ = lookup_utterances(db_path, query="book a court")
    speaker, _ = lookup_utterances(db_path, query="agent 9")

    assert _rowids(requirement) == [1, 3, 4]
    assert _rowids(speaker) == [5]


def test_lookup_falls_back_to_query_words_when_the_phrase_is_absent(db_path):
    exact, _ = lookup_utterances(db_path, query="by phone")
    words, total = lookup_utterances(db_path, query="calling by telephone or PHONE please")

    assert _rowids(exact) == [4]
    # No statement holds that phrase; the one sharing its words comes back instead of nothing.
    assert _rowids(words)[0] == 4 and total >= 1
    assert lookup_utterances(db_path, query="FR-019")[1] == 0


def test_lookup_combines_filters(db_path):
    utterances, total = lookup_utterances(db_path, roles=["Customer"], query="phone", post_id=1)

    assert _rowids(utterances) == [4] and total == 1


def test_lookup_pages_through_matches_and_reports_the_full_total(db_path):
    page, total = lookup_utterances(db_path, limit=2, offset=1)

    assert _rowids(page) == [3, 4] and total == 4


def test_lookup_honours_the_row_range(db_path):
    utterances, total = lookup_utterances(db_path, after_rowid=1, until_rowid=4)

    assert _rowids(utterances) == [3, 4] and total == 2


def test_lookup_of_a_missing_database_is_empty(tmp_path):
    utterances, total = lookup_utterances(str(tmp_path / "missing.db"))

    assert utterances == [] and total == 0


def test_a_requirement_priority_defaults_to_should_and_keeps_a_stated_one():
    proposal = Utterance(1, 0, "Lan", "Customer", SrsAction.PROPOSE_REQUIREMENT.value, "Book a court")

    assert RequirementThread(1, proposal).priority == "should"
    assert RequirementThread(1, replace(proposal, priority="must")).priority == "must"


def test_an_utterance_without_a_requirement_is_left_out_of_the_threads():
    orphan = Utterance(9, 1, "Minh", "BA", SrsAction.CLARIFY_QUESTION.value, "Orphan question")

    assert build_threads([orphan]) == []


def test_a_need_holder_alias_answers_open_questions():
    """A reply from an alias of the need-holding role answers questions and readies the thread for a spec."""
    proposal = Utterance(1, 0, "Lan", "Client", SrsAction.PROPOSE_REQUIREMENT.value, "Book a court", post_id=1)
    question = Utterance(2, 1, "Minh", "BA", SrsAction.CLARIFY_QUESTION.value, "Which channel?", post_id=1)
    answer = Utterance(3, 0, "Lan", "Client", SrsAction.ELABORATE_DETAIL.value, "The mobile app", post_id=1)

    asked = RequirementThread(1, proposal, [question])
    answered = RequirementThread(1, proposal, [question, answer])

    assert asked.pending_questions() == [question] and not asked.ready_for_spec()
    assert answered.pending_questions() == [] and answered.ready_for_spec()
