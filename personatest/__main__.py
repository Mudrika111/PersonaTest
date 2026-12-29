"""PersonaTest command line.

  python -m personatest --demo                       # test the bundled demo shop with all personas
  python -m personatest --demo --scenario all        # three tasks that start on different pages
  python -m personatest --demo --site clinic         # the second demo site: booking a doctor
  python -m personatest --url https://... --task "Find the admission fees"
  python -m personatest --demo --preview             # no API calls: save what each persona perceives
"""

from __future__ import annotations

import argparse
import functools
import json
import threading
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import w3c_site
from .personas import get_personas

ROOT = Path(__file__).resolve().parent.parent
DEMO_DIR = ROOT / "demo_site"
DEMO_TASK = "Buy a blue cotton t-shirt in size M and place the order. Pay with cash on delivery."

# Starts the session with a blue t-shirt (size M) in the bag and the discount popup already seen.
# Runs before every page, but only sets things up once per session.
BAG_SETUP = """if (!sessionStorage.getItem("ptSetup")) {
  localStorage.setItem("cart", JSON.stringify([{id: 1, size: "M", qty: 1}]));
  sessionStorage.setItem("popupSeen", "1");
  sessionStorage.setItem("ptSetup", "1");
}"""

# Like a usability study, the demo can test separate parts of the journey, so that a persona who gets
# stuck early does not hide the problems on later pages.
DEMO_SCENARIOS = {
    "shop": {"start": "index.html", "setup": None, "task": DEMO_TASK, "done": "success.html"},
    "bag": {"start": "product.html?id=1", "setup": BAG_SETUP, "done": "checkout.html",
            "task": "You have already put a blue cotton t-shirt in size M in your bag. "
                    "Open your bag and continue to the page where you enter your delivery details."},
    "checkout": {"start": "checkout.html", "setup": BAG_SETUP, "done": "success.html",
                 "task": "You have a blue cotton t-shirt in size M in your bag and you are on the checkout page. "
                         "Fill in your details and place the order. Pay with cash on delivery."},
}

# The second demo site: booking a doctor. Built after the personas and the agent loop were finished, to check
# that they were not tuned to the shop. Its three tasks mirror the shop's.
CLINIC_SETUP = """if (!sessionStorage.getItem("booking")) {
  sessionStorage.setItem("booking", JSON.stringify({doctor: "Dr Meera Nair", day: "Fri 15 Jan", time: "11:00 am"}));
}"""
PATIENT = "your cousin Asha Verma, born on 14 March 1990"
CLINIC_SCENARIOS = {
    "book": {"start": "index.html", "setup": None, "done": "booked.html",
             "task": f"Book a doctor for {PATIENT}, who has had ear pain for a week. Choose a suitable doctor and "
                     "any morning time on Friday 15 January. The visit will be paid for at the clinic."},
    "time": {"start": "doctor.html?id=ent", "setup": None, "done": "details.html",
             "task": "You have chosen Dr Meera Nair. Choose any morning time on Friday 15 January and continue to the "
                     "page where you enter the patient's details."},
    "details": {"start": "details.html", "setup": CLINIC_SETUP, "done": "booked.html",
                "task": f"You are booking a doctor for {PATIENT}, and have already chosen the doctor and the time. "
                        "Fill in the patient's details and confirm the appointment. The visit will be paid for at the clinic."},
}
# W3C's demo city website. The tasks lead through all four pages and are the same for both versions.
W3C_SCENARIOS = {
    "news": {"start": "home.html", "setup": None, "done": None,
             "task": "This is a city's website. On the home page, look at what is new. Then open the story about the heat "
                     "wave, find out what the scientists say caused it, and read the other news on that page too."},
    "tickets": {"start": "tickets.html", "setup": None, "done": None,
                "task": "You want to go to the Obelisks concert with one other adult. Find out the date, what two good seats "
                        "cost, and which phone number to call for tickets. Also check the conditions for buying them."},
    "survey": {"start": "survey.html", "setup": None, "done": "survey.php?sent",
               "task": "Take part in this week's survey: your favourite park is Central Park and the greenest city is New "
                       "Delhi. Also ask for the free newsletter, using your own name and the email address "
                       "reader@example.com. Then send the survey."},
}
W3C_PROBLEMS = ROOT / "evals" / "w3c_problems.json"

