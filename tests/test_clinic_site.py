"""Checks that every planted bug on the clinic site is really there, and that each task can still be finished.
No model is called.

    python tests/test_clinic_site.py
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
from score_run import BUGS_BY_SITE, one_item_model  # noqa: E402

from personatest.__main__ import CLINIC_SCENARIOS, CLINIC_SETUP, serve_demo  # noqa: E402
from personatest.agent import PersonaRun, system_prompt  # noqa: E402
from personatest.browser import ActionError, BrowserSession  # noqa: E402
from personatest.personas import GENERIC, PERSONAS  # noqa: E402

BASE = serve_demo(8793, "clinic").rsplit("/", 1)[0]


def find(br: BrowserSession, text: str) -> int:
    for e in br.elements.values():
        if text.lower() in f"{e['text']} {e['name']}".lower():
            return e["id"]
    raise AssertionError(f"No element matching {text!r}; have {[(e['role'], e['text'] or e['name']) for e in br.elements.values()]}")


def act(br: BrowserSession, name: str, target: str | None = None, **args) -> str:
    if target:
        eid = find(br, target)
        for _ in range(4):
            if br.persona.screen_reader or br.elements[eid]["inViewport"]:
                break
            br.act("scroll", {"direction": "down"})
            br.observe()
            eid = find(br, target)
        args["element_id"] = eid
    try:
        return br.act(name, args)
    finally:
        br.observe()


def fill(br: BrowserSession, dob: str) -> None:
    for field, value in (("full name", "Asha Verma"), ("Date of birth", dob), ("Mobile", "+91 98450 12345")):
        act(br, "type_text", field, text=value)


def test_whole_journey_and_the_bugs_on_the_way():
    with BrowserSession(PERSONAS["power_user"]) as br:
        br.goto(f"{BASE}/index.html")
        text = br.page.inner_text("body")
        br.observe()
        assert "Otorhinolaryngology" in text and "ear" not in text.lower().split(), "C1"
        assert "booking fee" not in text.lower(), "C10: nothing warns about the fee here"
        act(br, "click", "Meera Nair")

        assert "Fri 15 Jan" not in br.page.inner_text("body"), "C3: Friday is hidden"
        arrow = next(e for e in br.elements.values() if e["text"] == "[icon]")
        assert arrow["name"] == "", "C3: the arrow has no name"
        br.act("click", {"element_id": arrow["id"]})
        br.observe()
        act(br, "click", "Fri 15 Jan")
        act(br, "click", "10:00 am")
        assert br.page.inner_text("#picked") == "", "C2: a full time does nothing"
        act(br, "click", "11:00 am")
        assert "11:00 am" in br.page.inner_text("#picked")
        act(br, "click", "Continue")
        assert br.page.url.endswith("details.html")

        assert br.page.is_checked("#plus"), "C4"
        fill(br, "14/03/1990")
        act(br, "click", "Continue")
        assert br.page.url.endswith("details.html") and br.page.inner_text("#err") == "", "C7: silent grey button"
        act(br, "click", "I agree")
        act(br, "click", "Continue")
        assert br.page.inner_text("#err") == "Enter a valid date of birth.", "C5: no format given"
        assert [br.page.input_value(f) for f in ("#pname", "#dob", "#phone")] == ["", "", ""], "C6"
        assert "off" in br.page.get_attribute("#go", "class"), "C6: the terms tick is gone too"

        fill(br, "03/14/1990")
        act(br, "click", "I agree")
        act(br, "click", "Continue")
        assert br.page.url.endswith("review.html")
        assert "booking fee" in br.page.inner_text(".fee") and "1248" in br.page.inner_text(".total"), "C10 and C4"
        act(br, "click", "Confirm")
        assert br.page.url.endswith("booked.html")


def test_screen_reader_cannot_reach_the_terms_box():
    with BrowserSession(PERSONAS["screen_reader"], init_script=CLINIC_SETUP) as br:
        br.goto(f"{BASE}/details.html")
        br.observe()
        assert not [e for e in br.elements.values() if "agree" in e["name"].lower()], "C8"
        assert [e["name"] for e in br.elements.values() if e["role"] == "text box"] == ["Patient's full name", "Date of birth", "Mobile number"]
        br.goto(f"{BASE}/doctor.html?id=ent")
        assert "(unlabeled)" in br.observe().text, "C3"


def test_chat_covers_the_button_on_phones_only():
    for key, covered in (("impatient_mobile", True), ("power_user", False)):
        with BrowserSession(PERSONAS[key], init_script=CLINIC_SETUP) as br:
            for page, button in (("doctor.html?id=ent", "Continue"), ("details.html", "Continue"), ("review.html", "Confirm")):
                br.goto(f"{BASE}/{page}")
                br.observe()
                try:
                    act(br, "click", button)
                    blocked = False
                except ActionError as e:
                    blocked = "covering" in str(e)
                assert blocked == covered, (key, page)
            if covered:  # it can be hidden, so the task stays possible
                act(br, "click", "Hide chat")
                act(br, "click", "Confirm")
                assert br.page.url.endswith("booked.html")


def test_axe_finds_exactly_the_rule_based_bugs():
    run, raw, labels = run_axe(BASE, "clinic")
    assert set(labels) == {"C3", "C10"}, labels
    assert len(run.issues) == 2, [i.title for i in run.issues]  # the site has no accidental violations
    assert len(raw) == 14, "7 states on 2 screen sizes"


def test_answer_key_and_prompts():
    bugs = BUGS_BY_SITE["clinic"]
    assert [b["id"] for b in bugs] == [f"C{n}" for n in range(1, 11)]
    assert sum(b["visible_on_desktop"] for b in bugs) == 8, "the plain agents must be able to see most of them"
    # Neither the prompts nor the tasks may hint at the answer key.
    said = " ".join([system_prompt(p) for p in (*PERSONAS.values(), GENERIC)] + [s["task"] for s in CLINIC_SCENARIOS.values()]).lower()
    for hint in ("mm/dd", "month first", "chat", "membership", "booking fee", "ticked", " ent ", "nose", "arrow", "already full"):
        assert hint not in said, hint


def test_scoring_uses_the_right_site():
    def saved(site, labels):
        d = Path(tempfile.mkdtemp())
        run = PersonaRun("senior", "s", "", outcome="gave_up").to_dict()
        run["issues"] = [{"id": "senior#1", "title": "t", "what_happened": "w"}]
        (d / "run.json").write_text(json.dumps({"provider": "ollama", "model": "m", "runs": [run], "findings": None, **site}))
        (d / "labels.json").write_text(json.dumps(labels))
        return score(d)
    clinic, old = saved({"site": "clinic"}, {"C5": ["senior#1"]}), saved({}, {"B8": ["senior#1"]})
    assert (clinic["reported"], old["reported"], old["site"]) == (1, 1, "shop")
    assert "Date of birth" in tables([clinic]) and "Vague error" in tables([old])
    try:
        tables([clinic, old])
        raise AssertionError("two sites cannot share one table")
    except SystemExit:
        pass
    assert one_item_model(("C1",))(quote="", reasoning="", bug="C1").bug == "C1"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
