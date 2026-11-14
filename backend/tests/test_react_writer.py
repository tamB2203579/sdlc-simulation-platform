"""ReACT chapter writer: tool-call bounds, format guards, output cleaning and the step log."""

import json

from app.services.report.react_writer import (
    MAX_TOOL_CALLS,
    AgentLog,
    Tool,
    build_tools,
    write_section,
)


class _ScriptedLLM:
    """Replies from a script in order and keeps every message list it was sent."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.sent = []

    def chat(self, messages, **kwargs):
        self.sent.append([dict(m) for m in messages])
        return self.replies.pop(0)


def _call(name="lookup", **params):
    return f'<tool_call>{json.dumps({"name": name, "parameters": params})}</tool_call>'


def _tools(calls):
    def lookup(params):
        calls.append(params)
        return f"fact for {params.get('q', '')}"

    def broken(params):
        raise RuntimeError("source down")

    return {"lookup": Tool("Look up a fact.", '{"q": text}', lookup), "broken": Tool("Fails.", "{}", broken)}


def _write(llm, tools, steps=None):
    return write_section(
        llm, instruction="Introduction", grounding="Product: X", previous="", tools=tools, lang="en",
        on_step=(lambda action, details: steps.append((action, details))) if steps is not None else None,
    )


def test_early_final_answer_is_rejected_until_three_tool_calls():
    calls = []
    llm = _ScriptedLLM([
        "Final Answer: too soon",
        _call(q="a"),
        _call(q="b"),
        "Final Answer: still too soon",
        _call(q="c"),
        "Final Answer:\n## Purpose\n### Scope\nThe product books courts.",
    ])

    text = _write(llm, _tools(calls))

    assert len(calls) == 3
    assert text == "**Purpose**\n### Scope\nThe product books courts."
    assert "at least 3" in llm.sent[1][-1]["content"]
    assert "rejected again" in llm.sent[4][-1]["content"]


def test_call_cut_by_the_stop_sequence_still_runs_and_lowercase_final_answer_counts():
    calls = []
    # A real model reply ends just before the stop sequence, so the closing tag is missing.
    llm = _ScriptedLLM([_call(q=q)[: -len("</tool_call>")] for q in "abc"]
                       + ["<|start|>assistant<|channel|>final Answer: done"])

    text = _write(llm, _tools(calls))

    assert [c["q"] for c in calls] == ["a", "b", "c"]
    assert text == "done"


def test_tool_call_with_inline_answer_runs_the_tool_and_drops_the_answer():
    calls = []
    llm = _ScriptedLLM([
        _call(q="a") + "\n<tool_result>made up</tool_result>\nFinal Answer: invented",
        _call(q="b"),
        _call(q="c"),
        "Final Answer: real text",
    ])

    text = _write(llm, _tools(calls))

    assert text == "real text"
    assert [c["q"] for c in calls] == ["a", "b", "c"]
    assert all("invented" not in m["content"] for m in llm.sent[-1])
    assert "fact for a" in llm.sent[1][-1]["content"]


def test_tool_calls_stop_at_the_limit_and_the_answer_is_forced():
    calls = []
    llm = _ScriptedLLM([_call(q=str(i)) for i in range(MAX_TOOL_CALLS + 3)] + ["Final Answer: forced"])

    text = _write(llm, _tools(calls))

    assert len(calls) == MAX_TOOL_CALLS
    assert text == "forced"
    assert "limit of 5" in llm.sent[MAX_TOOL_CALLS][-1]["content"]


def test_a_failing_or_unknown_tool_becomes_an_error_result():
    calls = []
    llm = _ScriptedLLM([_call("broken"), _call("missing"), "not json <tool_call>{oops</tool_call>",
                        "Final Answer: done"])

    text = _write(llm, _tools(calls))

    assert text == "done"
    assert "broken failed (source down)" in llm.sent[1][-1]["content"]
    assert "unknown tool 'missing'" in llm.sent[2][-1]["content"]
    assert "not valid JSON" in llm.sent[3][-1]["content"]


def test_steps_are_reported_and_logged_incrementally(tmp_path):
    steps = []
    calls = []
    llm = _ScriptedLLM([_call(q="a"), _call(q="b"), _call(q="c"), "Final Answer: ok"])
    _write(llm, _tools(calls), steps)

    actions = [a for a, _ in steps]
    assert actions[0] == "section_start" and actions[-1] == "section_complete"
    assert [d["count"] for a, d in steps if a == "tool_call"] == [1, 2, 3]
    assert [d["tool_calls"] for a, d in steps if a == "llm_request"] == [0, 1, 2, 3]
    assert [(d["items"], d["preview"]) for a, d in steps if a == "tool_result"][0] == (1, ["fact for a"])

    log = AgentLog(str(tmp_path / "r" / "agent_log.jsonl"))
    log.reset()
    for action, details in steps:
        log.log(action, "1. Introduction", details)
    with open(log.path, "a", encoding="utf-8") as f:
        f.write('{"partial": ')  # a line still being written is not returned yet

    first = AgentLog.read(log.path)
    later = AgentLog.read(log.path, from_line=first["total_lines"] - 1)
    assert first["total_lines"] == len(steps)
    assert first["logs"][0]["section_title"] == "1. Introduction"
    assert [e["action"] for e in later["logs"]] == ["section_complete"]
    assert AgentLog.read(str(tmp_path / "none.jsonl"))["logs"] == []


def test_digest_counts_result_lines_and_flags_errors():
    from app.services.report.react_writer import digest

    assert digest("3 match(es), first 2:\nA said x\nB said y") == {"items": 2, "preview": ["A said x", "B said y"], "error": False}
    assert digest("No matching requirements.") == {"items": 0, "preview": [], "error": False}
    assert digest("Error: search_graph failed (timeout).")["error"] is True


def test_query_requirements_filters_by_keyword_and_kind():
    reqs = [
        {"req_id": "REQ-1", "kind": "functional", "priority": "must", "statement": "Users book a court."},
        {"req_id": "REQ-2", "kind": "quality", "priority": "should", "statement": "Booking loads in 2 s."},
    ]
    tools = build_tools(reqs)
    query = tools["query_requirements"].run

    assert set(tools) == {"query_requirements"}
    assert "REQ-2" in query({"kind": "quality"}) and "REQ-1" not in query({"kind": "quality"})
    assert "REQ-1" in query({"keyword": "COURT"})
    assert query({"keyword": "payment"}).startswith("No matching requirements among 2 (kinds: functional, quality)")


def test_lookups_match_any_word_and_rank_the_closest_first():
    reqs = [
        {"req_id": "FR-1", "kind": "functional", "statement": "Show the opening hours of each court."},
        {"req_id": "FR-2", "kind": "functional", "statement": "Issue refunds when a payment is cancelled early."},
        {"req_id": "FR-3", "kind": "functional", "statement": "Send a payment receipt by email."},
    ]
    out = build_tools(reqs)["query_requirements"].run({"keyword": "payment refund policy"})
    # Neither phrase appears verbatim; FR-2 shares two words (refunds ~ refund), FR-3 one.
    assert out.splitlines()[0].startswith("[FR-2]") and "[FR-3]" in out and "[FR-1]" not in out
    assert "[FR-1]" in build_tools(reqs)["query_requirements"].run({"keyword": "open"})
