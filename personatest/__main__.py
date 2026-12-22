"""PersonaTest command line.

  python -m personatest --demo                       # test the bundled demo shop with all personas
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

from .personas import get_personas

ROOT = Path(__file__).resolve().parent.parent
DEMO_DIR = ROOT / "demo_site"
DEMO_TASK = "Buy a blue cotton t-shirt in size M and place the order. Pay with cash on delivery."


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def serve_demo(port: int) -> str:
    handler = functools.partial(_QuietHandler, directory=str(DEMO_DIR))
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
    src.add_argument("--demo", action="store_true", help="Serve and test the bundled demo shop")
    ap.add_argument("--task", help="What each persona should try to do")
    ap.add_argument("--personas", default="all", help="Comma-separated keys: senior,screen_reader,impatient_mobile,low_english,power_user")
    ap.add_argument("--provider", choices=["claude", "ollama"], default="claude",
                    help="claude = Claude API (needs a key); ollama = free local open-source model")
    ap.add_argument("--model", help="Defaults to claude-opus-5-5, or qwen2.5vl:3b with --provider ollama")
    ap.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh", "max"], help="Claude only")
    ap.add_argument("--parallel", type=int, default=1, help="Personas to run at the same time")
    ap.add_argument("--out", default="runs", help="Folder for reports")
    ap.add_argument("--headed", action="store_true", help="Show the browser windows")
    ap.add_argument("--preview", action="store_true", help="Don't call the model; save what each persona perceives")
    ap.add_argument("--no-open", action="store_true", help="Don't open the report when finished")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()

    url = serve_demo(args.port) if args.demo else args.url
    task = args.task or (DEMO_TASK if args.demo else None)
    if not task and not args.preview:
        ap.error("--task is required with --url")
    personas = get_personas(args.personas)
    started = datetime.now()
    out_dir = Path(args.out) / started.strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.preview:
        preview(personas, url, out_dir, not args.headed)
        return

    from .agent import PersonaAgent
    from .llm import DEFAULT_MODELS, OllamaError, check_ollama
    from .report import write_report
    from .summarize import consolidate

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
            check_ollama(model)
        except OllamaError as e:
            raise SystemExit(str(e)) from None
        make_backend = lambda: OllamaBackend(model)  # noqa: E731
        if args.parallel > 1:
            print("Note: a local model answers one request at a time, so --parallel gains little.\n")

    agent = PersonaAgent(make_backend, headless=not args.headed)
    print(f"Testing {url}\nTask: {task}\nModel: {args.provider}:{model}\nPersonas: {', '.join(p.key for p in personas)}\n")

    with ThreadPoolExecutor(max_workers=max(1, args.parallel)) as pool:
        runs = list(pool.map(lambda p: agent.run(p, url, task, out_dir), personas))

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
        "url": url, "task": task, "provider": args.provider, "model": model, "effort": args.effort if args.provider == "claude" else None, "started": started.isoformat(),
        "runs": [r.to_dict() for r in runs],
        "findings": findings.model_dump() if findings else None,
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    report = write_report(out_dir, url, task, f"{args.provider}:{model}", runs, findings, started.strftime("%d %b %Y, %H:%M"))
    print(f"\nReport: {report}")
    if not args.no_open:
        webbrowser.open(report.resolve().as_uri())


if __name__ == "__main__":
    main()
