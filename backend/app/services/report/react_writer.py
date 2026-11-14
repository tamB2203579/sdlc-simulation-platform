"""ReACT writer for the SRS narrative chapters: the LLM gathers facts with tools before it writes, and every step is logged."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
import re
import time
from typing import Any, Callable, Dict, List, Optional

from app.services.graph_search import hybrid_search
from app.services.meeting.transcript import lookup_utterances
from app.utils.language import rank_by_words
from app.utils.timestamps import utc_now_iso

MIN_TOOL_CALLS = 3
MAX_TOOL_CALLS = 5
MAX_ITERATIONS = 8
TOOL_OUTPUT_CHARS = 3000
PREVIOUS_CHAPTER_CHARS = 4000
LOGGED_RESULT_CHARS = 500

# Case-insensitive: gpt-oss sometimes leaks its channel tag as "<|channel|>final Answer:".
_FINAL_ANSWER = re.compile(r"final answer:", re.IGNORECASE)
# Stops the reply at its own tool call (else it invents results) and at the end tag gpt-oss leaks into the text.
STOP_SEQUENCES = ["</tool_call>", "<tool_result>", "<|return|>"]
_TOOL_CALL = re.compile(r"<tool_call>(.*?)</tool_call>", re.DOTALL)
_TOOL_RESULT = re.compile(r"<tool_result>.*?(</tool_result>|$)", re.DOTALL)

StepCallback = Callable[[str, Dict[str, Any]], None]

SYSTEM_PROMPT = """You write one chapter of a Software Requirements Specification about a software product.

Before writing, gather facts with the tools below. Call a tool by replying with exactly one block:
<tool_call>{{"name": "<tool name>", "parameters": {{...}}}}</tool_call>
Then STOP and wait: the real result is sent back to you. Never write a <tool_result> yourself.

Tools:
{tools}

Rules:
1. Call tools between {min_calls} and {max_calls} times, one call per reply, before you write the chapter.
2. Use only facts from the grounding and the tool results; do not invent facts, figures, laws or product names.
3. Describe the product and its purpose. Do NOT mention the requirements workshop, the simulation, the meeting,
   its participants, the ontology, the knowledge graph, any tool, any prompt, or how this document was produced.
   Never name people, and never mention the workshop roles of those who gathered, decide or still have to specify
   the requirements (Customer, Business Analyst, Domain Expert); tool results quote them only as evidence about the
   product. The product's own users, customers included, are fine to describe. Something one of those roles still
   has to decide is written as "to be decided", without saying who decides it.
4. Use ### for the chapter's subsections and no other heading level: the chapter title is added for you, and
   requirement blocks are inserted where the grounding says.
5. Do not repeat prose earlier chapters already said.
6. When you have enough facts, reply with "Final Answer:" followed by the chapter text, in {language}.
   Translate facts from tool results that are in another language, quoted messages and values included,
   and never keep original-language words in parentheses.
7. Name only the chapters the grounding lists as this document's chapters, and only the requirement ids it lists,
   written exactly as given with a plain hyphen, e.g. [FR-001]: the reader links them."""

USER_PROMPT = """Chapter: {instruction}

# Grounding
{grounding}

# Earlier chapters
{previous}

