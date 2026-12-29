"""Runs the real agent loop with the Ollama backend against a fake local
Ollama server. Checks the JSON-schema protocol, that only the newest
screenshot is sent, that old observations are trimmed, that a bad reply
is recovered from, and that a stuck or departing persona is asked to report
what went wrong.

    python tests/test_ollama_backend.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from personatest import llm  # noqa: E402
from personatest.__main__ import serve_demo  # noqa: E402
from personatest.agent import Issue, PersonaAgent, earlier_report  # noqa: E402
from personatest.backends import OllamaBackend  # noqa: E402
from personatest.personas import Persona  # noqa: E402

SITE = serve_demo(8797)
REQUESTS: list[dict] = []

REPLIES = [
    "this is not json",  # the loop must recover from this
    {"thought": "Only a spinner.", "frustration": 3, "action": "report_issue", "issue_title": "Silent spinner",
     "issue_details": "A spinning circle with no words.", "severity": "minor", "category": "feedback", "element_id": 0},
    {"thought": "Let me wait.", "frustration": 3, "action": "wait", "seconds": 4},
    {"thought": "Scroll down.", "frustration": 4, "action": "scroll", "direction": "down"},
    {"thought": "Back up.", "frustration": 4, "action": "scroll", "direction": "up"},
    {"thought": "Wait more.", "frustration": 5, "action": "wait", "seconds": 1},
    {"thought": "Again.", "frustration": 6, "action": "wait", "seconds": 1},
    {"thought": "Enough.", "frustration": 7, "action": "finish", "outcome": "gave_up", "summary": "Too slow."},
    # exit interview: the persona reports one more problem
    {"thought": "It never told me anything.", "frustration": 7, "action": "report_issue", "issue_title": "Too slow to load",
     "issue_details": "I waited and nothing appeared.", "severity": "major", "category": "feedback", "element_id": 0},
]


class FakeOllama(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        REQUESTS.append(body)
        reply = REPLIES[len(REQUESTS) - 1]
        out = json.dumps({"model": body["model"], "done": True, "prompt_eval_count": 900, "eval_count": 40,
                          "message": {"role": "assistant", "content": reply if isinstance(reply, str) else json.dumps(reply)}}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def start_fake(replies: list) -> ThreadingHTTPServer:
    REQUESTS.clear()
    REPLIES[:] = replies
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    llm.OLLAMA_URL = f"http://127.0.0.1:{server.server_address[1]}"
    return server


def test_ollama_loop():
    server = start_fake(list(REPLIES))
    persona = Persona(key="tester", name="Test, 30", tagline="t", description="A tester.", details={"name": "T"}, max_steps=10)
    out = Path(tempfile.mkdtemp())
    run = PersonaAgent(lambda: OllamaBackend("qwen2.5vl:3b"), log=lambda *_: None).run(persona, SITE, "Buy a shirt", out)

    assert run.error is None, run.error
    assert run.outcome == "gave_up" and run.summary == "Too slow."
    assert [s.action for s in run.steps] == ["wait", "scroll", "scroll", "wait", "wait"]
    assert [(i.title, i.source) for i in run.issues] == [("Silent spinner", "during"), ("Too slow to load", "exit")]
    assert run.cost_usd == 0 and run.usage["input"] > 0

    assert "leaving without finishing" in REQUESTS[-1]["messages"][1]["content"]
    first, last = REQUESTS[0], REQUESTS[-2]
    assert first["format"]["required"] == ["what_changed", "thought", "frustration", "action"]
    assert first["options"]["num_ctx"] == 16384 and first["stream"] is False
    assert "Reply with exactly ONE JSON object" in first["messages"][0]["content"]
    # every turn is one fresh message: never the model's own past replies, always the newest screenshot
    assert all([m["role"] for m in r["messages"]] == ["system", "user"] for r in REQUESTS)
    assert all(r["messages"][1].get("images") for r in REQUESTS)
    msg = last["messages"][1]["content"]
    assert "YOUR TASK" in msg and "Yellow numbers" in msg
    assert "Step 1: You waited 4 seconds. Result: Waited 4 seconds." in msg
    assert "You reported a problem: 'Silent spinner'" in msg
    server.shutdown()


def test_loop_feedback():
    from personatest.agent import loop_feedback, repeat_count
    a, b, c = ("click", "5", "u"), ("click", "9", "u"), ("scroll", "down", "u")
    assert repeat_count([a, b, a, b], 2) == 2 and repeat_count([c, a, a, a], 1) == 3 and repeat_count([a, b, c], 1) == 1
    assert "repeated" in loop_feedback([a, b, a, b], changed=True)
    assert "Nothing visible changed" in loop_feedback([a], changed=False)
    assert loop_feedback([a, b, c], changed=True) == ""
    # A change that shows only in the picture must not be reported as "nothing changed".
    note = loop_feedback([a], changed=False, looks_changed=True)
    assert "something small changed" in note and "Nothing visible" not in note


def test_log_names_elements():
    from personatest.backends import Result, ToolCall
    b = OllamaBackend("m")
    b.start("s", "t", 'Yellow numbers:\n[1] link "Home"\n[12] button "Add to bag"', None)
    b.add_results([Result(ToolCall("1", "click", {"element_id": 12}), "Clicked.\n\n[1] link \"Next page\"")])
    b.add_results([Result(ToolCall("2", "click", {"element_id": 1}), "Clicked.\n\n[1] link \"Other\"")])
    assert 'You clicked [12] button "Add to bag".' in b.log[0], b.log
    assert 'You clicked [1] link "Next page".' in b.log[1], "must name the element on the screen where it was clicked"


def test_thinking_is_only_sent_to_models_that_support_it():
    server = start_fake([{"a": 1}, {"a": 1}])
    llm.ollama_chat("plain", [])
    llm.THINK["thinker"] = True
    llm.ollama_chat("thinker", [])
    del llm.THINK["thinker"]
    assert "think" not in REQUESTS[0] and REQUESTS[0]["options"]["num_predict"] == 4096
    assert REQUESTS[1]["think"] is True and REQUESTS[1]["options"]["num_predict"] == 8192
    server.shutdown()


def test_endless_reporting_is_stopped():
    report = {"thought": "x", "frustration": 1, "action": "report_issue", "issue_title": "Again", "issue_details": "d",
              "severity": "minor", "category": "clarity", "element_id": 0}
    server = start_fake([report] * 10)
    persona = Persona(key="tester", name="Test, 30", tagline="t", description="A tester.", details={"name": "T"}, max_steps=2)
    run = PersonaAgent(lambda: OllamaBackend("m"), log=lambda *_: None).run(persona, SITE, "Buy", Path(tempfile.mkdtemp()))
    assert run.outcome == "ran_out_of_patience" and len(REQUESTS) == 7, (run.outcome, run.error, len(REQUESTS))
    server.shutdown()


def test_repeats_are_recognised_but_new_problems_are_not():
    def issue(n, title, text):
        return Issue(f"t#{n}", title, text, "major", "clarity", 1, None)

    first = issue(1, "The date picker is confusing", "The calendar opened on the wrong month and I could not go back to March.")
    assert earlier_report([], first.title, first.what_happened) is None
    assert earlier_report([first], "Date picker still confusing", "The calendar opened on the wrong month again and I cannot go back to March.") is first
    # Same page, different problem.
    assert earlier_report([first], "Prices are hidden", "I only saw the delivery cost after entering my card number.") is None
    # Mentions the old problem but adds a second one: still new.
    assert earlier_report([first], "Date picker and guest count", "The calendar opened on the wrong month. Also the plus button "
                          "for adding guests is greyed out, with no message explaining the maximum number allowed per room.") is None


def test_a_repeat_is_not_recorded_and_forces_an_action():
    report = {"thought": "x", "frustration": 4, "action": "report_issue", "issue_title": "Silent spinner",
              "issue_details": "A spinning circle with no words.", "severity": "minor", "category": "feedback", "element_id": 0}
    wait = {"thought": "Hm.", "frustration": 4, "action": "wait", "seconds": 1}
    server = start_fake([report, report, wait, {"thought": "Enough.", "frustration": 7, "action": "finish", "outcome": "gave_up", "summary": "s"}, report])
    persona = Persona(key="t", name="T", tagline="t", description="A tester.", max_steps=10)
    run = PersonaAgent(lambda: OllamaBackend("fake"), log=lambda *_: None).run(persona, SITE, "Look", Path(tempfile.mkdtemp()))
    server.shutdown()
    assert run.error is None, run.error
    assert [i.id for i in run.issues] == ["t#1"]
    assert [(r["of"], r["source"]) for r in run.repeats] == [("t#1", "during"), ("t#1", "exit")], run.repeats
    actions = [r["format"]["properties"]["action"]["enum"] for r in REQUESTS]
    assert "report_issue" in actions[1] and "report_issue" not in actions[2] and "finish" in actions[2]
    assert "report_issue" in actions[3], "reporting is allowed again after one action"
    asked = REQUESTS[2]["messages"][1]["content"]
    assert "ALREADY REPORTED (do not report these again):\n- Silent spinner" in asked and "not recorded again" in asked


def test_stuck_and_exit_interviews():
    wait = {"thought": "Still nothing.", "frustration": 5, "action": "wait", "seconds": 1}
    server = start_fake([
        wait, wait, wait, wait,  # the same action four times: stuck
        {"thought": "The button does nothing.", "frustration": 7, "action": "report_issue", "issue_title": "Nothing responds",
         "issue_details": "I kept waiting and the page never changed.", "severity": "major", "category": "feedback", "element_id": 0},
        {"thought": "I give up.", "frustration": 9, "action": "finish", "outcome": "gave_up", "summary": "Nothing happened."},
        {"thought": "Nothing new.", "frustration": 9, "action": "finish", "outcome": "gave_up", "summary": "Nothing new."},
    ])
    persona = Persona(key="tester", name="Test, 30", tagline="t", description="A tester.", details={"name": "T"}, max_steps=10)
    run = PersonaAgent(lambda: OllamaBackend("qwen2.5vl:3b"), log=lambda *_: None).run(
        persona, SITE, "Buy a shirt", Path(tempfile.mkdtemp()))

    assert run.error is None, run.error
    assert len(run.steps) == 4, "answering the stuck question must not take a browser action"
    assert [(i.title, i.source, i.step) for i in run.issues] == [("Nothing responds", "stuck", 4)]
    assert "QUESTION FOR YOU: Pause. You have now done the same thing 4 times" in REQUESTS[4]["messages"][1]["content"]
    assert REQUESTS[4]["format"]["properties"]["action"]["enum"] == ["report_issue"]
    assert "leaving without finishing" in REQUESTS[6]["messages"][1]["content"]
    assert run.outcome == "gave_up" and run.summary == "Nothing happened."
    assert len(REQUESTS) == 7
    server.shutdown()


def test_false_completion_is_refused():
    claim = {"thought": "Done!", "frustration": 1, "action": "finish", "outcome": "completed", "summary": "Order placed."}
    server = start_fake([
        claim,  # still on the start page: refused
        {"thought": "Hmm, not done.", "frustration": 4, "action": "finish", "outcome": "gave_up", "summary": "Could not order."},
        {"thought": "Nothing new.", "frustration": 4, "action": "finish", "outcome": "gave_up", "summary": "Nothing new."},
    ])
    persona = Persona(key="tester", name="Test, 30", tagline="t", description="A tester.", details={"name": "T"}, max_steps=10)
    run = PersonaAgent(lambda: OllamaBackend("qwen2.5vl:3b"), log=lambda *_: None).run(
        persona, SITE, "Buy a shirt", Path(tempfile.mkdtemp()), done_url="success.html")
    assert run.error is None, run.error
    assert run.outcome == "gave_up", run.outcome
    assert "You are not done yet" in json.dumps(REQUESTS[1]["messages"]), "the refusal must reach the model"
    server.shutdown()


def test_reaching_done_page_completes():
    server = start_fake([{"thought": "Let me look.", "frustration": 1, "action": "wait", "seconds": 1}])
    persona = Persona(key="tester", name="Test, 30", tagline="t", description="A tester.", details={"name": "T"}, max_steps=10)
    run = PersonaAgent(lambda: OllamaBackend("qwen2.5vl:3b"), log=lambda *_: None).run(
        persona, SITE, "Look around", Path(tempfile.mkdtemp()), done_url="127.0.0.1")  # already on the "done" page
    assert run.error is None, run.error
    assert run.outcome == "completed" and len(run.steps) == 1, (run.outcome, len(run.steps))
    assert len(REQUESTS) == 1, "no exit interview after a real success"
    server.shutdown()


if __name__ == "__main__":
    for t in (test_ollama_loop, test_loop_feedback, test_log_names_elements,
              test_thinking_is_only_sent_to_models_that_support_it, test_endless_reporting_is_stopped, test_stuck_and_exit_interviews, test_false_completion_is_refused,
              test_reaching_done_page_completes):
        t()
        print("PASS", t.__name__)