SITES = {"shop": {"dir": DEMO_DIR, "scenarios": DEMO_SCENARIOS},
         "clinic": {"dir": ROOT / "demo_clinic", "scenarios": CLINIC_SCENARIOS},
         # A site built and documented by W3C, not by this project (see w3c_site.py): the broken and the repaired version.
         "w3c-before": {"w3c": "before", "scenarios": W3C_SCENARIOS, "bugs": W3C_PROBLEMS},
         "w3c-after": {"w3c": "after", "scenarios": W3C_SCENARIOS, "bugs": W3C_PROBLEMS}}


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def serve_demo(port: int, site: str = "shop") -> str:
    if "w3c" in SITES[site]:
        return w3c_site.serve(port, SITES[site]["w3c"])
    handler = functools.partial(_QuietHandler, directory=str(SITES[site]["dir"]))
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{port}/index.html"


def preview(personas, url: str, out_dir: Path, headless: bool) -> None:
    """Shows exactly what the model would receive on the first screen."""
    from .browser import BrowserSession

    for p in personas:
        with BrowserSession(p, headless) as br:
            br.goto(url)
            obs = br.observe()
            (out_dir / f"{p.key}_perceives.txt").write_text(obs.text, encoding="utf-8")
            if obs.image:
                (out_dir / f"{p.key}_perceives.jpg").write_bytes(obs.image)
            print(f"{p.key}: {len(obs.elements)} elements, {len(obs.text)} chars of text, "
                  f"{'screenshot' if obs.image else 'no screenshot (screen reader)'}")
    print(f"Saved to {out_dir}")