Start by calling a tool."""

OBSERVATION = 'Result of {name}:\n"""\n{result}\n"""'
UNUSED_TOOLS_HINT = "Tool calls so far: {count}/{max_calls} (minimum {min_calls}). Not used yet: {unused}."
PROGRESS_HINT = "Tool calls so far: {count}/{max_calls} (minimum {min_calls})."
INSUFFICIENT_TOOLS = (
    "Not yet: you have called tools {count} time(s), at least {min_calls} are required before the "
    "Final Answer. Call another tool now. {hint}"
)
INSUFFICIENT_TOOLS_AGAIN = (
    "The Final Answer is rejected again: only {count} of the required {min_calls} tool calls are done. "
    "Reply with a <tool_call> block only. {hint}"
)
TOOL_LIMIT = (
    "You have reached the limit of {max_calls} tool calls. Do not call any more tools. "
    'Write the chapter now from the facts above, starting with "Final Answer:".'
)
FORCE_FINAL = 'Stop gathering facts. Write the chapter now from what you have, starting with "Final Answer:".'
EMPTY_REPLY = 'Your reply was empty. Call a tool with a <tool_call> block, or write "Final Answer:".'
NEED_TOOL = "Call a tool with a <tool_call> block (tool calls so far: {count}/{min_calls})."


@dataclass(frozen=True)
class Tool:
    """A tool the writer can call: what it does, its parameters, and the function returning its text result."""

    description: str
    parameters: str
    run: Callable[[Dict[str, Any]], str]


def _tools_doc(tools: Dict[str, Tool]) -> str:
    return "\n".join(f"- {name}: {tool.description} Parameters: {tool.parameters}" for name, tool in tools.items())


def _run_tool(raw: str, tools: Dict[str, Tool]) -> tuple[str, Dict[str, Any], str]:
    """Name, parameters and text result of one tool call; a bad call becomes an error result, never an exception."""
    try:
        call = json.loads(raw.strip())
    except (TypeError, ValueError) as error:
        return "invalid", {}, f"Error: the tool call is not valid JSON ({error})."
    if not isinstance(call, dict):
        return "invalid", {}, "Error: the tool call must be a JSON object with name and parameters."
    name = str(call.get("name") or "")
    params = call.get("parameters") if isinstance(call.get("parameters"), dict) else {}
    tool = tools.get(name)
    if tool is None:
        return name or "invalid", params, f"Error: unknown tool {name!r}. Available: {', '.join(tools)}."
    try:
        output = tool.run(params) or "No results."
    except Exception as error:  # noqa: BLE001 - a failing source must not end the chapter
        output = f"Error: {name} failed ({error})."
    return name, params, output[:TOOL_OUTPUT_CHARS]


def clean_chapter(text: str) -> str:
    """Chapter text without the tool-call protocol blocks the model left in its answer."""
    text = _TOOL_CALL.sub("", text or "")
    text = _TOOL_RESULT.sub("", text)
    return text.strip()


_NO_RESULT = re.compile(r"^(No |Nothing matched)", re.IGNORECASE)
_RESULT_HEADER = re.compile(r"^\d+ match\(es\)", re.IGNORECASE)


def digest(output: str) -> Dict[str, Any]:
    """What a tool result amounts to, for the progress view: item count, the first lines, and whether it failed."""
    text = (output or "").strip()
    if text.startswith("Error:"):
        return {"items": 0, "preview": [text[:160]], "error": True}
    if not text or _NO_RESULT.match(text):
        return {"items": 0, "preview": [], "error": False}
    lines = [line.strip() for line in text.splitlines() if line.strip() and not _RESULT_HEADER.match(line.strip())]
    return {"items": len(lines), "preview": [line[:160] for line in lines[:2]], "error": False}


def _final_text(reply: str) -> str:
    return clean_chapter(_FINAL_ANSWER.split(reply, 1)[-1])


def write_section(
    llm: Any,
    *,
    instruction: str,
    grounding: str,
    previous: str,
    tools: Dict[str, Tool],
    lang: str,
    on_step: Optional[StepCallback] = None,
    max_tokens: int = 1500,
) -> str:
    """One chapter written after 3 to 5 real tool calls; LLM errors propagate so the caller can fall back."""
    step = on_step or (lambda action, details: None)
    language = "Vietnamese" if lang == "vi" else "English"
    limits = {"min_calls": MIN_TOOL_CALLS, "max_calls": MAX_TOOL_CALLS}
    messages: List[Dict[str, str]] = [
        {"role": "system", "content": SYSTEM_PROMPT.format(tools=_tools_doc(tools), language=language, **limits)},
        {"role": "user", "content": USER_PROMPT.format(
            instruction=instruction,
            grounding=grounding,
            previous=previous or "(This is the first chapter.)",
        )},
    ]
    calls = 0
    rejections = 0
    used: set[str] = set()

    def hint() -> str:
        unused = [name for name in tools if name not in used]
        template = UNUSED_TOOLS_HINT if unused else PROGRESS_HINT
        return template.format(count=calls, unused=", ".join(unused), **limits)

    def chat() -> str:
        # Shown while the model works: planning before any lookup, synthesizing once enough are done.
        step("llm_request", {"tool_calls": calls, "min_calls": MIN_TOOL_CALLS})
        reply = (llm.chat(messages, temperature=0.3, max_tokens=max_tokens, stop=STOP_SEQUENCES) or "").strip()
        # The stop sequence is cut from the reply, so close the call it ended.
        if reply.count("<tool_call>") > reply.count("</tool_call>"):
            reply += "</tool_call>"
        return reply

    step("section_start", {"tools": list(tools)})
    for iteration in range(1, MAX_ITERATIONS + 1):
        reply = chat()
        match = _TOOL_CALL.search(reply)
        has_final = bool(_FINAL_ANSWER.search(reply))
        step("llm_response", {"iteration": iteration, "has_tool_call": bool(match), "has_final_answer": has_final})

        if not reply:
            messages.append({"role": "user", "content": EMPTY_REPLY})
            continue

        if match:
            # Whatever follows the first call (a made-up result or an early answer) is dropped unseen.
            messages.append({"role": "assistant", "content": reply[: match.end()]})
            if calls >= MAX_TOOL_CALLS:
                step("rejected", {"reason": "tool_limit", "count": calls})
                messages.append({"role": "user", "content": TOOL_LIMIT.format(**limits)})
                continue
            name, params, output = _run_tool(match.group(1), tools)
            calls += 1
            used.add(name)
            step("tool_call", {"name": name, "parameters": params, "count": calls})
            step("tool_result", {"name": name, "result": output[:LOGGED_RESULT_CHARS], **digest(output)})
            follow = TOOL_LIMIT.format(**limits) if calls >= MAX_TOOL_CALLS else hint()
            messages.append({"role": "user", "content": OBSERVATION.format(name=name, result=output) + "\n\n" + follow})
            continue

        messages.append({"role": "assistant", "content": reply})
        if has_final:
            if calls >= MIN_TOOL_CALLS:
                text = _final_text(reply)
                step("section_complete", {"chars": len(text), "tool_calls": calls})
                return text
            rejections += 1
            step("rejected", {"reason": "too_few_tool_calls", "count": calls})
            template = INSUFFICIENT_TOOLS if rejections == 1 else INSUFFICIENT_TOOLS_AGAIN
            messages.append({"role": "user", "content": template.format(count=calls, hint=hint(), **limits)})
            continue

        nudge = NEED_TOOL.format(count=calls, **limits) if calls < MIN_TOOL_CALLS else FORCE_FINAL
        messages.append({"role": "user", "content": nudge})

    messages.append({"role": "user", "content": FORCE_FINAL})
    text = _final_text(chat())
    step("section_complete", {"chars": len(text), "tool_calls": calls, "forced": True})
    return text


def _text(params: Dict[str, Any], key: str) -> str:
    return str(params.get(key) or "").strip()


def build_tools(
    requirements: List[Dict[str, Any]],
    db_path: Optional[str] = None,
    zep_client: Any = None,
    graph_id: Optional[str] = None,
) -> Dict[str, Tool]:
    """The writer's tools, each only when its source exists: requirements always, the transcript and graph when present."""

    def query_requirements(params: Dict[str, Any]) -> str:
        kind = _text(params, "kind").casefold()
        pool = [r for r in requirements if not kind or str(r.get("kind") or "").casefold() == kind]
        found = rank_by_words(
            _text(params, "keyword"), pool,
            lambda r: f"{r.get('title', '')} {r.get('statement', '')} {r.get('rationale', '')}",
        )
        rows = [
            f"[{r.get('req_id', '?')}] ({r.get('kind', '')}, {r.get('priority', '')}) {r.get('statement', '')}"
            for r in found[:40]
        ]
        if rows:
            return "\n".join(rows)
        # Say what does exist, so the next call can aim better instead of guessing again.
        kinds = sorted({str(r.get("kind") or "") for r in requirements} - {""})
        return (f"No matching requirements among {len(requirements)}"
                + (f" (kinds: {', '.join(kinds)})" if kinds else "") + "; call without a keyword to list them.")

    tools = {
        "query_requirements": Tool(
            "The agreed requirements, optionally filtered; any word of the keyword may match.",
            '{"keyword": optional words to look for, "kind": optional one of functional, quality, '
            'constraint, interface, data}',
            query_requirements,
        ),
    }

    if db_path and os.path.exists(db_path):
        def search_transcript(params: Dict[str, Any]) -> str:
            role = _text(params, "role")
            found, total = lookup_utterances(
                db_path, roles=[role] if role else None, query=_text(params, "query") or None, limit=20
            )
            if not found:
                return "Nothing matched; try other words."
            return f"{total} match(es), first {len(found)}:\n" + "\n".join(u.to_line() for u in found)

        tools["search_transcript"] = Tool(
            "What stakeholders said about the product: needs, decisions, constraints and open questions; "
            "any word of the query may match.",
            '{"query": words to look for, "role": optional stakeholder role}',
            search_transcript,
        )

    if zep_client is not None and graph_id:
        def search_graph(params: Dict[str, Any]) -> str:
            result = hybrid_search(
                zep_client, graph_id, _text(params, "query") or "product", 15, 10,
                parallel=True, operation="report chapter search",
            )
            lines = [f"- {fact}" for fact in result.facts]
            lines += [
                f"- {e['name']}: {e['summary']}" if e.get("summary") else f"- {e['name']}"
                for e in result.entities if e.get("name")
            ]
            return "\n".join(lines)

        tools["search_graph"] = Tool(
            "Domain facts, entities and rules from the source documents.",
            '{"query": natural-language question}',
            search_graph,
        )
    return tools


class AgentLog:
    """Append-only JSONL log of the writer's steps, read back incrementally by line number."""

    def __init__(self, path: str):
        self.path = path
        self.started = time.monotonic()

    def reset(self) -> None:
        """Start an empty log, so a recompile does not mix with the previous run."""
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8"):
            pass
        self.started = time.monotonic()

    def log(self, action: str, section_title: str, details: Dict[str, Any]) -> None:
        """Append one step."""
        entry = {
            "timestamp": utc_now_iso(),
            "elapsed_seconds": round(time.monotonic() - self.started, 2),
            "action": action,
            "section_title": section_title,
            "details": details,
        }
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    @staticmethod
    def read(path: str, from_line: int = 0) -> Dict[str, Any]:
        """Entries from line from_line on, plus the line count; a line still being written is left for the next read."""
        if not os.path.exists(path):
            return {"logs": [], "total_lines": 0, "from_line": from_line}
        with open(path, "r", encoding="utf-8") as f:
            lines = [line for line in f if line.endswith("\n")]
        logs = []
        for line in lines[from_line:]:
            try:
                logs.append(json.loads(line))
            except ValueError:
                continue
        return {"logs": logs, "total_lines": len(lines), "from_line": from_line}
