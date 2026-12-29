"""The persona agent loop, shared by every model backend.

Each turn the model sees what the persona perceives, picks ONE action
(click, type, scroll ...), and says what the person is thinking and how
frustrated they are. The loop executes the action in a real browser, takes
a new observation, and hands it back. It ends when the persona calls
`finish` or runs out of patience (the step limit).

Small models often struggle without saying why. So the loop also asks the
persona directly, in two moments, to report what went wrong:
- when they are stuck (the same action repeated several times), and
- when they leave without finishing the task (an "exit interview").
These answers are recorded as issues with `source` "stuck" or "exit".
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from .backends import ACTIONS, CATEGORIES, SEVERITIES, Result
from .browser import ActionError, BrowserSession
from .personas import Persona


def system_prompt(p: Persona) -> str:
    if p.screen_reader:
        senses = (
            "You cannot see the screen. Each turn you get what your screen reader announces: the page's "
            "accessibility tree and a numbered list of the controls you can reach. Use those numbers in "
            "actions. If something is not in that list, you cannot use it."
        )
    else:
        device = "a phone" if p.is_mobile else "a computer"
        senses = (
            f"You are using {device}. Each turn you get a screenshot of what is on the screen, with small "
            "yellow numbers on clickable things, plus a list of those things. The numbers exist only so you "
            "can say what you click; the real person does not see them. Judge the page by how it looks."
        )
    if not p.role_play:
        return generic_prompt(p, senses)
    return f"""You are role-playing a real person in a usability study of a website. Stay in character the whole time.

WHO YOU ARE
{p.description}

HOW YOU EXPERIENCE THE WEBSITE
{senses}

RULES
- Act one step at a time: one action per turn.
- Behave the way this person really would, including their mistakes and hesitations. Do not use knowledge or skills they don't have.
- In every action, give `thought` (what they are thinking, in their voice) and `frustration` (0-10).
- The moment something confuses you, slows you down, blocks you, or makes you unsure, report it as an issue and describe concretely what you experienced. Report each distinct problem once.
- Finish when the task is done, or when this person would realistically give up (frustration 9 or more, or stuck with no idea what to do).
- You have at most {p.max_steps} actions before you run out of patience.
- Use only the personal details given in your task. Never invent other personal data."""


def generic_prompt(p: Persona, senses: str) -> str:
    """The baseline agent: same rules and reporting duties as a persona, minus the person."""
    return f"""You are an AI agent testing the usability and accessibility of a website by carrying out a task on it.

HOW YOU EXPERIENCE THE WEBSITE
{senses}

RULES
- Act one step at a time: one action per turn.
- In every action, give `thought` (your reasoning) and `frustration` (0-10: how hard the website is making the task).
- The moment you notice something that could confuse, slow down or block users, report it as an issue and describe it concretely. Report each distinct problem once.
- Finish when the task is done, or when you are stuck with no idea what to do.
- You have at most {p.max_steps} actions.
- Use only the personal details given in your task. Never invent other personal data."""


def task_message(task: str, p: Persona) -> str:
    details = "\n".join(f"- {k}: {v}" for k, v in p.details.items())
    return (f"YOUR TASK: {task}\n\nIf the website asks for your details, use these:\n{details}\n\n"
            "You have just opened the website.")


def repeat_count(history: list, period: int) -> int:
    """How many times the last `period` actions repeat back to back,
    e.g. [A, B, A, B] -> 2 for period 2."""
    if len(history) < 2 * period:
        return 1
    last, n, i = history[-period:], 1, len(history) - 2 * period
    while i >= 0 and history[i:i + period] == last:
        n += 1
        i -= period
    return n


def loop_feedback(history: list, changed: bool, looks_changed: bool = False) -> str:
    """Feedback the loop adds to an action's result, so the model notices
    when nothing happened or when it is going round in circles.
    changed: the page's text or controls differ. looks_changed: only the picture differs."""
    notes = []
    if not changed and looks_changed:
        notes.append("The page looks almost the same; only something small changed in how it looks.")
    elif not changed:
        notes.append("Nothing visible changed on the page after that action.")
    if repeat_count(history, 1) >= 3 or repeat_count(history, 2) >= 2:
        notes.append("You have now repeated the same action(s) several times on this page without getting closer to "
                     "your goal. Stop and think: is it not working, or is something unclear? Try something different, "
                     "and if the website confused you, report that as an issue.")
    return (" " + " ".join(notes)) if notes else ""


@dataclass
class Step:
    n: int
    action: str
    args: dict
    thought: str
    frustration: int
    result: str
    url: str
    screenshot: str | None


@dataclass
class Issue:
    id: str
    title: str
    what_happened: str
    severity: str
    category: str
    step: int
    screenshot: str | None
    source: str = "during"  # during: reported unprompted; stuck / exit: answered when asked


STUCK_REPEATS = 4

REPEAT_OVERLAP = 0.5  # share of a new report's words that an earlier report already used

_FILLER = set("a an and any are as at be been but by can cannot could did do does for from had has have i if in is it "
              "its just me my no not of on or so that the there this to was were what when which with would you".split())


