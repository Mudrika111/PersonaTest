"""Checks the two evaluation baselines and the comparison, without calling a model.

    python tests/test_baselines.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))

from axe_baseline import run_axe  # noqa: E402
from compare import score, tables  # noqa: E402

from personatest.__main__ import serve_demo  # noqa: E402
from personatest.agent import EXIT_QUESTION, STUCK_QUESTION, PersonaAgent, PersonaRun, plain, system_prompt  # noqa: E402
from personatest.backends import Result, ToolCall, Usage  # noqa: E402
from personatest.personas import GENERIC, GENERIC_TEAM, PERSONAS, get_personas  # noqa: E402

BASE = serve_demo(8794).rsplit("/", 1)[0]


class ScriptedBackend:
    """Replays fixed actions and remembers every instruction it was given."""

    def __init__(self, script):
        self.script, self.said, self.usage = list(script), [], Usage()

    def start(self, system, task, observation, image):
        self.said += [system, task]
        self.image = image

    def decide(self):
        name, args = self.script.pop(0)
        return [ToolCall("x", name, args)], None

    def ask(self, question):
        self.said.append(question)
        return self.decide()

    def add_results(self, results: list[Result]):
        pass

    def nudge(self, text):
        self.said.append(text)

    warn = nudge


def test_axe_finds_exactly_the_rule_based_bugs():
    run, raw, labels = run_axe(BASE)
    assert set(labels) == {"B1", "B2", "B3"}, labels
    assert len(raw) == 16, "8 states on 2 screen sizes"
    assert len({i.title for i in run.issues}) == len(run.issues), "a repeated violation must be one issue"


def test_generic_is_a_baseline_not_a_persona():
    assert get_personas("generic") == [GENERIC]
    assert GENERIC.key not in {p.key for p in get_personas("all")}
    assert GENERIC.max_steps == max(p.max_steps for p in PERSONAS.values())
    try:
        get_personas("senior,generic")
        raise AssertionError("mixing the baseline with personas should be refused")
    except SystemExit as e:
        assert "on its own" in str(e)


def test_equal_budget_team_matches_the_personas():
    team = get_personas("generic5")
    assert team == GENERIC_TEAM and len({p.key for p in team}) == len(PERSONAS)
    for g, p in zip(team, PERSONAS.values()):
        assert (g.max_steps, g.details) == (p.max_steps, p.details)
        assert (g.role_play, g.screen_reader, g.is_mobile, g.network, g.viewport) == (False, False, False, None, GENERIC.viewport)
        assert p.description not in system_prompt(g) and p.name.split(",")[0] not in system_prompt(g)
    try:
        get_personas("senior,generic5")
        raise AssertionError("mixing the baseline with personas should be refused")
    except SystemExit as e:
        assert "--personas generic5" in str(e)


def test_generic_agent_is_never_told_to_role_play():
    wait = ("wait", {"seconds": 1, "thought": "", "frustration": 0})
    issue = ("report_issue", {"title": "Stuck", "what_happened": "x", "severity": "major", "category": "clarity", "element_id": 0})
    # 4 equal actions trigger the "stuck" question; giving up triggers the exit question.
    other = ("report_issue", {**issue[1], "title": "Nothing told me what to do next"})
    script = [wait] * 4 + [issue, ("finish", {"outcome": "gave_up", "summary": "s"}), other]
    backend = ScriptedBackend(script)
    run = PersonaAgent(lambda: backend, log=lambda *_: None).run(GENERIC, f"{BASE}/cart.html", "Look", Path(tempfile.mkdtemp()))
    assert run.error is None, run.error
    assert [i.source for i in run.issues] == ["stuck", "exit"]
    assert backend.image is not None, "the baseline sees screenshots like the sighted personas"
    text = " ".join(backend.said).lower()
    for phrase in ("this person", "real person in a usability", "in character", "their own words", "role-play", "they "):
        assert phrase not in text, phrase
    # Nor may the prompt hint at the answer key.
    for hint in ("popup", "placeholder", "spinner", "remittance", "contrast", "phone format"):
        assert hint not in system_prompt(GENERIC).lower(), hint


def test_persona_wording_is_unchanged():
    p = PERSONAS["senior"]
    assert plain(STUCK_QUESTION, p) == STUCK_QUESTION and plain(EXIT_QUESTION, p) == EXIT_QUESTION
    assert "You are role-playing a real person" in system_prompt(p)


def _write_run(key: str, provider: str, labels: dict | None, judge: dict | None = None) -> Path:
    d = Path(tempfile.mkdtemp())
    run = PersonaRun(key, key, "", outcome="gave_up").to_dict()
    run["issues"] = [{"id": f"{key}#1", "title": "t", "what_happened": "w"}]
    finding = {"title": "f", "what_happens": "w", "personas_affected": [key]}
    (d / "run.json").write_text(json.dumps({"provider": provider, "model": "m", "runs": [run], "findings": {"findings": [finding]}}))
    if labels is not None:
        (d / "labels.json").write_text(json.dumps(labels))
    if judge is not None:
        (d / "eval.json").write_text(json.dumps({"matches": judge}))
    return d


def test_compare_counts_and_prefers_labels():
    s = score(_write_run("generic", "ollama", {"B1": ["generic#1"], "B2": ["F1"], "B4": []}, judge={"B9": ["F1"]}))
    assert (s["reported"], s["found"], s["source"]) == (1, 2, "labels")
    assert (s["cells"]["B1"], s["cells"]["B2"], s["cells"]["B4"], s["cells"]["B9"]) == ("R", "m", "", "")
    assert score(_write_run("senior", "ollama", None, judge={"B9": ["F1"]}))["source"] == "judge only"
    assert "Single generic agent" in tables([s])


def test_compare_refuses_bad_or_missing_scores():
    for d, msg in ((_write_run("generic", "ollama", {"B1": ["generic#7"]}), "generic#7"),
                   (_write_run("generic", "ollama", None), "not scored yet")):
        try:
            score(d)
            raise AssertionError("should have stopped")
        except SystemExit as e:
            assert msg in str(e), e


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
