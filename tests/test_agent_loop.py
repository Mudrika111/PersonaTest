"""Runs the real agent loop against a fake, local Messages API that replays a
scripted conversation. Checks that requests are well-formed (tools, images,
echoed thinking blocks, the patience warning, the exit interview) without spending money.

    python tests/test_agent_loop.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import anthropic  # noqa: E402

from personatest.__main__ import serve_demo  # noqa: E402
from personatest.agent import PersonaAgent  # noqa: E402
from personatest.backends import ClaudeBackend  # noqa: E402
from personatest.personas import Persona  # noqa: E402

SITE = serve_demo(8798)
REQUESTS: list[dict] = []

SCRIPT = [
    {"name": "report_issue", "input": {"title": "Silent spinner", "what_happened": "Only a spinning circle, no text.", "severity": "minor", "category": "feedback", "element_id": 0}},
    {"name": "wait", "input": {"seconds": 4, "thought": "Let me wait.", "frustration": 3}},
    {"name": "scroll", "input": {"direction": "down", "thought": "Anything below?", "frustration": 4}},
    {"name": "scroll", "input": {"direction": "up", "thought": "Back up.", "frustration": 5}},
    {"name": "wait", "input": {"seconds": 1, "thought": "Hmm.", "frustration": 6}},
    {"name": "finish", "input": {"outcome": "gave_up", "summary": "Too slow for me."}},
    # exit interview after giving up: the persona has nothing new to add
    {"name": "finish", "input": {"outcome": "gave_up", "summary": "Nothing new."}},
]


class FakeAPI(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        REQUESTS.append(body)
        step = SCRIPT[len(REQUESTS) - 1]
        msg = {
            "id": f"msg_{len(REQUESTS)}", "type": "message", "role": "assistant", "model": body["model"],
            "content": [
                {"type": "thinking", "thinking": "", "signature": f"sig{len(REQUESTS)}"},
                {"type": "tool_use", "id": f"toolu_{len(REQUESTS)}", "name": step["name"], "input": step["input"]},
            ],
            "stop_reason": "tool_use", "stop_sequence": None,
            "usage": {"input_tokens": 1000, "output_tokens": 50, "cache_read_input_tokens": 500, "cache_creation_input_tokens": 0},
        }
        out = json.dumps(msg).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def test_agent_loop_requests():
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeAPI)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = anthropic.Anthropic(api_key="test", base_url=f"http://127.0.0.1:{server.server_address[1]}", max_retries=0)
    persona = Persona(key="tester", name="Test, 30", tagline="t", description="A tester.", details={"name": "T"}, max_steps=7)
    out = Path(tempfile.mkdtemp())
    run = PersonaAgent(lambda: ClaudeBackend(client, "claude-opus-5-5", "medium"), log=lambda *_: None).run(persona, SITE, "Buy a shirt", out)

    assert run.error is None, run.error
    assert run.outcome == "gave_up" and run.summary == "Too slow for me."
    assert [s.action for s in run.steps] == ["wait", "scroll", "scroll", "wait"]
    assert len(run.issues) == 1 and run.issues[0].id == "tester#1"
    assert run.model_calls == 7 and run.cost_usd > 0
    assert (out / "tester" / "step_01.jpg").stat().st_size > 1000

    first, last = REQUESTS[0], REQUESTS[-1]
    assert first["model"] == "claude-opus-5-5" and first["fallbacks"] == "default"
    assert first["tool_choice"] == {"type": "auto", "disable_parallel_tool_use": True}
    assert first["output_config"] == {"effort": "medium"}
    assert all(t.get("strict") for t in first["tools"])
    assert first["messages"][0]["content"][1]["type"] == "image"
    # thinking blocks are echoed back unchanged
    assert last["messages"][1]["content"][0] == {"type": "thinking", "thinking": "", "signature": "sig1"}
    # each action's result carries a fresh screenshot
    wait_result = REQUESTS[2]["messages"][4]["content"][0]
    assert wait_result["type"] == "tool_result" and wait_result["content"][1]["type"] == "image"
    # with 3 actions left, the operator's patience warning is added as a mid-conversation system message
    assert any(m["role"] == "system" and "3 actions" in m["content"] for m in last["messages"])
    # after giving up, the persona is asked why, also as a system message, and the summary is kept
    assert last["messages"][-1]["role"] == "system" and "leaving without finishing" in last["messages"][-1]["content"]
    server.shutdown()


if __name__ == "__main__":
    test_agent_loop_requests()
    print("PASS test_agent_loop_requests")
