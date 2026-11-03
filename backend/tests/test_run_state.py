"""Tests for reading utterance details from a meeting's event log, one poll at a time."""

import pytest

from app.services.meeting.run_state import RunStore


@pytest.fixture
def store(tmp_path):
    return RunStore(str(tmp_path))


def test_no_event_log_means_no_details(store):
    assert store.utterance_details() == {}


def test_each_utterance_keeps_its_round_and_time(store):
    store.append_event("utterance", round=2, rowid=7)

    details = store.utterance_details()[7]

    assert details["round"] == 2 and details["closing"] is False and details["timestamp"]


def test_polls_add_new_events_to_the_earlier_ones(store):
    store.append_event("utterance", round=1, rowid=1)
    store.utterance_details()

    store.append_event("utterance", round=2, rowid=2)

    assert set(store.utterance_details()) == {1, 2}


def test_utterances_after_the_closing_start_are_marked_across_polls(store):
    store.append_event("utterance", round=1, rowid=1)
    store.utterance_details()
    store.append_event("closing_start")
    store.utterance_details()

    store.append_event("utterance", round=1, rowid=2)

    details = store.utterance_details()
    assert details[1]["closing"] is False and details[2]["closing"] is True


def test_a_line_still_being_written_waits_for_the_next_poll(store):
    store.append_event("utterance", round=1, rowid=1)
    line = '{"event": "utterance", "round": 2, "rowid": 2}\n'
    with open(store.events_path, "a", encoding="utf-8") as handle:
        handle.write(line[:20])

    assert set(store.utterance_details()) == {1}

    with open(store.events_path, "a", encoding="utf-8") as handle:
        handle.write(line[20:])

    assert set(store.utterance_details()) == {1, 2}


def test_a_broken_line_is_skipped(store):
    store.append_event("utterance", round=1, rowid=1)
    with open(store.events_path, "a", encoding="utf-8") as handle:
        handle.write("{not json\n")
    store.append_event("utterance", round=1, rowid=2)

    assert set(store.utterance_details()) == {1, 2}


def test_other_events_and_rows_without_an_integer_id_are_ignored(store):
    store.append_event("turn_skipped", round=1, rowid=1)
    store.append_event("utterance", round=1, rowid="2")
    store.append_event("utterance", round=1)

    assert store.utterance_details() == {}


def test_resetting_the_run_forgets_earlier_details(store):
    store.append_event("closing_start")
    store.append_event("utterance", round=1, rowid=1)
    store.utterance_details()

    store.reset_run_files()
    # The new log outgrows the old one, so only the reset can tell the reader to start over.
    for rowid in range(2, 8):
        store.append_event("utterance", round=1, rowid=rowid)

    details = store.utterance_details()
    assert set(details) == set(range(2, 8)) and details[2]["closing"] is False


def test_a_shorter_log_is_read_again_from_the_start(store):
    store.append_event("utterance", round=1, rowid=1)
    store.append_event("utterance", round=1, rowid=2)
    store.utterance_details()

    with open(store.events_path, "w", encoding="utf-8") as handle:
        handle.write('{"event": "utterance", "round": 9, "rowid": 3}\n')

    details = store.utterance_details()
    assert set(details) == {3} and details[3]["round"] == 9


def test_stores_of_different_runs_do_not_share_details(tmp_path):
    first = RunStore(str(tmp_path / "a"))
    second = RunStore(str(tmp_path / "b"))
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    first.append_event("utterance", round=1, rowid=1)
    second.append_event("utterance", round=1, rowid=2)

    assert set(first.utterance_details()) == {1}
    assert set(second.utterance_details()) == {2}
