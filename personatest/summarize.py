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


def _persona_block(r: PersonaRun) -> dict:
    return {
        "persona": r.persona_key,
        "who": f"{r.persona_name} ({r.tagline})",
        "outcome": r.outcome,
        "their_summary": r.summary,
        "steps": [f"step{s.n} {s.action} {json.dumps(s.args)} -> {s.result[:100]} | frustration {s.frustration} | \"{s.thought}\"" for s in r.steps],
        "reported_issues": [{"id": i.id, "at_step": i.step, "severity": i.severity, "category": i.category,
                             "title": i.title, "what_happened": i.what_happened} for i in r.issues],
    }


def consolidate(provider: str, model: str, runs: list[PersonaRun], task: str, url: str, client=None) -> Findings:
    data = json.dumps([_persona_block(r) for r in runs if r.outcome != "error" or r.steps], indent=1, ensure_ascii=False)
    return structured(provider, model, PROMPT.format(task=task, url=url, data=data), Findings, client)
