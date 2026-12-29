"""Browser layer: turns a live web page into what a persona can perceive,
and turns the persona's decisions into real clicks and keystrokes.

Sighted personas get a screenshot with numbered tags on every clickable
element ("set-of-marks" prompting). The screen-reader persona gets no
image at all: only the accessibility tree and the controls a screen reader
can reach, named by their accessible names.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from playwright.sync_api import Error as PWError
from playwright.sync_api import TimeoutError as PWTimeout
from playwright.sync_api import sync_playwright

from .personas import Persona

MAX_ELEMENTS = 120
SR_PART_CHARS = 6000  # how much of a page the screen reader reads per turn
MOBILE_UA = (
    "Mozilla/5.0 (Linux; Android 11; Redmi 9A) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
)

OBSERVE_JS = r"""
(opts) => {
  document.querySelectorAll('[data-pt-id]').forEach(e => e.removeAttribute('data-pt-id'));
  const NATIVE = 'a[href], button, input:not([type=hidden]), select, textarea, summary, ' +
    '[role=button], [role=link], [role=checkbox], [role=radio], [role=tab], [role=menuitem], ' +
    '[role=option], [role=switch], [contenteditable=true]';

  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const isVisible = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    const s = getComputedStyle(el);
    return !(s.visibility === 'hidden' || s.display === 'none' || parseFloat(s.opacity) === 0);
  };
  const hiddenFromAT = (el) => el.closest('[aria-hidden=true], [inert]') !== null;

  // Approximation of the accessible name a screen reader would announce.
  const accName = (el) => {
    const al = clean(el.getAttribute('aria-label'));
    if (al) return al;
    const lb = el.getAttribute('aria-labelledby');
    if (lb) {
      const t = clean(lb.split(/\s+/).map(id => (document.getElementById(id) || {}).innerText || '').join(' '));
      if (t) return t;
    }
    if (el.id) {
      const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (l && clean(l.innerText)) return clean(l.innerText);
    }
    const wrap = el.closest('label');
    if (wrap && clean(wrap.innerText)) return clean(wrap.innerText);
    if (el.tagName === 'INPUT' && ['submit', 'button'].includes(el.type) && el.value) return el.value;
    const txt = clean(el.innerText);
    if (txt) return txt.slice(0, 80);
    const img = el.querySelector('img[alt]');
    if (img && clean(img.alt)) return clean(img.alt);
    // Browsers fall back to title, then placeholder, as the accessible name.
    return clean(el.getAttribute('title')) || clean(el.getAttribute('placeholder'));
  };

  // What a sighted person would read on or in the element.
  const visibleText = (el) => {
    const tag = el.tagName.toLowerCase();
    if (tag === 'input' || tag === 'textarea') return '';
    const txt = clean(el.innerText);
    if (txt) return txt.slice(0, 60);
    const img = el.querySelector('img');
    if (img) return '[image]';
    if (el.querySelector('svg')) return '[icon]';
    return '';
  };

  let candidates = Array.from(document.querySelectorAll(NATIVE));
  if (!opts.semanticOnly) {
    // Sighted users also click things that merely look clickable.
    const extra = Array.from(document.querySelectorAll('body *')).filter(el => {
      if (el.matches(NATIVE) || el.closest(NATIVE)) return false;
      const pointer = getComputedStyle(el).cursor === 'pointer' || el.hasAttribute('onclick');
      if (!pointer) return false;
      const p = el.parentElement;
      return !(p && p !== document.body && getComputedStyle(p).cursor === 'pointer');
    });
    candidates = candidates.concat(extra);
  }
  candidates.sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) ? -1 : 1);

  const vh = window.innerHeight, vw = window.innerWidth;
  const out = [];
  for (const el of candidates) {
    if (out.length >= opts.max) break;
    if (!isVisible(el)) continue;
    if (opts.semanticOnly && hiddenFromAT(el)) continue;
    const r = el.getBoundingClientRect();
    const id = out.length + 1;
    el.setAttribute('data-pt-id', String(id));
    const tag = el.tagName.toLowerCase();
    let role = el.getAttribute('role');
    if (!role) {
      if (tag === 'a') role = 'link';
      else if (tag === 'button') role = 'button';
      else if (tag === 'select') role = 'dropdown';
      else if (tag === 'textarea') role = 'text box';
      else if (tag === 'input') role = ({checkbox: 'checkbox', radio: 'radio', submit: 'button', button: 'button'})[el.type] || 'text box';
      else role = 'clickable ' + tag;
    }
    let options = [];
    if (tag === 'select') {
      const all = Array.from(el.options).map(o => clean(o.text));
      options = all.slice(0, 20);
      if (all.length > 20) options.push(`... and ${all.length - 20} more, up to "${all[all.length - 1]}"`);
    }
    out.push({
      id, tag, role, type: el.type || '',
      name: accName(el), text: visibleText(el),
      placeholder: el.getAttribute('placeholder') || '',
      value: tag === 'select' ? (el.value ? clean(el.selectedOptions[0].text) : '')
             : ['input', 'textarea'].includes(tag) ? (el.value || '') : '',
      options, disabled: !!el.disabled,
      inViewport: r.bottom > 0 && r.top < vh && r.right > 0 && r.left < vw,
    });
  }
  return {
    url: location.href, title: document.title, scrollY: Math.round(window.scrollY),
    scrollHeight: document.documentElement.scrollHeight, vh, elements: out,
  };
}
"""

BADGES_JS = r"""
(ids) => {
  const layer = document.createElement('div');
  layer.id = '__pt_badges';
  layer.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483647';
  for (const id of ids) {
    const el = document.querySelector(`[data-pt-id="${id}"]`);
    if (!el) continue;
    const r = el.getBoundingClientRect();
    const b = document.createElement('div');
    b.textContent = id;
    b.style.cssText = `position:fixed;left:${Math.max(0, r.left - 4)}px;top:${Math.max(0, r.top - 8)}px;` +
      'background:#ffd400;color:#000;font:bold 11px/13px monospace;padding:0 3px;' +
      'border:1px solid #000;border-radius:3px';
    layer.appendChild(b);
  }
  document.documentElement.appendChild(layer);
}
"""

UNBADGE_JS = "() => { const l = document.getElementById('__pt_badges'); if (l) l.remove(); }"

OUTLINE_JS = r"""
([id, on]) => {
  const el = document.querySelector(`[data-pt-id="${id}"]`);
  if (!el) return;
  if (on) { el.dataset.ptOld = el.style.outline || ''; el.style.outline = '3px solid #e11d48'; el.style.outlineOffset = '2px'; }
  else { el.style.outline = el.dataset.ptOld || ''; el.style.outlineOffset = ''; }
}
"""


class ActionError(Exception):
    """An action the persona tried that could not be done. The message is
    written the way the person would experience it."""


@dataclass
class Observation:
    text: str
    image: bytes | None
    elements: list[dict]


def _parts(s: str, n: int) -> list[str]:
    """Splits text into parts of at most n characters, between lines where possible."""
    parts, part = [], ""
    for line in s.split("\n"):
        while len(line) > n:  # one very long line: cut it
            if part:
                parts.append(part)
                part = ""
            parts.append(line[:n])
            line = line[n:]
        if part and len(part) + 1 + len(line) > n:
            parts.append(part)
            part = line
        else:
            part = f"{part}\n{line}" if part else line
    return parts + [part] if part or not parts else parts


# Marks the current document, so that a new page (even one at the same address) can be told apart, and says which
# text an in-page link such as "Skip to content" jumped to.
SR_POSITION_JS = """() => {
  window.__ptDoc = window.__ptDoc || String(Math.random());
  let jump = '';
  if (location.hash.length > 1) {
    const target = document.getElementById(decodeURIComponent(location.hash.slice(1)));
    if (target) jump = (target.innerText || '').trim().split('\\n')[0].trim().slice(0, 60);
  }
  return {doc: window.__ptDoc, hash: location.hash, jump};
}"""


class BrowserSession:
    def __init__(self, persona: Persona, headless: bool = True, init_script: str | None = None):
        self.persona = persona
        self.headless = headless
        self.init_script = init_script  # JavaScript run before every page, e.g. to start with items in the bag
        self.elements: dict[int, dict] = {}
        self.last_load_seconds: float | None = None
        self.sr_part, self.sr_parts = 0, 1  # screen reader: which part of a long page is being read
        self._sr_doc = self._sr_hash = ""
        self._pw = self.browser = self.context = self.page = None

    def __enter__(self) -> "BrowserSession":
        p = self.persona
        self._pw = sync_playwright().start()
        self.browser = self._pw.chromium.launch(headless=self.headless)
        self.context = self.browser.new_context(
            viewport={"width": p.viewport[0], "height": p.viewport[1]},
            is_mobile=p.is_mobile,
            has_touch=p.is_mobile,
            device_scale_factor=1,
            locale=p.locale,
            user_agent=MOBILE_UA if p.is_mobile else None,
        )
        if self.init_script:
            self.context.add_init_script(self.init_script)
        self.page = self.context.new_page()
        self.page.set_default_timeout(20000)
        if p.network:
            cdp = self.context.new_cdp_session(self.page)
            cdp.send("Network.enable")
            cdp.send("Network.emulateNetworkConditions", {"offline": False, **p.network})
        return self

    def __exit__(self, *exc) -> None:
        for closer in (self.context, self.browser):
            try:
                closer and closer.close()
            except PWError:
                pass
        if self._pw:
            self._pw.stop()

    # ---- navigation -----------------------------------------------------

    def _settle(self) -> None:
        try:
            self.page.wait_for_load_state("load", timeout=20000)
            self.page.wait_for_load_state("networkidle", timeout=4000)
        except PWTimeout:
            pass
        self.page.wait_for_timeout(300)

    def goto(self, url: str) -> None:
        t0 = time.time()
        self.page.goto(url, wait_until="load", timeout=60000)
        self._settle()
        self.last_load_seconds = time.time() - t0

    # ---- perception -----------------------------------------------------

    def observe(self) -> Observation:
        sr = self.persona.screen_reader
        # A click can start a navigation that lands after we looked; on a slow
        # network that is common. Wait for the new page and read it again.
        for attempt in range(4):
            try:
                data = self.page.evaluate(OBSERVE_JS, {"semanticOnly": sr, "max": MAX_ELEMENTS})
                break
            except PWError as e:
                if "context was destroyed" not in str(e) and "navigat" not in str(e).lower() or attempt == 3:
                    raise
                self._settle()
        els = data["elements"]
        self.elements = {e["id"]: e for e in els}

        head = f"URL: {data['url']}\nPage title: {data['title'] or '(none)'}\n"
        if self.last_load_seconds is not None:
            head += f"That page took {self.last_load_seconds:.1f} seconds to load.\n"

        if sr:
            try:
                tree = self.page.locator("body").aria_snapshot(timeout=5000)
            except PWError:
                tree = "(the screen reader could not read this page)"
            lines = []
            for e in els:
                name = e["name"] or "(unlabeled)"
                extra = ""
                if e["role"] == "text box":
                    extra = f", current value '{e['value']}'" if e["value"] else ", empty"
                if e["options"]:
                    extra += f", options: {e['options']}"
                if e["disabled"]:
                    extra += ", dimmed"
                lines.append(f"[{e['id']}] {e['role']}: {name}{extra}")
            text = (
                head
                + "\nSCREEN READER - page content (accessibility tree):\n"
                + self._read_part(tree)
                + "\n\nCONTROLS YOU CAN REACH WITH THE KEYBOARD (refer to them by number):\n"
                + ("\n".join(lines) or "(none)")
            )
            return Observation(text, None, els)

        visible = [e for e in els if e["inViewport"]]
        lines = []
        for e in visible:
            label = e["text"] or e["name"]
            desc = f"[{e['id']}] {e['role']}"
            if label:
                desc += f' "{label}"'
            if e["role"] == "text box":
                if e["placeholder"]:
                    desc += f" (grey hint text: '{e['placeholder']}')"
                desc += f", contains '{e['value']}'" if e["value"] else ", empty"
            if e["options"]:
                desc += f", options: {e['options']}"
            lines.append(desc)
        below = data["scrollHeight"] - (data["scrollY"] + data["vh"])
        at_top = data["scrollY"] < 5
        if at_top and below <= 20:
            scroll = "The whole page fits on the screen."
        elif below <= 20:
            scroll = "You are at the bottom of the page."
        else:
            scroll = ("You are at the top of the page. " if at_top else "") + "There is more page below (scroll down to see it)."
        text = (
            head
            + scroll
            + "\nThe screenshot shows what is on screen. Yellow numbers mark clickable things:\n"
            + ("\n".join(lines) or "(nothing clickable on screen)")
        )
        image = self._screenshot(badges=[e["id"] for e in visible])
        return Observation(text, image, els)

    @staticmethod
    def _similar_options(loc, wanted: str) -> str:
        """Only 20 options of a long list are shown, so say which others contain a word the person asked for."""
        options = [" ".join(o.split()) for o in loc.locator("option").all_text_contents()]
        if len(options) <= 20:
            return ""
        words = [w for w in wanted.lower().replace(",", " ").split() if len(w) > 2]
        close = [o for o in options if any(w in o.lower().replace(",", " ").split() for w in words)][:5]
        return f" Looking through the list, you see: {'; '.join(close)}." if close else ""

    def _read_part(self, tree: str) -> str:
        """A page that is too long for one turn is read in parts; scrolling moves between them."""
        parts = _parts(tree, SR_PART_CHARS)
        self.sr_parts = len(parts)
        try:
            pos = self.page.evaluate(SR_POSITION_JS)
        except PWError:
            pos = {"doc": "", "hash": "", "jump": ""}
        if pos["doc"] != self._sr_doc:
            self.sr_part, self._sr_hash = 0, ""
        if pos["hash"] != self._sr_hash and pos["jump"]:
            self.sr_part = next((n for n, part in enumerate(parts) if pos["jump"] in part), self.sr_part)
        self._sr_doc, self._sr_hash = pos["doc"], pos["hash"]
        self.sr_part = min(self.sr_part, len(parts) - 1)
        if len(parts) == 1:
            return tree
        moves = [m for m, ok in (("scroll down to hear the next part", self.sr_part < len(parts) - 1),
                                 ("scroll up to hear the previous part", self.sr_part > 0)) if ok]
        return (f"(This is a long page. You are hearing part {self.sr_part + 1} of {len(parts)}: {', '.join(moves)}.)\n"
                + parts[self.sr_part])

    def _screenshot(self, badges: list[int] | None = None, outline: int | None = None) -> bytes:
        try:
            if badges:
                self.page.evaluate(BADGES_JS, badges)
            if outline is not None:
                self.page.evaluate(OUTLINE_JS, [outline, True])
            return self.page.screenshot(type="jpeg", quality=60)
        finally:
            try:
                self.page.evaluate(UNBADGE_JS)
                if outline is not None:
                    self.page.evaluate(OUTLINE_JS, [outline, False])
            except PWError:
                pass  # the page navigated away; nothing left to clean up

    def save_screenshot(self, path: Path, highlight: int | None = None) -> str | None:
        """Clean screenshot for the human-readable report, with the element
        about to be used outlined in red."""
        try:
            target = highlight if highlight in self.elements else None
            path.write_bytes(self._screenshot(outline=target))
            return str(path)
        except PWError:
            try:  # the page was mid-navigation: take a plain screenshot instead
                self._settle()
                path.write_bytes(self.page.screenshot(type="jpeg", quality=60))
                return str(path)
            except PWError:
                return None

    # ---- actions --------------------------------------------------------

    def _locate(self, element_id):
        if not isinstance(element_id, int) or element_id not in self.elements:
            raise ActionError(f"There is no element [{element_id}] on the current screen.")
        e = self.elements[element_id]
        if not self.persona.screen_reader and not e["inViewport"]:
            raise ActionError(f"Element [{element_id}] is not on the screen right now. Scroll to it first.")
        return self.page.locator(f'[data-pt-id="{element_id}"]').first

    def _press(self, loc) -> None:
        if self.persona.screen_reader:
            # Screen readers activate the element directly, so overlays
            # that block the mouse do not block them.
            loc.evaluate("el => { el.focus(); setTimeout(() => el.click(), 0); }")
            self.page.wait_for_timeout(200)
            return
        try:
            if self.persona.is_mobile:
                loc.tap(timeout=3000)
            else:
                loc.click(timeout=3000)
        except PWTimeout:
            raise ActionError(
                "You click it but nothing happens. Something else seems to be covering it."
            ) from None

    def act(self, name: str, args: dict) -> str:
        before = self.page.url
        t0 = time.time()
        try:
            msg = self._do(name, args)
        except PWTimeout:
            raise ActionError("Nothing happened; the page did not respond.") from None
        except PWError as e:
            if self.page.url == before:
                raise ActionError(f"That did not work ({str(e).splitlines()[0][:120]}).") from None
            msg = "Done."
        self._settle()
        if self.page.url != before:
            self.last_load_seconds = time.time() - t0
            msg += " A new page opened."
        else:
            self.last_load_seconds = None
        return msg

    def _do(self, name: str, a: dict) -> str:
        if name == "click":
            self._press(self._locate(a.get("element_id")))
            return "Clicked."
        if name == "type_text":
            loc = self._locate(a.get("element_id"))
            if not self.persona.screen_reader:
                self._press(loc)
            try:
                loc.fill(str(a.get("text", "")), timeout=3000)
            except PWError:
                raise ActionError("You can't type into that.") from None
            if a.get("press_enter"):
                loc.press("Enter")
            return "Typed."
        if name == "select_option":
            loc = self._locate(a.get("element_id"))
            option = str(a.get("option", ""))
            try:
                loc.select_option(label=option, timeout=3000)
            except PWError:
                try:
                    loc.select_option(value=option, timeout=3000)
                except PWError:
                    raise ActionError(f"There is no option '{option}' in that list."
                                      + self._similar_options(loc, option)) from None
            return f"Selected '{option}'."
        if name == "scroll":
            if self.persona.screen_reader and self.sr_parts > 1:
                new = self.sr_part + (1 if a.get("direction") == "down" else -1)
                if not 0 <= new < self.sr_parts:
                    return f"You are already at the {'end' if new > 0 else 'start'} of the page."
                self.sr_part = new
                return f"Your screen reader moves on to part {new + 1} of {self.sr_parts}."
            if self.persona.screen_reader:
                return "Your screen reader already reads the whole page; scrolling changes nothing."
            dy = 0.8 if a.get("direction") == "down" else -0.8
            self.page.evaluate("dy => window.scrollBy(0, Math.round(window.innerHeight * dy))", dy)
            return "Scrolled."
        if name == "go_back":
            start = self.page.url
            self.page.go_back()
            if self.page.url in ("about:blank", "") or not self.page.url.startswith("http"):
                # The session opened directly on this page: "back" would leave the website for a blank tab.
                self.page.go_forward()
                self._settle()
                return "There is no previous page: this is the first page you opened."
            return "Went back." if self.page.url != start else "Nothing happened."
        if name == "wait":
            secs = max(1, min(10, int(a.get("seconds", 3))))
            self.page.wait_for_timeout(secs * 1000)
            return f"Waited {secs} seconds."
        raise ActionError(f"Unknown action {name}.")
