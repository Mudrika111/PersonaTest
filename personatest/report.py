"""Writes the run as a single HTML report (screenshots sit next to it)."""

from __future__ import annotations

import os
from html import escape
from pathlib import Path

from .agent import PersonaRun
from .personas import GENERIC, GENERIC_TEAM, PERSONAS

OUTCOME_STYLE = {
    "completed": ("Completed", "#15803d", "#dcfce7"),
    "gave_up": ("Gave up", "#b45309", "#fef3c7"),
    "blocked": ("Blocked", "#b91c1c", "#fee2e2"),
    "ran_out_of_patience": ("Ran out of patience", "#b45309", "#fef3c7"),
    "error": ("Error", "#475569", "#e2e8f0"),
}
SEV_STYLE = {"blocker": ("#b91c1c", "#fee2e2"), "major": ("#b45309", "#fef3c7"), "minor": ("#475569", "#e2e8f0")}

CSS = """
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:#0f172a;background:#f8fafc}
main{max-width:1100px;margin:0 auto;padding:32px 20px 64px}h1{font-size:28px;margin:0 0 4px}h2{font-size:20px;margin:40px 0 12px}
.meta{color:#475569;font-size:14px}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:12px;margin-top:20px}
.card{background:#fff;border:1px solid #e2e8f0;border-radius:10px;padding:14px}.card h3{margin:0;font-size:16px}
.tag{color:#64748b;font-size:13px}.pill{display:inline-block;padding:1px 9px;border-radius:99px;font-size:12px;font-weight:600}
.stat{font-size:13px;color:#334155;margin-top:6px}.summary{background:#fff;border:1px solid #e2e8f0;border-radius:10px;padding:16px;margin-top:20px}
.finding{background:#fff;border:1px solid #e2e8f0;border-left-width:4px;border-radius:8px;padding:12px 16px;margin:10px 0}
.finding h4{margin:0 0 4px;font-size:15px}.finding p{margin:4px 0}.small{font-size:13px;color:#475569}
details{background:#fff;border:1px solid #e2e8f0;border-radius:10px;margin:12px 0}summary{cursor:pointer;padding:14px 16px;font-weight:600}
.step{display:grid;grid-template-columns:240px 1fr;gap:16px;padding:14px 16px;border-top:1px solid #f1f5f9}
.step img{width:240px;border:1px solid #e2e8f0;border-radius:6px}.thought{font-style:italic;color:#1e293b}
.bar{height:6px;background:#e2e8f0;border-radius:3px;width:120px;display:inline-block;vertical-align:middle}
.bar span{display:block;height:6px;border-radius:3px}.issue{background:#fff7ed;border:1px solid #fed7aa;border-radius:6px;padding:8px 10px;margin-top:8px;font-size:14px}
code{background:#f1f5f9;padding:1px 5px;border-radius:4px;font-size:13px}
"""


KNOWN = {**PERSONAS, **{p.key: p for p in [GENERIC, *GENERIC_TEAM]}}


def _rel(path: str | None, base: Path) -> str | None:
    if not path:
        return None
    return Path(os.path.relpath(path, base)).as_posix()


def _pill(text: str, fg: str, bg: str) -> str:
    return f'<span class="pill" style="color:{fg};background:{bg}">{escape(text)}</span>'


def _sparkline(values: list[int]) -> str:
    if not values:
        return ""
    w, h = 160, 32
    n = max(len(values) - 1, 1)
    pts = " ".join(f"{i * w / n:.1f},{h - v * h / 10:.1f}" for i, v in enumerate(values))
    return (f'<svg width="{w}" height="{h}" viewBox="0 -2 {w} {h + 4}" aria-label="Frustration over time">'
            f'<line x1="0" y1="{h - 9 * h / 10}" x2="{w}" y2="{h - 9 * h / 10}" stroke="#fecaca" stroke-dasharray="3 3"/>'
            f'<polyline fill="none" stroke="#e11d48" stroke-width="2" points="{pts}"/></svg>')


def _frustration_bar(v: int) -> str:
    color = "#16a34a" if v <= 3 else "#f59e0b" if v <= 6 else "#e11d48"
    return f'<span class="bar"><span style="width:{v * 10}%;background:{color}"></span></span> {v}/10'


