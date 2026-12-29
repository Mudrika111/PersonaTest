"""W3C's demo site as it is served for testing: nothing gives the version away, the problems are really there, and the
survey answers like the original. Skipped if the archive is not downloaded (python -m personatest.w3c_site).

    python tests/test_w3c_site.py
"""

from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))

from personatest import w3c_site  # noqa: E402
from personatest.__main__ import W3C_SCENARIOS, serve_demo  # noqa: E402
from personatest.browser import BrowserSession  # noqa: E402
from personatest.personas import PERSONAS  # noqa: E402

VERSIONS = ("before", "after")
FULL = {"res": "2", "cc": "9", "t": "mr", "n": "Arjun <Mehta>", "em": "reader@example.com", "ev": "reader@example.com"}


def test_answer_key():
    key = json.loads((ROOT / "evals" / "w3c_problems.json").read_text(encoding="utf-8"))
    assert [p["id"] for p in key] == [f"W{n}" for n in range(1, 36)]
    assert {g: sum(p["noticed_by"] == g for p in key) for g in ("look", "listen", "code")} == {"look": 11, "listen": 21, "code": 3}
    for s in W3C_SCENARIOS.values():
        assert not re.search("accessib|problem|screen reader|label|contrast", s["task"], re.I), "tasks give no hints"


def test_form_rules():
    err = w3c_site.survey_errors
    assert err({}) == {"park", "city"} and err({"res": "2", "cc": "0"}) == {"city"}
    assert err({"res": "2", "cc": "9", "n": "", "em": "", "ev": ""}) == set(), "the newsletter is optional"
    assert err(FULL) == set()
    assert err({**FULL, "n": ""}) == {"name"} and err({k: v for k, v in FULL.items() if k != "t"}) == {"title"}
    assert err({**FULL, "em": "nonsense"}) == {"mail", "match"} and err({**FULL, "ev": "other@example.com"}) == {"match"}


def test_form_answers():
    every = [{}, {"n": "A"}, {**FULL, "em": "x"}, {**FULL, "ev": "x"}, {**FULL, "n": ""}, {k: v for k, v in FULL.items() if k != "t"}]
    for v in VERSIONS:
        for form in every:
            assert w3c_site.answer_survey(v, form, w3c_site.survey_errors(form))
    before = w3c_site.answer_survey("before", {"n": "A"}, w3c_site.survey_errors({"n": "A"}))
    assert before.count('color="red"') == 3 and "No title provided" in before and "Incorrect eMail" not in before
    after = w3c_site.answer_survey("after", {**FULL, "cc": "0"}, {"city"})
    assert "following 1 problem:" in after and 'value="Arjun &lt;Mehta&gt;"' in after and "Submission Failed" in after
    assert re.search(r'id="cp" value="2" checked', after), "answers are kept"


def test_nothing_gives_the_version_away():
    for port, v in zip((8821, 8822), VERSIONS):
        base = serve_demo(port, f"w3c-{v}").rsplit("/", 1)[0]
        for name in w3c_site.PAGES:
            text = urllib.request.urlopen(f"{base}/{name}.html").read().decode()
            assert not re.search(r"(in)?accessible|annotat|reports/|https?://(?!www\.w3\.org/TR)|/before/|/after/", text, re.I), (v, name)
        for hidden in ("reports/home.html", "annotated/home.html", "template.html", "../before/home.html", "../Overview.html/x"):
            try:
                urllib.request.urlopen(f"{base}/{hidden}")
                raise AssertionError(f"{hidden} can be reached")
            except urllib.error.HTTPError as e:
                assert e.code == 404


def test_both_teams_can_finish_the_survey():
    """Fills in the form through the browser layer, the way the agents do."""
    for port, v in zip((8823, 8824), VERSIONS):
        base = serve_demo(port, f"w3c-{v}").rsplit("/", 1)[0]
        for key in ("power_user", "screen_reader", "impatient_mobile"):
            with BrowserSession(PERSONAS[key]) as br:
                br.goto(f"{base}/survey.html")
                br.observe()
                number = {sel: br.page.locator(sel).first.get_attribute("data-pt-id") for sel in (
                    'input[value="2"]', 'select[name="cc"]', 'input[value="mrs"]', "#n", "#em", "#ev", "#submit")}
                assert all(number.values()), (v, key, number)
                n = {k: int(x) for k, x in number.items()}
                br.act("click", {"element_id": n['input[value="2"]']})
                br.act("select_option", {"element_id": n['select[name="cc"]'],
                                         "option": "India, New Delhi" if v == "before" else "New Delhi, India"})
                br.act("click", {"element_id": n['input[value="mrs"]']})
                for box, text in (("#n", "Neha Gupta"), ("#em", "reader@example.com"), ("#ev", "reader@example.com")):
                    br.act("type_text", {"element_id": n[box], "text": text})
                br.act("click", {"element_id": n["#submit"]})
                br.observe()  # waits for a slow connection, as the agent loop does
                assert W3C_SCENARIOS["survey"]["done"] in br.page.url, (v, key, br.page.url)


def test_problems_are_there_and_repaired():
    from axe_baseline import run_axe
    found = {}
    for port, v in zip((8825, 8826), VERSIONS):
        base = serve_demo(port, f"w3c-{v}").rsplit("/", 1)[0]
        found[v] = run_axe(base, f"w3c-{v}")[2]
    assert set(found["before"]) == {"W2", "W7", "W21", "W26", "W31", "W32", "W34"}, found["before"]
    assert set(found["after"]) == {"W32"}, found["after"]
    with BrowserSession(PERSONAS["screen_reader"]) as br:
        br.goto("http://127.0.0.1:8825/citylights/tickets.html")
        offers = br.page.locator('p:nth-child(1) > img[border="0"]')
        assert offers.count() == 1 and "headline_ticket_offers" in offers.get_attribute("src"), "axe's W21"
        assert br.page.locator('img[alt="music line phone number"]').count() and br.page.locator("text=1234").count() == 0
        br.goto("http://127.0.0.1:8826/citylights/news.html")
        assert br.page.evaluate("[...document.images].every(i => i.naturalWidth > 0)"), "all pictures load"


if __name__ == "__main__":
    if not w3c_site.ARCHIVE.exists():
        print("skipped: W3C's archive is not downloaded (python -m personatest.w3c_site)")
        raise SystemExit
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok:", name)
