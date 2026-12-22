"""Merges what all personas reported into one prioritised list of findings,
using structured outputs (a Pydantic schema the response must match)."""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel

from .agent import PersonaRun
from .llm import structured


class Finding(BaseModel):
    title: str
    severity: Literal["blocker", "major", "minor"]
    category: str
    personas_affected: list[str]
    evidence: list[str]  # raw issue ids such as "senior#2"
    what_happens: str
    recommendation: str


class Findings(BaseModel):
    overall_summary: str
    findings: list[Finding]


PROMPT = """You are a senior UX researcher. Several simulated users (personas) tried the same task on a website.
Below is each persona's outcome, their step-by-step log (actions, thoughts, frustration 0-10), and the issues they reported.

Merge this into a prioritised list of findings for the website's team:
- Combine issues that describe the same underlying problem, even when personas described it differently. List every raw issue id in `evidence`.
- You may add a finding for a problem that is clearly visible in a log (e.g. a long struggle or high frustration) even if nobody reported it; cite the step as evidence, like "senior@step7".
- Severity: blocker = someone could not finish the task because of it; major = it cost someone a lot of effort or nearly made them quit; minor = annoyance.
- `recommendation`: one concrete fix a developer could make.
- Order findings by severity, then by number of personas affected.
- `overall_summary`: 3-4 sentences on how usable the site is and for whom it fails.

TASK THE PERSONAS WERE GIVEN: {task}
WEBSITE: {url}

{data}"""


def _compact_steps(steps) -> list[str]:
    """One line per step, but a run of the same action repeated back to back
    becomes one line. Small models repeat themselves a lot, and the full log
    can crowd out the instructions in a small model's context."""
    lines, i = [], 0
    while i < len(steps):
        j = i
        while j + 1 < len(steps) and steps[j + 1].action == steps[i].action and steps[j + 1].args == steps[i].args:
            j += 1
        s = steps[i]
        if j == i:
            lines.append(f"step{s.n} {s.action} {json.dumps(s.args)} -> {s.result[:100]} | frustration {s.frustration} | \"{s.thought}\"")
        else:
            fr = [x.frustration for x in steps[i:j + 1]]
            lines.append(f"steps{s.n}-{steps[j].n}: {s.action} {json.dumps(s.args)} repeated {j - i + 1} times -> "
                         f"{steps[j].result[:100]} | frustration {min(fr)}-{max(fr)} | e.g. \"{s.thought}\" / \"{steps[j].thought}\"")
        i = j + 1
    return lines


def _persona_block(r: PersonaRun) -> dict:
    return {
        "persona": r.persona_key,
        "who": f"{r.persona_name} ({r.tagline})",
        "outcome": r.outcome,
        "their_summary": r.summary,
        "steps": _compact_steps(r.steps),
        "reported_issues": [{"id": i.id, "at_step": i.step, "severity": i.severity, "category": i.category,
                             "title": i.title, "what_happened": i.what_happened} for i in r.issues],
    }


def consolidate(provider: str, model: str, runs: list[PersonaRun], task: str, url: str, client=None) -> Findings:
    data = json.dumps([_persona_block(r) for r in runs if r.outcome != "error" or r.steps], indent=1, ensure_ascii=False)
    prompt = PROMPT.format(task=task, url=url, data=data)
    try:
        return structured(provider, model, prompt, Findings, client)
    except Exception as first:
        if provider == "claude":
            raise
        print(f"  merge attempt 1 failed ({str(first)[:200]}); retrying once")
        return structured(provider, model, prompt, Findings, client)


def remerge(run_dir, provider: str | None = None, model: str | None = None) -> None:
    """Merges the findings of a finished run again and rebuilds its report,
    without re-running the personas."""
    from pathlib import Path

    from .agent import Issue, Step
    from .report import rerender

    run_dir = Path(run_dir)
    d = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    provider, model = provider or d["provider"], model or d["model"]
    runs = []
    for r in d["runs"]:
        r = dict(r)
        r["steps"] = [Step(**x) for x in r["steps"]]
        r["issues"] = [Issue(**x) for x in r["issues"]]
        runs.append(PersonaRun(**r))
    client = None
    if provider == "claude":
        import anthropic
        client = anthropic.Anthropic()
    findings = consolidate(provider, model, runs, d["task"], d["url"], client)
    d["findings"] = findings.model_dump()
    (run_dir / "run.json").write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"{len(findings.findings)} findings. Report: {rerender(run_dir)}")


if __name__ == "__main__":
    import argparse

    from .env import load_env
    load_env()
    ap = argparse.ArgumentParser(description="Merge a finished run's findings again and rebuild its report.")
    ap.add_argument("run_dir")
    ap.add_argument("--provider", choices=["claude", "ollama"])
    ap.add_argument("--model")
    a = ap.parse_args()
    remerge(a.run_dir, a.provider, a.model)
