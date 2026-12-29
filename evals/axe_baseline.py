"""Baseline 1: what does a free rule-based checker find on the demo shop?

    python evals/axe_baseline.py

Runs axe-core (vendored in evals/vendor/axe-core) on the demo shop and saves the
result in the same format as a persona run, so the same scripts can score it.
It uses no AI model and costs nothing.

axe-core only checks the page it is given. To be generous to the baseline, a
script walks the shop for it, so it sees every page AND the states a user would
reach: while loading, popup open, item added, failed checkout. Both a desktop
and a phone screen are checked, with all default rules plus `target-size`.

Only definite violations count as reported issues. Results axe marks
"incomplete" (a person must decide) are saved in axe_raw.json but not scored.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from personatest.__main__ import BAG_SETUP, serve_demo  # noqa: E402
from personatest.agent import Issue, PersonaRun  # noqa: E402

AXE_JS = Path(__file__).resolve().parent / "vendor" / "axe-core" / "axe.min.js"
VIEWPORTS = {"desktop": (1280, 800), "phone": (390, 844)}
SEVERITY = {"critical": "blocker", "serious": "major", "moderate": "minor", "minor": "minor"}

# Which planted bug each violation describes. axe-core is deterministic, so this is a fixed answer key, not a judge.
# Two matches are partial and still get full credit: axe sees that "Add to bag" is pale but not that a promo button
# outshines it (B2), and sees the unlabelled payment dropdown but accepts placeholders as names for the text boxes (B3).
AXE_TO_BUG = {
    ("button-name", ".icon-btn"): "B1",
    ("color-contrast", ".add"): "B2",
    ("select-name", "select"): "B3",
}

RUN_JS = """async () => {
  const r = await axe.run(document, {resultTypes: ['violations', 'incomplete'], rules: {'target-size': {enabled: true}}});
  const slim = (list) => list.flatMap(v => v.nodes.map(n => ({
    rule: v.id, impact: v.impact || 'minor', help: v.help, target: n.target.join(' '), why: n.failureSummary || ''})));
  return {version: axe.version, violations: slim(r.violations), incomplete: slim(r.incomplete)};
}"""


def scan(page: Page) -> dict:
    page.evaluate(AXE_JS.read_text(encoding="utf-8"))
    return page.evaluate(RUN_JS)


def walk(browser, base: str, size: tuple[int, int]):
    """Yields (state, page) for every page and state of the shop."""
    viewport = {"width": size[0], "height": size[1]}
    home = browser.new_context(viewport=viewport)
    page = home.new_page()
    page.goto(f"{base}/index.html")
    yield "home, loading", page
    page.wait_for_selector("#popup", state="visible")
    page.wait_for_selector(".product")
    yield "home, popup open", page
    page.click(".close")
    yield "home", page
    home.close()

    shop = browser.new_context(viewport=viewport)
    shop.add_init_script(BAG_SETUP)
    page = shop.new_page()
    page.goto(f"{base}/product.html?id=1")
    yield "product", page
    page.locator(".size").nth(1).click()
    page.click(".add")
    yield "product, item added", page
    page.goto(f"{base}/cart.html")
    yield "bag", page
    page.goto(f"{base}/checkout.html")
    yield "checkout", page
    page.click("button[type=submit]")
    yield "checkout, after an error", page
    shop.close()


def run_axe(base: str) -> tuple[PersonaRun, list[dict], dict[str, list[str]]]:
    """Returns the run, the raw results per state, and bug id -> issue ids."""
    t0 = time.time()
    raw, seen = [], {}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for device, size in VIEWPORTS.items():
            for state, page in walk(browser, base, size):
                result = scan(page)
                raw.append({"device": device, "state": state, **result})
                for v in result["violations"]:
                    # The same problem on several pages is one issue, not many.
                    seen.setdefault((v["rule"], v["target"]), (v, []))[1].append(f"{state} ({device})")
        browser.close()

    version = raw[0]["version"]
    run = PersonaRun("axe", f"axe-core {version}", "Rule-based accessibility checker, no AI", outcome="not_applicable")
    labels: dict[str, list[str]] = {}
    for n, (key, (v, states)) in enumerate(seen.items(), 1):
        run.issues.append(Issue(f"axe#{n}", f"{v['help']}: {v['target']}",
                                f"Rule {v['rule']} on {v['target']}. {' '.join(v['why'].split())} Seen on: {', '.join(states)}.",
                                SEVERITY.get(v["impact"], "minor"), "accessibility", 0, None))
        if key in AXE_TO_BUG:
            labels.setdefault(AXE_TO_BUG[key], []).append(f"axe#{n}")
    run.seconds = time.time() - t0
    return run, raw, labels


def main() -> None:
    ap = argparse.ArgumentParser(description="Baseline: run axe-core on the demo shop.")
    ap.add_argument("--out", default="runs", help="Folder for results")
    ap.add_argument("--port", type=int, default=8767)
    args = ap.parse_args()

    url = serve_demo(args.port)
    started = datetime.now()
    run, raw, labels = run_axe(url.rsplit("/", 1)[0])
    out_dir = Path(args.out) / (started.strftime("%Y%m%d-%H%M%S") + "-axe")
    out_dir.mkdir(parents=True)
    (out_dir / "run.json").write_text(json.dumps({
        "url": url, "task": "Check every page and state for accessibility violations (no task, no AI)",
        "scenario": "axe-core baseline", "provider": "axe", "model": run.persona_name, "effort": None,
        "started": started.isoformat(), "runs": [run.to_dict()], "findings": None,
    }, indent=2), encoding="utf-8")
    (out_dir / "axe_raw.json").write_text(json.dumps(raw, indent=2), encoding="utf-8")
    (out_dir / "labels.json").write_text(json.dumps(labels, indent=2), encoding="utf-8")

    bug_of = {i: b for b, ids in labels.items() for i in ids}
    print(f"{run.persona_name}: {len(run.issues)} distinct violations in {run.seconds:.0f}s")
    for i in run.issues:
        print(f"  {i.id:7} {bug_of.get(i.id, '-'):4} {i.title}")
    print(f"Planted bugs found: {len(labels)}/10 ({', '.join(sorted(labels))})")
    print(f"\nSaved {out_dir}. Compare with other runs: python evals/compare.py {out_dir} runs/<another run>")


if __name__ == "__main__":
    main()