def main() -> None:
    ap = argparse.ArgumentParser(prog="personatest", description="AI personas test your website's usability.")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--url", help="Website to test")
    src.add_argument("--demo", action="store_true", help="Serve and test a bundled demo site")
    ap.add_argument("--site", choices=list(SITES), default="shop", help="Demo only: the shop, the clinic booking site, "
                    "or W3C's demo city site before / after its repairs (first run: python -m personatest.w3c_site)")
    ap.add_argument("--task", help="What each persona should try to do")
    ap.add_argument("--personas", default="all", help="Comma-separated keys: senior,screen_reader,impatient_mobile,low_english,power_user. "
                    "Or a no-persona baseline on its own: 'generic' (one agent) or 'generic5' (five sessions, same step limits as the personas)")
    ap.add_argument("--provider", choices=["claude", "ollama"], default="claude",
                    help="claude = Claude API (needs a key); ollama = free local open-source model")
    ap.add_argument("--model", help="Defaults to claude-opus-5-5, or qwen2.5vl:3b with --provider ollama")
    ap.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh", "max"], help="Claude only")
    ap.add_argument("--think", action="store_true", help="Ollama only: let a thinking model reason before each step (slower)")
    ap.add_argument("--parallel", type=int, default=1, help="Personas to run at the same time")
    ap.add_argument("--out", default="runs", help="Folder for reports")
    ap.add_argument("--headed", action="store_true", help="Show the browser windows")
    ap.add_argument("--preview", action="store_true", help="Don't call the model; save what each persona perceives")
    ap.add_argument("--no-open", action="store_true", help="Don't open the report when finished")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--scenario", help="Demo only: which task to test (shop site: shop, bag, checkout; clinic site: book, time, "
                    "details; W3C site: news, tickets, survey). Defaults to the full journey. 'all' runs every task, each in its own sub-folder")
    args = ap.parse_args()

    if args.demo:
        tasks = SITES[args.site]["scenarios"]
        names = list(tasks) if args.scenario == "all" else [args.scenario or next(iter(tasks))]
        if names[0] not in tasks:
            ap.error(f"--scenario for the {args.site} site must be one of: {', '.join(tasks)}, all")
        base = serve_demo(args.port, args.site).rsplit("/", 1)[0]
        jobs = [(n, f"{base}/{tasks[n]['start']}", args.task or tasks[n]["task"],
                 tasks[n]["setup"], None if args.task else tasks[n]["done"]) for n in names]
    else:
        jobs = [(None, args.url, args.task, None, None)]
    if not jobs[0][2] and not args.preview:
        ap.error("--task is required with --url")
    personas = get_personas(args.personas)
    started = datetime.now()
    out_root = Path(args.out) / started.strftime("%Y%m%d-%H%M%S")
    out_root.mkdir(parents=True, exist_ok=True)

    if args.preview:
        preview(personas, jobs[0][1], out_root, not args.headed)
        return

    from .agent import PersonaAgent
    from .llm import DEFAULT_MODELS, OllamaError, check_ollama

    model = args.model or DEFAULT_MODELS[args.provider]
    client = None
    if args.provider == "claude":
        import anthropic

        from .backends import ClaudeBackend
        from .env import load_env

        load_env()
        client = anthropic.Anthropic()
        make_backend = lambda: ClaudeBackend(client, model, args.effort)  # noqa: E731
    else:
        from .backends import OllamaBackend

        try:
            check_ollama(model, args.think)
        except OllamaError as e:
            raise SystemExit(str(e)) from None
        make_backend = lambda: OllamaBackend(model)  # noqa: E731
        if args.parallel > 1:
            print("Note: a local model answers one request at a time, so --parallel gains little.\n")

    agent = PersonaAgent(make_backend, headless=not args.headed)
    for name, url, task, setup, done in jobs:
        out_dir = out_root / name if len(jobs) > 1 else out_root
        out_dir.mkdir(parents=True, exist_ok=True)
        run_job(args, agent, personas, model, client, name, url, task, setup, out_dir, started, done)
    if len(jobs) > 1:
        print(f"\nAll tasks done. Score them together: python evals/score_run.py {out_root}")


def run_job(args, agent, personas, model, client, name, url, task, setup, out_dir, started, done=None) -> None:
    from .report import write_report
    from .summarize import consolidate

    print(("\n=== Task: " + name + " ===\n" if name else "") +
          f"Testing {url}\nTask: {task}\nModel: {args.provider}:{model}\nPersonas: {', '.join(p.key for p in personas)}\n")

    with ThreadPoolExecutor(max_workers=max(1, args.parallel)) as pool:
        runs = list(pool.map(lambda p: agent.run(p, url, task, out_dir, setup, done), personas))

    for r in runs:
        print(f"{r.persona_name:12} {r.outcome:20} {len(r.steps):3} actions {len(r.issues):3} issues  "
              f"${r.cost_usd:.2f}  {r.seconds / 60:.1f} min"
              + (f"  ({r.error})" if r.error else ""))

    findings = None
    if any(r.steps for r in runs):
        print("\nMerging findings across personas...")
        try:
            findings = consolidate(args.provider, model, runs, task, url, client)
        except Exception as e:
            print(f"Could not merge findings: {e}")
            print(f"Retry later without re-running the personas: python -m personatest.summarize {out_dir}")

    (out_dir / "run.json").write_text(json.dumps({
        "url": url, "task": task, "site": args.site if args.demo else None, "scenario": name, "provider": args.provider, "model": model, "effort": args.effort if args.provider == "claude" else None,
        "think": args.think if args.provider == "ollama" else None, "started": started.isoformat(),
        "runs": [r.to_dict() for r in runs],
        "findings": findings.model_dump() if findings else None,
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    report = write_report(out_dir, url, task, f"{args.provider}:{model}", runs, findings, started.strftime("%d %b %Y, %H:%M"))
    print(f"\nReport: {report}")
    if not args.no_open:
        webbrowser.open(report.resolve().as_uri())


if __name__ == "__main__":
    main()