def write_report(out_dir: Path, url: str, task: str, model: str, runs: list[PersonaRun], findings=None, started: str = "") -> Path:
    total_cost = sum(r.cost_usd for r in runs)
    local = model.startswith("ollama:")
    cost_txt = "local model, no API cost" if local else f"estimated cost ${total_cost:.2f}"
    done = sum(r.outcome == "completed" for r in runs)
    parts = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
             f"<title>PersonaTest report</title><style>{CSS}</style></head><body><main>",
             "<h1>PersonaTest report</h1>",
             f"<div class='meta'>Site: <code>{escape(url)}</code> &middot; Task: <b>{escape(task)}</b><br>"
             f"{escape(started)} &middot; Model <code>{escape(model)}</code> &middot; "
             f"{done} of {len(runs)} personas completed the task &middot; {cost_txt}</div>"]

    parts.append("<div class='grid'>")
    for r in runs:
        label, fg, bg = OUTCOME_STYLE.get(r.outcome, OUTCOME_STYLE["error"])
        max_steps = KNOWN[r.persona_key].max_steps if r.persona_key in KNOWN else "?"
        parts.append(
            f"<div class='card'><h3>{escape(r.persona_name)}</h3><div class='tag'>{escape(r.tagline)}</div>"
            f"<div style='margin-top:8px'>{_pill(label, fg, bg)}</div>"
            f"<div class='stat'>{len(r.steps)} of {max_steps} actions &middot; {len(r.issues)} issues reported{f' (+{len(r.repeats)} repeats)' if r.repeats else ''}</div>"
            f"<div class='stat'>Frustration</div>{_sparkline([s.frustration for s in r.steps])}"
            f"<div class='stat'>{r.seconds / 60:.1f} min" + ("" if local else f" &middot; ${r.cost_usd:.2f}") + "</div></div>")
    parts.append("</div>")

    if findings is not None:
        parts.append("<h2>Findings</h2>")
        parts.append(f"<div class='summary'>{escape(findings.overall_summary)}</div>")
        for f in findings.findings:
            fg, bg = SEV_STYLE.get(f.severity, SEV_STYLE["minor"])
            who = ", ".join(KNOWN[k].name if k in KNOWN else k for k in f.personas_affected)
            parts.append(
                f"<div class='finding' style='border-left-color:{fg}'><h4>{_pill(f.severity, fg, bg)} {escape(f.title)}</h4>"
                f"<p>{escape(f.what_happens)}</p><p><b>Fix:</b> {escape(f.recommendation)}</p>"
                f"<p class='small'>Affected: {escape(who)} &middot; {escape(f.category)} &middot; evidence: {escape(_short_list(f.evidence))}</p></div>")

    parts.append("<h2>Session recordings</h2>")
    for r in runs:
        label, fg, bg = OUTCOME_STYLE.get(r.outcome, OUTCOME_STYLE["error"])
        parts.append(f"<details><summary>{escape(r.persona_name)}: {escape(r.tagline)} &nbsp; {_pill(label, fg, bg)}</summary>")
        if r.summary:
            parts.append(f"<div class='step' style='display:block'><span class='thought'>&ldquo;{escape(r.summary)}&rdquo;</span></div>")
        if r.error:
            parts.append(f"<div class='step' style='display:block;color:#b91c1c'>{escape(r.error)}</div>")
        issues_by_step: dict[int, list] = {}
        for i in r.issues:
            issues_by_step.setdefault(i.step, []).append(i)
        for i in issues_by_step.get(0, []):  # reported before the first action
            parts.append(f"<div class='step' style='display:block'>{_issue_html(i)}</div>")
        for s in r.steps:
            img = _rel(s.screenshot, out_dir)
            img_html = f"<a href='{escape(img)}' target='_blank'><img src='{escape(img)}' alt='Screen before step {s.n}'></a>" if img else "<div></div>"
            args = ", ".join(f"{k}={v!r}" for k, v in s.args.items())
            issue_html = "".join(_issue_html(i) for i in issues_by_step.get(s.n, []))
            parts.append(
                f"<div class='step'>{img_html}<div><b>Step {s.n}:</b> <code>{escape(s.action)}({escape(args)})</code>"
                f"<div class='thought'>&ldquo;{escape(s.thought)}&rdquo;</div>"
                f"<div class='small'>Result: {escape(s.result)}</div>"
                f"<div class='small'>Frustration {_frustration_bar(s.frustration)}</div>{issue_html}</div></div>")
        parts.append("</details>")

    parts.append("</main></body></html>")
    path = out_dir / "report.html"
    path.write_text("\n".join(parts), encoding="utf-8")
    return path


def _issue_html(i) -> str:
    fg, bg = SEV_STYLE.get(i.severity, SEV_STYLE["minor"])
    asked = {"stuck": " &middot; reported when asked (stuck)", "exit": " &middot; reported when asked (leaving)"}
    return (f"<div class='issue'>{_pill(i.severity, fg, bg)} <b>{escape(i.title)}</b> "
            f"<span class='small'>({escape(i.category)}, {escape(i.id)}{asked.get(getattr(i, 'source', 'during'), '')})</span>"
            f"<br>{escape(i.what_happened)}</div>")


def _short_list(items: list[str], keep: int = 6) -> str:
    return ", ".join(items[:keep]) + (f" (+{len(items) - keep} more)" if len(items) > keep else "")


def rerender(run_dir: Path) -> Path:
    """Rebuilds report.html from a run folder's run.json."""
    import json

    from .agent import Issue, Step
    from .summarize import Findings

    d = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    runs = []
    for r in d["runs"]:
        r = dict(r)
        r["steps"] = [Step(**x) for x in r["steps"]]
        r["issues"] = [Issue(**x) for x in r["issues"]]
        runs.append(PersonaRun(**r))
    findings = Findings.model_validate(d["findings"]) if d.get("findings") else None
    model = f"{d['provider']}:{d['model']}" if d.get("provider") else d["model"]
    from datetime import datetime
    started = datetime.fromisoformat(d["started"]).strftime("%d %b %Y, %H:%M")
    return write_report(run_dir, d["url"], d["task"], model, runs, findings, started)


if __name__ == "__main__":
    import sys
    print(rerender(Path(sys.argv[1])))