def _words(title: str, text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", f"{title} {text}".lower()) if len(w) > 1 and w not in _FILLER}


def earlier_report(issues: list["Issue"], title: str, what_happened: str) -> "Issue | None":
    """The report this one repeats, if any. Compares with one earlier report at a time and measures how much
    of the NEW text was already said, so a report that adds a second problem still counts as new."""
    new = _words(title, what_happened)
    if not new:
        return None
    share, best = max(((len(new & _words(i.title, i.what_happened)) / len(new), i) for i in issues),
                      key=lambda x: x[0], default=(0, None))
    return best if share >= REPEAT_OVERLAP else None


ALREADY_REPORTED = ("You already reported this problem ('{title}'), so it was not recorded again. "
                    "Do something different now, or finish if you cannot get any further.")

STUCK_QUESTION = ("Pause. You have now done the same thing {n} times and it is not getting you closer to your goal. "
                  "As this person, what is going wrong? Use report_issue to describe it: what you were trying to do, "
                  "what you expected to happen, and what actually happened. Do not take another action yet.")

EXIT_QUESTION = ("The session is over: this person is leaving without finishing the task. In their own words, what "
                 "stopped them or slowed them down? Use report_issue for each problem they have not reported yet "
                 "(what they tried, what they expected, what happened). If there is nothing new to report, call finish.")


def plain(text: str, p: Persona) -> str:
    """The loop's messages speak to a person in character; reword them for the baseline agent."""
    if p.role_play:
        return text
    for a, b in (("As this person, what", "What"), ("this person is leaving", "you are stopping"),
                 ("In their own words, what stopped them or slowed them down?", "What stopped you or slowed you down?"),
                 ("they have not reported yet (what they tried, what they expected",
                  "you have not reported yet (what you tried, what you expected"),
                 ("Stay in character and continue", "Continue"),
                 ("This person has only 3 actions of patience left", "You have only 3 actions left")):
        text = text.replace(a, b)
    return text


@dataclass
class PersonaRun:
    persona_key: str
    persona_name: str
    tagline: str
    outcome: str = "error"
    summary: str = ""
    steps: list[Step] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    # Reports that only repeated an earlier one: kept for checking, not counted as issues.
    repeats: list[dict] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    cost_usd: float = 0.0
    seconds: float = 0.0
    model_seconds: float = 0.0
    model_calls: int = 0
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class PersonaAgent:
    def __init__(self, make_backend: Callable[[], object], headless: bool = True, log=print):
        """`make_backend` returns a fresh ClaudeBackend or OllamaBackend for each persona."""
        self.make_backend = make_backend
        self.headless = headless
        self.log = log

    def run(self, persona: Persona, url: str, task: str, out_dir: Path, init_script: str | None = None,
            done_url: str | None = None) -> PersonaRun:
        """done_url: part of the address of the page that proves the task is done. When given, a
        "completed" claim made anywhere else is refused and the persona carries on."""
        run = PersonaRun(persona.key, persona.name, persona.tagline)
        backend = self.make_backend()
        shots = out_dir / persona.key
        shots.mkdir(parents=True, exist_ok=True)
        t_start = time.time()
        try:
            with BrowserSession(persona, self.headless, init_script) as br:
                br.goto(url)
                obs = br.observe()
                backend.start(system_prompt(persona), task_message(task, persona), obs.text, obs.image)
                actions = nudges = 0
                warned = False
                history: list[tuple] = []
                stuck_on: set[tuple] = set()  # actions we already asked about, so we ask once per loop
                while True:
                    calls, refusal = backend.decide()
                    run.model_calls += 1
                    if refusal:
                        run.outcome, run.error = "error", refusal
                        break
                    if run.model_calls > 3 * persona.max_steps:
                        # Reporting is free, so a model could report forever without ever acting.
                        run.outcome, run.summary = "ran_out_of_patience", "Kept talking without getting anywhere."
                        break
                    if not calls:
                        nudges += 1
                        if nudges > 3:
                            run.outcome, run.error = "error", "The agent stopped choosing valid actions."
                            break
                        backend.nudge(plain("Stay in character and continue with one action. Finish if you are done or giving up.", persona))
                        continue
                    nudges = 0

                    results, finished = [], False
                    for call in calls:
                        a = call.input
                        if call.name == "report_issue":
                            old = self._record_issue(run, br, shots, persona, a, actions, "during")
                            results.append(Result(call, ALREADY_REPORTED.format(title=old.title), is_error=True) if old
                                           else Result(call, "Noted. Continue."))
                        elif call.name == "finish":
                            if a.get("outcome") == "completed" and done_url and done_url not in br.page.url:
                                results.append(Result(call, "You are not done yet: this page does not confirm that the task "
                                                      "succeeded. Look at the page again and carry on, or finish as gave_up.",
                                                      is_error=True))
                                continue
                            run.outcome = a.get("outcome") if a.get("outcome") in ("completed", "gave_up", "blocked") else "gave_up"
                            run.summary = str(a.get("summary", ""))
                            results.append(Result(call, "Session ended."))
                            finished = True
                        elif call.name in ACTIONS:
                            actions += 1
                            shot = br.save_screenshot(shots / f"step_{actions:02d}.jpg", a.get("element_id"))
                            try:
                                result = br.act(call.name, a)
                            except ActionError as e:
                                result = str(e)
                            frustration = a.get("frustration", 0)
                            frustration = max(0, min(10, frustration if isinstance(frustration, int) else 0))
                            args = {k: v for k, v in a.items() if k not in ("thought", "frustration", "what_changed")}
                            run.steps.append(Step(actions, call.name, args, str(a.get("thought", "")), frustration,
                                                  result, br.page.url, shot))
                            self.log(f"  [{persona.key}] {actions:02d} {call.name} {args} | frustration {frustration} | {a.get('thought', '')}")
                            before = obs
                            obs = br.observe()
                            # Reading on through a long page is progress, not repetition.
                            where = br.page.url + (f" part {br.sr_part}" if br.sr_parts > 1 else "")
                            history.append((call.name, json.dumps(args, sort_keys=True), where))
                            result += loop_feedback(history, changed=obs.text != before.text,
                                                    looks_changed=obs.image != before.image)
                            results.append(Result(call, result + "\n\n" + obs.text, obs.image))
                            if done_url and done_url in br.page.url and not finished:
                                # The page itself proves success: don't let the persona wander off afterwards.
                                run.outcome, run.summary = "completed", f"Reached the confirmation page ({br.page.url})."
                                finished = True
                                break
                        else:
                            results.append(Result(call, f"Unknown action {call.name}.", is_error=True))
                    backend.add_results(results)
                    if finished:
                        if run.outcome != "completed":
                            self._interview(backend, run, br, shots, persona, actions, EXIT_QUESTION, "exit")
                        break
                    n = repeat_count(history, 1)
                    if history and n >= STUCK_REPEATS and history[-1] not in stuck_on:
                        stuck_on.add(history[-1])
                        self._interview(backend, run, br, shots, persona, actions,
                                        STUCK_QUESTION.format(n=n), "stuck")
                    remaining = persona.max_steps - actions
                    if remaining <= 0:
                        run.outcome = "ran_out_of_patience"
                        run.summary = run.summary or f"Used all {persona.max_steps} actions without finishing."
                        self._interview(backend, run, br, shots, persona, actions, EXIT_QUESTION, "exit")
                        break
                    if remaining == 3 and not warned:
                        backend.warn(plain("This person has only 3 actions of patience left. Report any problems you have not reported yet.", persona))
                        warned = True
        except Exception as e:  # API error, Ollama down, browser crash: keep the other personas going
            run.outcome, run.error = "error", f"{type(e).__name__}: {e}"
        u = backend.usage
        run.usage, run.cost_usd, run.model_seconds = u.as_dict(), u.cost_usd, u.model_seconds
        run.seconds = time.time() - t_start
        return run

    def _record_issue(self, run: PersonaRun, br: BrowserSession, shots: Path, persona: Persona,
                      a: dict, step: int, source: str) -> Issue | None:
        """Records a new issue. If it repeats an earlier one, returns that one instead."""
        title, text = str(a.get("title", "")), str(a.get("what_happened", ""))
        old = earlier_report(run.issues, title, text)
        if old:
            run.repeats.append({"of": old.id, "title": title, "what_happened": text, "step": step, "source": source})
            self.log(f"  [{persona.key}] repeat of {old.id}: {title}")
            return old
        idx = len(run.issues) + 1
        shot = br.save_screenshot(shots / f"issue_{idx:02d}.jpg", a.get("element_id") or None)
        issue = Issue(f"{persona.key}#{idx}", title, text,
                      a.get("severity") if a.get("severity") in SEVERITIES else "minor",
                      a.get("category") if a.get("category") in CATEGORIES else "clarity",
                      step, shot, source)
        run.issues.append(issue)
        tag = "" if source == "during" else f" [asked: {source}]"
        self.log(f"  [{persona.key}] ISSUE ({issue.severity}){tag}: {issue.title}")
        return None

    def _interview(self, backend, run: PersonaRun, br: BrowserSession, shots: Path, persona: Persona,
                   step: int, question: str, source: str, rounds: int = 2) -> int:
        """Asks the persona a direct question and accepts only report_issue
        (or finish, meaning "nothing to add"). Takes no browser action.
        Returns how many issues were reported."""
        added = 0
        for _ in range(rounds):
            calls, refusal = backend.ask(plain(question, persona))
            run.model_calls += 1
            if refusal or not calls:
                break
            results, declined = [], False
            for call in calls:
                if call.name == "report_issue":
                    if self._record_issue(run, br, shots, persona, call.input, step, source):
                        results.append(Result(call, "You already reported that problem."))
                        declined = True  # nothing new to add
                    else:
                        results.append(Result(call, "Noted. Thank you."))
                        added += 1
                elif call.name == "finish":
                    results.append(Result(call, "Understood."))
                    declined = True
                else:
                    results.append(Result(call, "That action was not taken: answer the question with report_issue first.",
                                          is_error=True))
            backend.add_results(results)
            if added or declined:
                break
        return added
