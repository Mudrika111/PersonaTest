"""Checks the browser layer and the demo shop's planted bugs without calling
any model: a scripted "user" walks through the checkout.

    python tests/test_browser_flow.py      (or: pytest tests)
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from personatest.__main__ import serve_demo  # noqa: E402
from personatest.agent import Issue, PersonaRun, Step  # noqa: E402
from personatest.browser import ActionError, BrowserSession  # noqa: E402
from personatest.personas import PERSONAS  # noqa: E402
from personatest.report import write_report  # noqa: E402
from personatest.summarize import Finding, Findings  # noqa: E402

BASE = serve_demo(8799).rsplit("/", 1)[0]


def find(br: BrowserSession, text: str, role: str | None = None) -> int:
    for e in br.elements.values():
        label = f"{e['text']} {e['name']} {e['placeholder']}"
        if text.lower() in label.lower() and (role is None or e["role"] == role):
            return e["id"]
    raise AssertionError(f"No element matching {text!r}; have {[(e['id'], e['role'], e['text'] or e['name']) for e in br.elements.values()]}")


def act(br: BrowserSession, name: str, **args) -> str:
    result = br.act(name, args)
    br.observe()
    return result


def scroll_until_visible(br: BrowserSession, text: str) -> int:
    for _ in range(6):
        try:
            eid = find(br, text)
            if br.elements[eid]["inViewport"]:
                return eid
        except AssertionError:
            pass
        act(br, "scroll", direction="down")
    raise AssertionError(f"{text!r} never came into view")


def test_sighted_checkout_and_planted_bugs():
    with BrowserSession(PERSONAS["power_user"]) as br:
        br.goto(f"{BASE}/index.html")
        act(br, "wait", seconds=4)

        # B7: the popup blocks the page, so clicking a product fails.
        product = find(br, "Cotton T-Shirt - Blue")
        try:
            br.act("click", {"element_id": product})
            raise AssertionError("popup should have blocked the click")
        except ActionError as e:
            assert "covering" in str(e)
        br.observe()
        act(br, "click", element_id=find(br, "\u00d7"))
        act(br, "click", element_id=find(br, "Cotton T-Shirt - Blue"))
        assert "product.html?id=1" in br.page.url

        # B10: Add to bag without a size silently does nothing.
        act(br, "click", element_id=find(br, "Add to bag"))
        assert br.page.evaluate("JSON.parse(localStorage.getItem('cart') || '[]').length") == 0

        # B9 (for sighted users the div still works): pick M, then add.
        act(br, "click", element_id=find(br, "M", role="clickable div"))
        act(br, "click", element_id=find(br, "Add to bag"))
        assert br.page.evaluate("JSON.parse(localStorage.getItem('cart')).length") == 1

        # B1: icon-only cart; its only text is now the badge count "1".
        act(br, "click", element_id=find(br, "1", role="button"))
        assert br.page.url.endswith("cart.html")
        act(br, "click", element_id=find(br, "Proceed to remittance"))
        assert br.page.url.endswith("checkout.html")

        act(br, "type_text", element_id=find(br, "Full name"), text="Neha Gupta", press_enter=False)
        act(br, "type_text", element_id=find(br, "Mobile number"), text="+91 98450 12345", press_enter=False)
        act(br, "type_text", element_id=find(br, "Address"), text="Flat 5, Indiranagar, Bengaluru", press_enter=False)
        act(br, "type_text", element_id=scroll_until_visible(br, "Pincode"), text="560038", press_enter=False)
        act(br, "select_option", element_id=scroll_until_visible(br, "Select"), option="COD")
        act(br, "click", element_id=scroll_until_visible(br, "Execute order"))

        # B4 + B8: valid-looking phone rejected; vague error at the top.
        assert br.page.url.endswith("checkout.html")
        assert br.page.inner_text("#err") == "Invalid input"

        act(br, "type_text", element_id=scroll_until_visible(br, "Mobile number"), text="9845012345", press_enter=False)
        act(br, "click", element_id=scroll_until_visible(br, "Execute order"))
        assert br.page.url.endswith("success.html"), br.page.url


def test_screen_reader_cannot_reach_sizes():
    with BrowserSession(PERSONAS["screen_reader"]) as br:
        br.goto(f"{BASE}/product.html?id=1")
        obs = br.observe()
        assert obs.image is None
        roles = [(e["role"], e["name"]) for e in br.elements.values()]
        assert not any(r.startswith("clickable") for r, _ in roles), roles  # B9: no size controls
        assert ("button", "") in roles  # B1: unlabeled cart button
        assert "Add to bag" in obs.text
        assert "(unlabeled)" in obs.text


def test_mobile_slow_network():
    with BrowserSession(PERSONAS["impatient_mobile"]) as br:
        br.goto(f"{BASE}/index.html")
        obs = br.observe()
        assert obs.image is not None
        assert br.page.viewport_size["width"] == 390
        act(br, "wait", seconds=5)
        act(br, "click", element_id=find(br, "\u00d7"))  # tap works on touch devices
        find(br, "Cotton T-Shirt - Blue")


def test_report_renders():
    out = Path(tempfile.mkdtemp())
    (out / "senior").mkdir()
    shot = out / "senior" / "step_01.jpg"
    shot.write_bytes(b"")
    run = PersonaRun("senior", "Kamala, 67", "First-time online shopper", outcome="gave_up",
                     summary="I could not find where to pay.",
                     steps=[Step(1, "click", {"element_id": 3}, "What is this bag picture?", 6, "Clicked.", "http://x", str(shot))],
                     issues=[Issue("senior#1", "Unclear icon", "The bag icon has no word.", "major", "clarity", 1, None)])
    findings = Findings(overall_summary="Hard for first-time users.", findings=[
        Finding(title="Icon-only cart", severity="major", category="clarity", personas_affected=["senior"],
                evidence=["senior#1"], what_happens="Users can't find the cart.", recommendation="Add the word 'Cart'.")])
    html = write_report(out, "http://x", "Buy a shirt", "claude-opus-5-5", [run], findings).read_text(encoding="utf-8")
    assert "Kamala, 67" in html and "Icon-only cart" in html and "senior/step_01.jpg" in html



def test_scenarios_start_with_item_in_bag():
    from personatest.__main__ import BAG_SETUP, DEMO_SCENARIOS
    assert set(DEMO_SCENARIOS) == {"shop", "bag", "checkout"}
    with BrowserSession(PERSONAS["power_user"], init_script=BAG_SETUP) as br:
        br.goto(f"{BASE}/index.html")
        br.page.wait_for_timeout(1600)
        assert not br.page.is_visible("#popup"), "the bag scenarios should skip the discount popup"
        br.goto(f"{BASE}/cart.html")
        text = br.page.inner_text("body")
        assert "Cotton T-Shirt" in text and "Size M" in text, text[:400]
        # the setup runs once per session: an emptied bag stays empty
        br.page.evaluate("localStorage.setItem('cart', '[]')")
        br.goto(f"{BASE}/cart.html")
        assert "Your bag is empty" in br.page.inner_text("body")


def test_go_back_stays_on_site_and_dropdown_shows_choice():
    from personatest.__main__ import BAG_SETUP
    for key in ("power_user", "screen_reader"):
        with BrowserSession(PERSONAS[key], init_script=BAG_SETUP) as br:
            br.goto(f"{BASE}/checkout.html")
            br.observe()
            # a session that starts on this page has nowhere to go back to: it must not land on a blank tab
            assert "no previous page" in br.act("go_back", {})
            assert br.page.url.endswith("checkout.html"), br.page.url
            obs = br.observe()
            sel = next(e for e in br.elements.values() if e["role"] == "dropdown")
            act(br, "select_option", element_id=sel["id"], option="COD")
            obs = br.observe()
            sel = next(e for e in br.elements.values() if e["role"] == "dropdown")
            # the persona must see the chosen option by its name, not the hidden value "cod"
            assert sel["value"] == "COD", sel
            assert "'COD'" in obs.text, obs.text[:600]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
