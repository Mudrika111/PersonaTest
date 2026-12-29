"""Long pages and long lists: the screen reader reads in parts, and nothing is cut off silently. No model is called.

    python tests/test_long_pages.py
"""

from __future__ import annotations

import functools
import sys
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from personatest.browser import SR_PART_CHARS, ActionError, BrowserSession, _parts  # noqa: E402
from personatest.personas import PERSONAS  # noqa: E402


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


tmp = tempfile.TemporaryDirectory()
ROOT = Path(tmp.name)
story = "".join(f"<p>Sentence number {n} of a long story that goes on and on.</p>" for n in range(300))
cities = "".join(f"<option>Country {n}, City {n}</option>" for n in range(60)) + "<option>India, New Delhi</option>"
(ROOT / "long.html").write_text(f"""<title>Long</title><a href="#end">Skip to the end</a><a href="short.html">Short</a>
<a href="long.html">Again</a>{story}<h2 id="end">The very end</h2><select aria-label="City">{cities}</select>""", encoding="utf-8")
(ROOT / "short.html").write_text("""<title>Short</title><p>Only this.</p>
<select aria-label="Size"><option>S</option><option>M</option></select>""", encoding="utf-8")
server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(ROOT)))
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{server.server_port}"


def link(br: BrowserSession, name: str) -> dict:
    return {"element_id": next(i for i, e in br.elements.items() if name in e["name"])}


def test_parts_lose_nothing():
    text = "\n".join(["a" * 50, "", "b" * 250, "c"] * 40)
    parts = _parts(text, 100)
    assert max(map(len, parts)) <= 100
    assert "".join(parts).replace("\n", "") == text.replace("\n", "")
    assert _parts("short\ntext", 100) == ["short\ntext"] and _parts("", 100) == [""]


def test_screen_reader_hears_a_long_page_in_parts():
    with BrowserSession(PERSONAS["screen_reader"]) as br:
        br.goto(f"{BASE}/long.html")
        heard = [br.observe().text]
        assert "You are hearing part 1 of" in heard[0] and "number 299 " not in heard[0]
        assert br.act("scroll", {"direction": "up"}) == "You are already at the start of the page."
        for n in range(2, br.sr_parts + 1):
            assert br.act("scroll", {"direction": "down"}) == f"Your screen reader moves on to part {n} of {br.sr_parts}."
            heard.append(br.observe().text)
        assert br.act("scroll", {"direction": "down"}) == "You are already at the end of the page."
        assert all(any(f"number {n} of" in h for h in heard) for n in range(300)), "every sentence is heard"
        assert max(map(len, heard)) < SR_PART_CHARS + 3000

        br.act("click", link(br, "Again"))  # a fresh page starts at the top, even at the same address
        br.observe()
        assert br.sr_part == 0
        br.act("click", link(br, "Skip to the end"))
        assert "The very end" in br.observe().text and br.sr_part == br.sr_parts - 1, "a skip link jumps"
        br.act("scroll", {"direction": "up"})
        br.observe()
        assert br.sr_part == br.sr_parts - 2, "and can be left again"

        br.act("click", link(br, "Short"))
        text = br.observe().text
        assert "Only this." in text and "hearing part" not in text
        assert "already reads the whole page" in br.act("scroll", {"direction": "down"})


def test_long_lists():
    for key in ("screen_reader", "power_user"):
        with BrowserSession(PERSONAS[key]) as br:
            br.goto(f"{BASE}/long.html")
            br.page.evaluate("window.scrollTo(0, 1e6)")
            text = br.observe().text
            assert 'and 41 more, up to "India, New Delhi"' in text, text[-900:]
            city = next(i for i, e in br.elements.items() if e["options"])
            try:
                br.act("select_option", {"element_id": city, "option": "New Delhi"})
                raise AssertionError("should not match")
            except ActionError as e:
                assert "you see: India, New Delhi" in str(e)
            assert "Selected" in br.act("select_option", {"element_id": city, "option": "India, New Delhi"})
            br.goto(f"{BASE}/short.html")
            assert "more, up to" not in br.observe().text
            try:
                br.act("select_option", {"element_id": next(i for i, e in br.elements.items() if e["options"]), "option": "XL"})
                raise AssertionError("should not match")
            except ActionError as e:
                assert str(e) == "There is no option 'XL' in that list.", e


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok:", name)
