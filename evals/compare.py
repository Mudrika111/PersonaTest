"""Puts several runs of one demo site side by side on its ten planted bugs.

    python evals/compare.py runs/<axe run> runs/<generic run> runs/<five-persona run>

Prints two Markdown tables. A run is scored from labels.json (matches checked by
a person) when it exists, otherwise from the LLM judge's eval.json, which is
marked "judge only" because the judge can be wrong. No model is called.

    R = an agent or tool reported the bug itself
    m = only the merge step recovered it from the step logs
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from score_run import BUGS_BY_SITE, load_run, run_files, site_of  # noqa: E402


def system_name(runs: list[dict]) -> str:
    keys = list(dict.fromkeys(r["persona_key"] for r in runs))
    if keys == ["axe"]:
        return "axe-core"
    if keys == ["generic"]:
        return "Single generic agent"
    if all(k.startswith("generic") for k in keys):
        return f"{len(keys)} generic agents"
    return f"{len(keys)} personas" if len(keys) > 1 else f"1 persona ({keys[0]})"


def score(run_dir: Path) -> dict:
    runs, issues, findings = load_run(run_dir)
    if (run_dir / "labels.json").exists():
        matches, source = json.loads((run_dir / "labels.json").read_text(encoding="utf-8")), "labels"
    elif (run_dir / "eval.json").exists():
        matches, source = json.loads((run_dir / "eval.json").read_text(encoding="utf-8"))["matches"], "judge only"
    else:
        raise SystemExit(f"{run_dir} is not scored yet. Run: python evals/score_run.py {run_dir}\n"
                         "or write your own matches in labels.json (see score_run.py).")
    known = {i["id"] for i in issues} | set(findings)
    unknown = sorted({x for ids in matches.values() for x in ids} - known)
    if unknown:
        raise SystemExit(f"{run_dir}: matches name items that are not in this run: {', '.join(unknown)}")

    cells, site = {}, site_of(run_dir)
    for b in BUGS_BY_SITE[site]:
        ids = matches.get(b["id"], [])
        cells[b["id"]] = "R" if any("#" in x for x in ids) else "m" if ids else ""
    meta = json.loads(run_files(run_dir)[0].read_text(encoding="utf-8"))
    is_axe = meta["provider"] == "axe"
    return {
        "name": system_name(runs), "site": site, "model": "none" if is_axe else meta["model"], "source": source, "cells": cells,
        "reported": sum(c == "R" for c in cells.values()), "found": sum(c != "" for c in cells.values()),
        "items": len(issues), "actions": "n/a" if is_axe else sum(len(r["steps"]) for r in runs),
        "completed": "n/a" if is_axe else f"{sum(r['outcome'] == 'completed' for r in runs)}/{len(runs)}",
        "seconds": sum(r["seconds"] for r in runs), "cost": sum(r["cost_usd"] for r in runs), "run": run_dir.name,
    }


def tables(scores: list[dict]) -> str:
    if len({s["site"] for s in scores}) > 1:
        raise SystemExit("These runs are from different demo sites, which have different planted bugs. Compare one site at a time.")
    BUGS = BUGS_BY_SITE[scores[0]["site"]]
    out = ["| System | Model | Bugs reported | Found after merge | Issues raised | Task completion | Actions | Time | Cost | Scored from | Run |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in scores:
        t = f"{s['seconds']:.0f} s" if s["seconds"] < 90 else f"{s['seconds'] / 60:.0f} min"
        out.append(f"| {s['name']} | {s['model']} | {s['reported']}/{len(BUGS)} | {s['found']}/{len(BUGS)} | {s['items']} | "
                   f"{s['completed']} | {s['actions']} | {t} | ${s['cost']:.2f} | {s['source']} | {s['run']} |")
    out += ["", "| Bug | " + " | ".join(f"{s['name']} ({s['model']})" for s in scores) + " |", "|---|" + "---|" * len(scores)]
    out += [f"| {b['id']} {b['title']} | " + " | ".join(s["cells"][b["id"]] for s in scores) + " |" for b in BUGS]
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description="Compare scored demo runs on the planted bugs.")
    ap.add_argument("run_dirs", nargs="+", type=Path)
    print(tables([score(d) for d in ap.parse_args().run_dirs]))
    print("\nR = reported directly, m = recovered only by the merge step. One run each: repeat runs before drawing conclusions.")


if __name__ == "__main__":
    main()
