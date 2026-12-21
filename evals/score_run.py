"""Scores a PersonaTest run on the demo shop against the planted bugs.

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

from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from personatest.env import load_env  # noqa: E402
from personatest.llm import DEFAULT_MODELS, structured  # noqa: E402

load_env()
BUGS = json.loads((ROOT / "demo_site" / "planted_bugs.json").read_text(encoding="utf-8"))


class BugMatch(BaseModel):
    bug_id: str
    matched_ids: list[str]
    reasoning: str


class Judgement(BaseModel):
    matches: list[BugMatch]


class OneBug(BaseModel):
    reasoning: str
    matched_ids: list[str]


ONE_BUG_PROMPT = """A demo website has this deliberately planted usability bug:

{bug}

An automated usability-testing tool produced these items (id: title - description):

{items}

Which items describe this same problem? An item matches if a developer reading it would be led to this bug, even if it
is worded differently or only describes the symptom. Most items will NOT match. First give one short sentence of
reasoning, then list the matching ids (an empty list if none match)."""


JUDGE_PROMPT = """You are grading an automated usability-testing tool. A demo website has these deliberately planted bugs:

{bugs}

The tool produced these items (id: title - description). Ids like "senior#2" are issues a simulated user reported;
ids like "F3" are findings a review step wrote after reading the users' step logs:

{items}

For EVERY planted bug, list the ids of items that describe that same underlying problem. An item matches if a
developer reading it would be led to the planted bug, even if it is worded differently or only describes the symptom.
Do not match an item to a bug just because it is on the same page. One item can match more than one bug only if it
clearly describes both. Give one short sentence of reasoning per bug."""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--provider", choices=["claude", "ollama"], default="claude",
                    help="Model that judges the matches. A small local model is a weaker judge; check its matches by hand.")
    ap.add_argument("--model", help="Defaults to claude-opus-5-5, or qwen2.5vl:3b with Ollama")
    args = ap.parse_args()
    run_dir = Path(args.run_dir)
    data = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))

    issues = [i for r in data["runs"] for i in r["issues"]]
    findings = {f"F{n}": f for n, f in enumerate((data.get("findings") or {}).get("findings", []), 1)}
    personas = [r["persona_key"] for r in data["runs"]]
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
    if args.provider == "claude":
        judgement = structured(args.provider, model, JUDGE_PROMPT.format(bugs=bugs_txt, items=items_txt), Judgement, client)
    else:
        # Small local models do much better with one simple question per bug than with the whole grid at once.
        judgement = Judgement(matches=[])
        for b in BUGS:
            one = structured(args.provider, model, ONE_BUG_PROMPT.format(
                bug=f"{b['title']} - {b['description']}", items=items_txt), OneBug, client)
            judgement.matches.append(BugMatch(bug_id=b["id"], matched_ids=one.matched_ids, reasoning=one.reasoning))
            print(f"  judged {b['id']}: {one.matched_ids}")
    valid_ids = {i["id"] for i in issues} | set(findings)
    matches = {b["id"]: [] for b in BUGS}
    reasons = {}
    for m in judgement.matches:
        if m.bug_id in matches:
            matches[m.bug_id] += [x for x in m.matched_ids if x in valid_ids and x not in matches[m.bug_id]]
            reasons[m.bug_id] = m.reasoning

    def how_found(bug: str, persona: str) -> str:
        ids = matches[bug]
        if any(x.split("#")[0] == persona for x in ids if "#" in x):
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
    completed = sum(r["outcome"] == "completed" for r in data["runs"])

    result = {
        "run": str(run_dir), "judge_model": f"{args.provider}:{model}",
        "reported_detection_rate": len(reported) / len(BUGS),
        "after_review_detection_rate": len(after_review) / len(BUGS),
        "reported": reported, "after_review": after_review,
        "missed": [b["id"] for b in BUGS if b["id"] not in after_review],
        "issues_reported": len(issues), "findings": len(findings),
        "unplanted": [{"id": i, "title": t} for i, t in unplanted],
        "task_completion": f"{completed}/{len(data['runs'])}",
        "matrix": matrix, "matches": matches, "reasoning": reasons,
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
