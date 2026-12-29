"""Scores a PersonaTest run on a demo site against that site's planted bugs.

    python evals/score_run.py runs/20261221-153000

An LLM judge decides which reported issues, and which merged findings,
describe which planted bug (people describe the same bug in very different
words, so string matching does not work). Then plain code computes the metrics:

- reported detection rate: planted bugs a persona reported itself
- after-review detection rate: planted bugs found either way, including
  findings the merger step recovered from the personas' step logs
- per-persona matrix: which persona found which bug, and how
- unplanted items: reports and findings that match no planted bug. Read these
  by hand: some are real problems we did not plant, some are noise.

Check the judge itself: put your own matches in <run folder>/labels.json,
e.g. {"B7": ["F3"], "B9": ["F4"]} (bugs you leave out count as not found).
The script then reports the hand-checked detection rate and how often the
judge agreed with you, bug by bug.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from typing import Literal

from pydantic import BaseModel, create_model

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from personatest.__main__ import SITES  # noqa: E402
from personatest.env import load_env  # noqa: E402
from personatest.llm import DEFAULT_MODELS, structured  # noqa: E402

load_env()
BUGS_BY_SITE = {site: json.loads((s["bugs"] if "bugs" in s else s["dir"] / "planted_bugs.json").read_text(encoding="utf-8")) for site, s in SITES.items()}


def run_files(run_dir: Path) -> list[Path]:
    """The run.json of one run, or of each task in a multi-task run."""
    one = run_dir / "run.json"
    files = [one] if one.exists() else sorted(run_dir.glob("*/run.json"))
    if not files:
        raise SystemExit(f"No run.json in {run_dir} or its sub-folders.")
    return files


def site_of(run_dir: Path) -> str:
    """Runs saved before the second demo site existed name no site: they are all shop runs."""
    return json.loads(run_files(run_dir)[0].read_text(encoding="utf-8")).get("site") or "shop"


class BugMatch(BaseModel):
    bug_id: str
    matched_ids: list[str]
    reasoning: str


class Judgement(BaseModel):
    matches: list[BugMatch]


def one_item_model(bug_ids: tuple[str, ...]) -> type[BaseModel]:
    """quote: words copied from the item that show the match; checked in code."""
    return create_model("OneItem", quote=(str, ...), reasoning=(str, ...), bug=(Literal[("none",) + bug_ids], ...))


ONE_ITEM_PROMPT = """You are grading an automated usability-testing tool. A demo website has these deliberately
planted usability bugs:

{bugs}

The tool produced this one item:

"{item}"

