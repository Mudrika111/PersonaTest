"""Model backends. The agent loop (agent.py) is the same for every model; a
backend only turns "here is what the persona perceives" into "the persona's
next action", and keeps its own conversation history.

- ClaudeBackend: Claude Messages API with native tool use (strict tool schemas).
- OllamaBackend: a local open-source vision model. Instead of native tool
  calling (which many small vision models lack), every reply is constrained
  to one JSON object matching ACTION_SCHEMA, and each turn is one fresh
  message built from a short action log (see OllamaBackend).
"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass, field

from .llm import ollama_chat

ACTIONS = ["click", "type_text", "select_option", "scroll", "go_back", "wait"]
SEVERITIES = ["blocker", "major", "minor"]
CATEGORIES = ["accessibility", "clarity", "language", "layout", "feedback", "performance", "forms", "navigation", "trust"]
OUTCOMES = ["completed", "gave_up", "blocked"]

# USD per million tokens: (input, output, cache read). Cache writes cost 1.25x input.
CLAUDE_PRICES = {
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
}
# Models that accept server-side refusal fallbacks.
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1"}


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict


@dataclass
class Result:
    call: ToolCall
    text: str
    image: bytes | None = None
    is_error: bool = False


@dataclass
class Usage:
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0
    cost_usd: float = 0.0
    model_seconds: float = 0.0

    def as_dict(self) -> dict:
        return {"input": self.input, "output": self.output, "cache_read": self.cache_read, "cache_write": self.cache_write}


# --------------------------------------------------------------------------
# Claude
# --------------------------------------------------------------------------

def _action_schema(props: dict, required: list[str]) -> dict:
    props = {
        **props,
        "thought": {"type": "string", "description": "What this person is thinking right now, first person, in their own voice. 1-2 short sentences."},
        "frustration": {"type": "integer", "description": "How frustrated the person is right now: 0 calm ... 10 about to give up."},
    }
    return {"type": "object", "properties": props, "required": required + ["thought", "frustration"], "additionalProperties": False}


ELEMENT = {"type": "integer", "description": "The element's number from the current observation."}

TOOLS = [
    {"name": "click", "description": "Click (or tap) an element.", "strict": True,
     "input_schema": _action_schema({"element_id": ELEMENT}, ["element_id"])},
    {"name": "type_text", "description": "Type text into a text box (replaces what is in it). Selects the box by itself: no click needed first.", "strict": True,
     "input_schema": _action_schema({"element_id": ELEMENT, "text": {"type": "string"}, "press_enter": {"type": "boolean"}},
                                    ["element_id", "text", "press_enter"])},
    {"name": "select_option", "description": "Choose an option in a dropdown list.", "strict": True,
     "input_schema": _action_schema({"element_id": ELEMENT, "option": {"type": "string", "description": "The option's visible text."}},
                                    ["element_id", "option"])},
    {"name": "scroll", "description": "Scroll the page up or down.", "strict": True,
     "input_schema": _action_schema({"direction": {"type": "string", "enum": ["up", "down"]}}, ["direction"])},
    {"name": "go_back", "description": "Press the browser's back button.", "strict": True,
     "input_schema": _action_schema({}, [])},
    {"name": "wait", "description": "Wait for the page, e.g. while something is loading.", "strict": True,
     "input_schema": _action_schema({"seconds": {"type": "integer", "description": "1 to 10"}}, ["seconds"])},
    {"name": "report_issue",
     "description": "Record a usability or accessibility problem the moment you run into it. Does not use up an action.",
     "strict": True,
     "input_schema": {
         "type": "object",
         "properties": {
             "title": {"type": "string", "description": "Short name of the problem."},
             "what_happened": {"type": "string", "description": "What you saw or experienced, concretely, and why it is a problem for you."},
             "severity": {"type": "string", "enum": SEVERITIES, "description": "blocker = cannot continue; major = slowed down or nearly gave up; minor = annoying."},
             "category": {"type": "string", "enum": CATEGORIES},
             "element_id": {"type": "integer", "description": "Element involved, or 0 if none."},
         },
         "required": ["title", "what_happened", "severity", "category", "element_id"],
         "additionalProperties": False,
     }},
    {"name": "finish", "description": "End the session: the task is done, or you (as this person) give up.", "strict": True,
     "input_schema": {
         "type": "object",
         "properties": {
             "outcome": {"type": "string", "enum": OUTCOMES},
             "summary": {"type": "string", "description": "2-3 sentences, in character, about how it went."},
         },
         "required": ["outcome", "summary"],
         "additionalProperties": False,
     }},
]


def _claude_content(text: str, image: bytes | None) -> list[dict]:
    blocks: list[dict] = [{"type": "text", "text": text}]
    if image:
        blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                    "data": base64.standard_b64encode(image).decode()}})
    return blocks


class ClaudeBackend:
    provider = "claude"

    def __init__(self, client, model: str, effort: str = "medium"):
        self.client, self.model, self.effort = client, model, effort
        self.system = ""
        self.messages: list = []
        self.usage = Usage()

    def start(self, system: str, task: str, observation: str, image: bytes | None) -> None:
        self.system = system
        self.messages = [{"role": "user", "content": _claude_content(task + "\n\n" + observation, image)}]

    def decide(self) -> tuple[list[ToolCall], str | None]:
        import time
        kwargs = dict(
            model=self.model, max_tokens=16000, system=self.system, tools=TOOLS,
            tool_choice={"type": "auto", "disable_parallel_tool_use": True},
            messages=self.messages,
            cache_control={"type": "ephemeral"},  # caches the growing conversation prefix
            output_config={"effort": self.effort},
        )
        t0 = time.time()
        if self.model in FALLBACK_MODELS:
            # If a safety classifier declines, the API retries on a fallback model in the same call.
            resp = self.client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
        else:
            resp = self.client.messages.create(**kwargs)
        self.usage.model_seconds += time.time() - t0
        self._add_usage(resp.usage)
        # Append the full content (thinking blocks included) unchanged.
        self.messages.append({"role": "assistant", "content": resp.content})
        if resp.stop_reason == "refusal":
            return [], "The model declined to continue."
        calls = [ToolCall(b.id, b.name, b.input if isinstance(b.input, dict) else {}) for b in resp.content if b.type == "tool_use"]
        return calls, None

    def add_results(self, results: list[Result]) -> None:
        content = []
        for r in results:
            block = {"type": "tool_result", "tool_use_id": r.call.id,
                     "content": _claude_content(r.text, r.image) if r.image else r.text}
            if r.is_error:
                block["is_error"] = True
            content.append(block)
        self.messages.append({"role": "user", "content": content})

    def nudge(self, text: str) -> None:
        self.messages.append({"role": "user", "content": text})

    def warn(self, text: str) -> None:
        # Operator note mid-conversation; keeps the cached prefix intact.
        self.messages.append({"role": "system", "content": text})

    def ask(self, question: str) -> tuple[list[ToolCall], str | None]:
        """A direct question to the persona (stuck / exit interview). Claude
        follows the instruction; forced tool_choice is not available here."""
        self.warn(question)
        return self.decide()

    def _add_usage(self, u) -> None:
        s = self.usage
        s.input += u.input_tokens or 0
        s.output += u.output_tokens or 0
        s.cache_read += getattr(u, "cache_read_input_tokens", 0) or 0
        s.cache_write += getattr(u, "cache_creation_input_tokens", 0) or 0
        i, o, cr = CLAUDE_PRICES.get(self.model, CLAUDE_PRICES["claude-opus-5-5"])
        s.cost_usd = (s.input * i + s.output * o + s.cache_read * cr + s.cache_write * i * 1.25) / 1e6


# --------------------------------------------------------------------------
# Ollama (local open-source model)
# --------------------------------------------------------------------------

ACTION_SCHEMA = {
    "type": "object",
    "properties": {
        # Listed first so the model looks at the result of its last action before deciding.
        "what_changed": {"type": "string"},
        "thought": {"type": "string"},
        "frustration": {"type": "integer", "minimum": 0, "maximum": 10},
        "action": {"type": "string", "enum": ACTIONS + ["report_issue", "finish"]},
        "element_id": {"type": "integer"},
        "text": {"type": "string"},
        "press_enter": {"type": "boolean"},
        "option": {"type": "string"},
        "direction": {"type": "string", "enum": ["up", "down"]},
        "seconds": {"type": "integer"},
        "issue_title": {"type": "string"},
        "issue_details": {"type": "string"},
        "severity": {"type": "string", "enum": SEVERITIES},
        "category": {"type": "string", "enum": CATEGORIES},
        "outcome": {"type": "string", "enum": OUTCOMES},
        "summary": {"type": "string"},
    },
    "required": ["what_changed", "thought", "frustration", "action"],
}

# For direct questions to a small model: constrained decoding makes the reply
# a report_issue, so the model cannot answer a question with another click.
# Used for one turn after a repeated report: the next reply has to be an action (or finish).
NO_REPORT_SCHEMA = {**ACTION_SCHEMA, "properties": {**ACTION_SCHEMA["properties"],
                                                    "action": {"type": "string", "enum": ACTIONS + ["finish"]}}}

ISSUE_SCHEMA = {
    "type": "object",
    "properties": {
        "thought": {"type": "string"},
        "frustration": {"type": "integer", "minimum": 0, "maximum": 10},
        "action": {"type": "string", "enum": ["report_issue"]},
        "issue_title": {"type": "string"},
        "issue_details": {"type": "string"},
        "severity": {"type": "string", "enum": SEVERITIES},
        "category": {"type": "string", "enum": CATEGORIES},
        "element_id": {"type": "integer"},
    },
    "required": ["thought", "frustration", "action", "issue_title", "issue_details", "severity", "category"],
}

JSON_PROTOCOL = """
HOW TO ANSWER
Reply with exactly ONE JSON object and nothing else. Always include, in this order:
"what_changed" (what happened on the screen after your last action; "nothing" if nothing changed),
"thought" (what you are thinking now, in your voice, reacting to what changed),
"frustration" (0-10: raise it when things don't work or are confusing) and "action".
If your last action did not get you closer to your goal, do something different. If anything on the website confused
you, slowed you down or did not respond, use report_issue right away. Add the fields the action needs:
- click: element_id
- type_text: element_id, text, press_enter (true/false). Selects the box by itself: no click needed first
- select_option: element_id, option (the option's visible text). Opens the list by itself
- scroll: direction ("up" or "down")
- go_back: nothing else
- wait: seconds (1-10)
- report_issue: issue_title, issue_details (what you experienced and why it is a problem), severity ("blocker", "major" or "minor"),
  category (one of: """ + ", ".join(CATEGORIES) + """), element_id (or 0). This does not use up an action.
- finish: outcome ("completed", "gave_up" or "blocked"), summary (2-3 sentences in character)
Example: {"what_changed": "The product page opened.", "thought": "Now I need to pick my size.", "frustration": 2, "action": "click", "element_id": 7}"""


def _to_call(n: int, data: dict) -> ToolCall | None:
    """Maps the flat JSON reply onto the same tool inputs Claude would produce."""
    name = data.get("action")
    common = {"thought": str(data.get("thought", "")), "frustration": data.get("frustration", 0),
              "what_changed": str(data.get("what_changed", ""))}
    if name == "report_issue":
        inp = {"title": data.get("issue_title") or "Unnamed problem", "what_happened": data.get("issue_details", ""),
               "severity": data.get("severity", "minor"), "category": data.get("category", "clarity"),
               "element_id": data.get("element_id", 0)}
    elif name == "finish":
        inp = {"outcome": data.get("outcome", "gave_up"), "summary": data.get("summary") or common["thought"]}
    elif name in ACTIONS:
        keys = {"click": ["element_id"], "type_text": ["element_id", "text", "press_enter"],
                "select_option": ["element_id", "option"], "scroll": ["direction"], "go_back": [], "wait": ["seconds"]}[name]
        inp = {k: data[k] for k in keys if k in data} | common
    else:
        return None
    return ToolCall(f"call_{n}", name, inp)


def _label(observation: str, element_id) -> str:
    """How an element was listed on the screen, e.g. [7] button "Add to bag". Numbers change on every
    screen, so a log of bare numbers would mean nothing a step later."""
    m = re.search(rf"^\[{element_id}\] (.+)$", observation, re.M)
    return f"[{element_id}] {m.group(1)[:80]}" if m else f"[{element_id}]"


def _describe(call: ToolCall, observation: str = "") -> str:
    """One short line describing an action, written in the second person.
    `observation` is the screen on which the action was chosen."""
    a = call.input
    el = _label(observation, a.get("element_id"))
    if call.name == "click":
        return f"You clicked {el}."
    if call.name == "type_text":
        return f"You typed '{a.get('text', '')}' into {el}" + (" and pressed Enter." if a.get("press_enter") else ".")
    if call.name == "select_option":
        return f"You chose '{a.get('option', '')}' in {el}."
    if call.name == "scroll":
        return f"You scrolled {a.get('direction', 'down')}."
    if call.name == "go_back":
        return "You went back."
    if call.name == "wait":
        return f"You waited {a.get('seconds', '')} seconds."
    if call.name == "report_issue":
        return f"You reported a problem: '{a.get('title', '')}'."
    return f"You did {call.name}."


class OllamaBackend:
    """Small local models tend to copy their own earlier replies instead of
    reacting to new feedback. So this backend never shows the model its past
    replies. Every turn it rebuilds ONE fresh message: the task, a short log
    of what the persona has done so far and what happened, and the current
    screen (only the newest screenshot)."""

    provider = "ollama"
    LOG_LINES = 10

    def __init__(self, model: str, num_ctx: int = 16384):
        self.model, self.num_ctx = model, num_ctx
        self.system = ""
        self.task = ""
        self.log: list[str] = []
        self.observation = ""
        self.image: bytes | None = None
        self.notes: list[str] = []
        self.reported: list[str] = []  # titles, always shown: the log only keeps the latest steps
        self.just_repeated = False
        self.usage = Usage()
        self.n = 0
        self.steps = 0

    def start(self, system: str, task: str, observation: str, image: bytes | None) -> None:
        self.system = system + "\n" + JSON_PROTOCOL
        self.task, self.observation, self.image = task, observation, image

    def _messages(self, final: str = "What is your next step? Answer with one JSON object.") -> list[dict]:
        parts = [self.task]
        if self.log:
            older = len(self.log) - self.LOG_LINES
            lines = ([f"({older} earlier steps not shown)"] if older > 0 else []) + self.log[-self.LOG_LINES:]
            parts.append("WHAT YOU HAVE DONE SO FAR (oldest first):\n" + "\n".join(lines))
        if self.reported:
            parts.append("PROBLEMS YOU HAVE ALREADY REPORTED (do not report these again):\n"
                         + "\n".join(f"- {t}" for t in self.reported))
        parts += self.notes
        parts.append("WHAT YOU SEE NOW:\n" + self.observation)
        parts.append(final)
        msg = {"role": "user", "content": "\n\n".join(parts)}
        if self.image:
            msg["images"] = [base64.standard_b64encode(self.image).decode()]
        return [{"role": "system", "content": self.system}, msg]

    def decide(self) -> tuple[list[ToolCall], str | None]:
        return self._call(self._messages(), NO_REPORT_SCHEMA if self.just_repeated else ACTION_SCHEMA)

    def ask(self, question: str) -> tuple[list[ToolCall], str | None]:
        """A direct question (stuck / exit interview), asked last so it is the
        final thing the model reads; the reply is constrained to report_issue."""
        final = f"QUESTION FOR YOU: {question}\n\nAnswer with one JSON object whose action is \"report_issue\"."
        return self._call(self._messages(final), ISSUE_SCHEMA)

    def _call(self, messages: list[dict], schema: dict) -> tuple[list[ToolCall], str | None]:
        import time
        t0 = time.time()
        data = ollama_chat(self.model, messages, schema=schema, num_ctx=self.num_ctx, temperature=0.7)
        self.usage.model_seconds += time.time() - t0
        self.usage.input += data.get("prompt_eval_count", 0) or 0
        self.usage.output += data.get("eval_count", 0) or 0
        raw = (data.get("message") or {}).get("content", "")
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return [], None
        self.n += 1
        call = _to_call(self.n, parsed) if isinstance(parsed, dict) else None
        return ([call] if call else []), None

    def add_results(self, results: list[Result]) -> None:
        self.notes, self.just_repeated = [], False
        for r in results:
            head, _, obs = r.text.partition("\n\n")
            if r.call.name == "report_issue":
                if r.is_error:  # a repeat: say so, and keep it out of the log
                    self.notes.append(r.text)
                    self.just_repeated = True
                elif r.text.startswith("Noted"):
                    self.log.append(_describe(r.call))
                    self.reported.append(str(r.call.input.get("title", "")))
                continue
            self.steps += 1
            self.log.append(f"Step {self.steps}: {_describe(r.call, self.observation)} Result: {head}")
            if obs:
                self.observation = obs
                self.image = r.image

    def nudge(self, text: str) -> None:
        self.notes = [text]

    def warn(self, text: str) -> None:
        self.notes.append(f"NOTE: {text}")