Which ONE planted bug does this item describe? It matches only if a developer reading the item would be led to that
specific bug, even if it is worded differently or only describes the symptom. Vague complaints ("something does not
work", "I am stuck") match nothing. If no bug clearly fits, answer "none"; that is a common and correct answer.
First copy into `quote` the exact words from the item that show the match (or "" for none), then one short sentence of
reasoning, then the bug id."""

# A judge that credits one bug with this share of all items is not discriminating: flag the result.
OVERMATCH_SHARE = 0.5


JUDGE_PROMPT = """You are grading an automated usability-testing tool. A demo website has these deliberately planted bugs:

{bugs}

The tool produced these items (id: title - description). Ids like "senior#2" are issues a simulated user reported;
ids like "F3" are findings a review step wrote after reading the users' step logs:

{items}

For EVERY planted bug, list the ids of items that describe that same underlying problem. An item matches if a
developer reading it would be led to the planted bug, even if it is worded differently or only describes the symptom.
Do not match an item to a bug just because it is on the same page. One item can match more than one bug only if it
clearly describes both. Give one short sentence of reasoning per bug."""


def load_run(run_dir: Path) -> tuple[list[dict], list[dict], dict[str, dict]]:
    """Reads one run, or a multi-task run (one sub-folder per task, from --scenario all).
    Returns persona runs, issues and findings; in a multi-task run, ids get the task as a prefix
    ("checkout/senior#2", "bag/F1") so they stay unique."""
    parts = [("" if f.parent == run_dir else f.parent.name + "/", f) for f in run_files(run_dir)]
    runs, issues, findings = [], [], {}
    for prefix, f in parts:
        data = json.loads(f.read_text(encoding="utf-8"))
        runs += data["runs"]
        issues += [{**i, "id": prefix + i["id"]} for r in data["runs"] for i in r["issues"]]
        for n, fd in enumerate((data.get("findings") or {}).get("findings", []), 1):
            findings[f"{prefix}F{n}"] = fd
    return runs, issues, findings


def persona_of(item_id: str) -> str:
    return item_id.rsplit("/", 1)[-1].split("#")[0]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--provider", choices=["claude", "ollama"], default="claude",
                    help="Model that judges the matches. A small local model is a weaker judge; check its matches by hand.")
    ap.add_argument("--model", help="Defaults to claude-opus-5-5, or qwen2.5vl:3b with Ollama")
    args = ap.parse_args()
    run_dir = Path(args.run_dir)
    runs, issues, findings = load_run(run_dir)
    BUGS = BUGS_BY_SITE[site_of(run_dir)]
    BUG_IDS = tuple(b["id"] for b in BUGS)

    personas = list(dict.fromkeys(r["persona_key"] for r in runs))
    if not issues and not findings:
        raise SystemExit("This run has no reported issues or findings to score.")

    bugs_txt = "\n".join(f"{b['id']}: {b['title']} - {b['description']}" for b in BUGS)
    items_txt = "\n".join([f"{i['id']}: {i['title']} - {i['what_happened']}" for i in issues]
                          + [f"{fid}: {f['title']} - {f['what_happens']}" for fid, f in findings.items()])
    model = args.model or DEFAULT_MODELS[args.provider]
    client = None
    if args.provider == "claude":
        import anthropic
        client = anthropic.Anthropic()
    rejected_quotes = []
    if args.provider == "claude":
        judgement = structured(args.provider, model, JUDGE_PROMPT.format(bugs=bugs_txt, items=items_txt), Judgement, client)
    else:
        # A small model asked "which of these 30 items match bug X?" tends to list almost all of them.
        # Asking about one item at a time, with a closed list of answers and a quote that code checks, works better.
        texts = {i["id"]: f"{i['title']} - {i['what_happened']}" for i in issues}
        texts |= {fid: f"{f['title']} - {f['what_happens']}" for fid, f in findings.items()}
        per_bug: dict[str, list[str]] = {b: [] for b in BUG_IDS}
        why: dict[str, list[str]] = {b: [] for b in BUG_IDS}
        for item_id, text in texts.items():
            one = structured(args.provider, model, ONE_ITEM_PROMPT.format(bugs=bugs_txt, item=text), one_item_model(BUG_IDS), client)
            quote_ok = len(one.quote.strip()) >= 4 and one.quote.strip().lower() in text.lower()
            if one.bug != "none" and not quote_ok:
                rejected_quotes.append(item_id)
                print(f"  judged {item_id}: {one.bug} REJECTED (quote not found in the item)")
                continue
            print(f"  judged {item_id}: {one.bug}" + (f'  "{one.quote.strip()}"' if one.bug != "none" else ""))
            if one.bug != "none":
                per_bug[one.bug].append(item_id)
                why[one.bug].append(f"{item_id}: {one.reasoning}")
        judgement = Judgement(matches=[BugMatch(bug_id=b, matched_ids=per_bug[b], reasoning=" | ".join(why[b]))
                                       for b in BUG_IDS])
    valid_ids = {i["id"] for i in issues} | set(findings)
    matches = {b["id"]: [] for b in BUGS}
    reasons = {}
    for m in judgement.matches:
        if m.bug_id in matches:
            matches[m.bug_id] += [x for x in m.matched_ids if x in valid_ids and x not in matches[m.bug_id]]
            reasons[m.bug_id] = m.reasoning

    def how_found(bug: str, persona: str) -> str:
        ids = matches[bug]
        if any(persona_of(x) == persona for x in ids if "#" in x):
            return "reported"
        if any(persona in findings[x].get("personas_affected", []) for x in ids if x in findings):
            return "review"
        return "-"

    matrix = {b["id"]: {p: how_found(b["id"], p) for p in personas} for b in BUGS}
    reported = [b["id"] for b in BUGS if any("#" in x for x in matches[b["id"]])]
    after_review = [b["id"] for b in BUGS if matches[b["id"]]]
    matched = {x for ids in matches.values() for x in ids}
    unplanted = [(i["id"], i["title"]) for i in issues if i["id"] not in matched] + \
                [(fid, f["title"]) for fid, f in findings.items() if fid not in matched]
    completed = sum(r["outcome"] == "completed" for r in runs)

    n_items = len(issues) + len(findings)
    overmatched = [b for b, ids in matches.items() if n_items >= 4 and len(ids) / n_items >= OVERMATCH_SHARE]

    result = {
        "run": str(run_dir), "judge_model": f"{args.provider}:{model}",
        "reported_detection_rate": len(reported) / len(BUGS),
        "after_review_detection_rate": len(after_review) / len(BUGS),
        "reported": reported, "after_review": after_review,
        "missed": [b["id"] for b in BUGS if b["id"] not in after_review],
        "issues_reported": len(issues), "findings": len(findings),
        "unplanted": [{"id": i, "title": t} for i, t in unplanted],
        "task_completion": f"{completed}/{len(runs)}",
        "matrix": matrix, "matches": matches, "reasoning": reasons,
        "judge_overmatched": overmatched, "rejected_quotes": rejected_quotes,
    }
    labels_file = run_dir / "labels.json"
    if labels_file.exists():
        labels = json.loads(labels_file.read_text(encoding="utf-8"))
        human = {b["id"] for b in BUGS if labels.get(b["id"])}
        judge = set(after_review)
        result["hand_checked"] = {
            "detection_rate": len(human) / len(BUGS), "found": sorted(human, key=lambda x: int(x[1:])),
            "judge_agreement": sum((b["id"] in human) == (b["id"] in judge) for b in BUGS) / len(BUGS),
            "judge_false_positives": sorted(judge - human, key=lambda x: int(x[1:])),
            "judge_false_negatives": sorted(human - judge, key=lambda x: int(x[1:])),
        }
    (run_dir / "eval.json").write_text(json.dumps(result, indent=2), encoding="utf-8")

    print(f"\nJudge: {result['judge_model']}")
    if overmatched:
        print(f"WARNING: the judge matched {', '.join(overmatched)} to half or more of all items. "
              "It is not discriminating; do not trust these numbers without a hand check.")
    print(f"Reported by personas:  {len(reported)}/{len(BUGS)} planted bugs ({result['reported_detection_rate']:.0%})")
    print(f"Found after review:    {len(after_review)}/{len(BUGS)} planted bugs ({result['after_review_detection_rate']:.0%})")
    print(f"Items: {len(issues)} reported issues, {len(findings)} merged findings; {len(unplanted)} match no planted bug")
    print(f"Task completion: {result['task_completion']}\n")
    print(f"{'bug':5} {'title':45} " + " ".join(f"{p[:9]:>9}" for p in personas))
    for b in BUGS:
        cells = " ".join(f"{matrix[b['id']][p]:>9}" for p in personas)
        print(f"{b['id']:5} {b['title'][:45]:45} {cells}")
    print("\n'reported' = the persona reported it; 'review' = a merged finding affecting that persona.")
    if "hand_checked" in result:
        h = result["hand_checked"]
        print(f"\nHand-checked (labels.json): {len(h['found'])}/{len(BUGS)} planted bugs found ({h['detection_rate']:.0%})")
        print(f"Judge agreed with the hand check on {h['judge_agreement']:.0%} of bugs; "
              f"wrongly credited {h['judge_false_positives'] or 'none'}, wrongly missed {h['judge_false_negatives'] or 'none'}")
    if unplanted:
        print("\nItems matching no planted bug (real problem or noise? decide by hand):")
        for i, t in unplanted:
            print(f"  {i}: {t}")
    print(f"\nSaved {run_dir / 'eval.json'}. Check the judge's matches by hand, especially with a small local judge.")


if __name__ == "__main__":
    main()
