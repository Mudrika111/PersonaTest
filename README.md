# PersonaTest

**Automated usability testing with AI personas that navigate your website in a real browser and report where they get stuck.**

## Overview

PersonaTest takes a URL and a task, such as *"buy a blue t-shirt in size M"*, and has five simulated users attempt it in a real Chromium browser:

- a 67-year-old first-time online shopper
- a blind user who relies on a screen reader
- an impatient student on a slow mobile connection
- a Hindi speaker with basic English
- an experienced online shopper (control persona)

Each persona thinks aloud, rates its frustration at every step, and reports problems as it encounters them. The output is an HTML report with step-by-step screenshots, frustration curves, and a prioritised list of recommended fixes.

## Motivation

Automated tests verify that a site **works**: *does the Buy button submit the order?* They rarely verify that people can **use** it: *can a 67-year-old find the Buy button?* Usability testing with real participants is slow and expensive, so many small teams skip it, and accessibility is the area most often left out.

PersonaTest provides an inexpensive first pass that runs in minutes. It is intended to complement, not replace, research with real users.

## Key features

- **Real browser sessions.** Personas interact with live pages through Playwright and Chromium, not with static HTML.
- **Genuinely different perception.** Differences between personas are enforced by the browser layer, not just the prompt: the screen-reader persona receives no screenshots, and the mobile persona runs on a phone viewport with emulated slow 3G.
- **Actionable reports.** Every session is replayed step by step, and findings from all personas are merged into a single prioritised list.
- **Hosted or local models.** Run with the Claude API for the best results, or entirely offline with an open-source vision model through Ollama.
- **Measurable accuracy.** Two bundled demo sites, each with ten deliberately planted usability bugs, and an LLM-as-judge scoring pipeline, make detection rates quantifiable.

## Screenshots

### Session replay

Each persona's session is replayed step by step: the screenshot it saw (with the element it used outlined in red), its reasoning, the action it took, the result, and its frustration level.

![One persona's session in the report: screenshots, thoughts, actions and frustration per step](docs/images/report-session.png)

### Demo shop with planted bugs

The bundled test site, "Kapda Bazaar", contains ten deliberately planted usability bugs so that results can be scored. Left: a discount popup with an undersized close button (bug B7). Right: a product page on the mobile persona's phone.

<p>
  <img src="docs/images/demo-shop-popup.png" alt="Demo shop home page covered by a discount popup with a tiny close button" width="62%">
  <img src="docs/images/demo-shop-mobile.png" alt="Product page on a phone-sized screen" width="30%">
</p>

### Persona-specific perception

Sighted personas receive a screenshot with numbered tags on every clickable element (set-of-marks prompting). The screen-reader persona receives **no image**: only the accessibility tree and the controls reachable by keyboard. On the same product page, its view contains no size options at all, because they are implemented as clickable `<div>` elements (bug B9), and the cart button appears only as "(unlabeled)" (bug B1).

<p>
  <img src="docs/images/perceive-sighted.jpg" alt="Product page screenshot with yellow numbered tags on each clickable element" width="48%">
  <img src="docs/images/perceive-screen-reader.png" alt="Text-only view for the screen-reader persona: accessibility tree and five reachable controls, no size options" width="48%">
</p>

## Architecture

```
             task + URL
                 |
   +-------------v--------------+        one loop per persona
   |  Persona agent (Claude)    |<-------------------------------+
   |  - persona system prompt   |                                |
   |  - picks ONE action/turn   |                                |
   |  - thought + frustration   |                                |
   +-------------+--------------+                                |
                 | tool call: click / type_text / scroll /       |
                 | select_option / go_back / wait /              |
                 | report_issue / finish                         |
   +-------------v--------------+                                |
   |  Browser layer (Playwright)|   new observation:             |
   |  - real Chromium           |   - sighted: screenshot with   |
   |  - mobile viewport, slow   |     numbered tags + element    |
   |    3G emulation            |     list                       |
   |  - screen reader: no image,|   - screen reader: the         |
   |    accessibility tree only |     accessibility tree only    |
   +-------------+--------------+--------------------------------+
                 |
   all personas' logs + issues
                 |
   +-------------v--------------+     +----------------------------+
   |  Findings merger (Claude,  |---->|  HTML report: screenshots, |
   |  structured output)        |     |  frustration curves, fixes |
   +----------------------------+     +----------------------------+
```

### Personas

| Persona | Perception | Device and network | Patience (max actions) |
|---|---|---|---|
| Kamala, 67: first-time online shopper | Screenshots | Desktop | 30 |
| Arjun, 29: blind, uses a screen reader | **No screenshots.** Only the accessibility tree and keyboard-reachable controls, identified by their accessible names. Clickable `<div>` elements are invisible to him. | Desktop | 35 |
| Riya, 21: in a hurry | Screenshots | 390×844 phone, touch, **emulated slow 3G** | 15 |
| Ramesh, 45: Hindi speaker, basic English | Screenshots; reasons in Hinglish | Desktop, `hi-IN` locale | 25 |
| Neha, 26: experienced shopper (control) | Screenshots | Desktop | 20 |

The control persona helps separate general problems from persona-specific ones: an issue that even an experienced shopper encounters affects everyone, while one that only Kamala encounters is specific to first-time users.

## Getting started

### Prerequisites

- Python 3.10 or later
- Either a Claude API account, or [Ollama](https://ollama.com) for local inference

### Installation

```powershell
git clone https://github.com/Mudrika111/PersonaTest.git
cd personatest
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
```

> **Note (Windows):** if `pip install` fails with a "long path" error, create the virtual environment in a shorter directory, such as `C:\venvs\personatest`.

### Option A: Claude API (recommended)

Authenticate in one of the following ways:

- Sign in through the browser with Anthropic's `ant` CLI: `ant auth login`
- Set `ANTHROPIC_API_KEY` to a key from the [Claude Console](https://platform.claude.com)
- Copy [.env.example](.env.example) to `.env` and add the key there (`.env` is listed in `.gitignore`)

Run all five personas against the bundled demo shop:

```powershell
python -m personatest --demo
```

The report opens automatically when the run completes.

The default model is `claude-opus-5-5` at `--effort medium`. To reduce cost, use `--model claude-sonnet-5-5` or `--effort low`. Each run prints its estimated cost.

### Option B: local model with Ollama (free)

1. Install [Ollama](https://ollama.com) and start it.
2. Download a small vision model (approximately 3 GB):
   ```powershell
   ollama pull qwen2.5vl:3b
   ```
   With a GPU that has about 22 GB of memory, use `gemma4:26b` instead (add `--model gemma4:26b` when you run): it gave the best results so far, see [Results](#results).
3. Run with `--provider ollama`:
   ```powershell
   python -m personatest --demo --provider ollama --personas power_user,senior
   ```

Because small local models cannot use native tool calling reliably, each reply from Ollama is constrained to a single JSON object matching a schema. Small models also tend to repeat their own earlier replies rather than react to the page, so the local model never sees its past replies: each turn it receives one fresh message containing the task, a compact log of previous steps and their results, and the current screen. The browser layer, personas, report, and evaluation are otherwise identical.

Expect local runs to be considerably slower and less capable than Claude, particularly without a GPU (tens of seconds per step on a laptop CPU). Start with one or two personas, and use `--model` to try a larger model such as `qwen2.5vl:7b` if your hardware allows.

### Option C: free GPU on Kaggle

No GPU? [notebooks/personatest_kaggle.ipynb](notebooks/personatest_kaggle.ipynb) runs the whole project on a free Kaggle GPU, using Ollama with the larger `qwen2.5vl:7b` model. Import the notebook into Kaggle, turn on **GPU** and **Internet** in the notebook settings, and run all cells. The report comes back as a zip in the Output panel.

## Web app

Prefer clicking to typing commands? A small [Streamlit](https://streamlit.io) app starts tests, shows the personas' progress live, and lets you browse every run: outcomes, frustration curves, each problem with its screenshot, the full report, and the score against the planted bugs. It can also import the results zip from the Kaggle notebook.

```powershell
pip install -r requirements-app.txt
streamlit run app.py
```

<p>
  <img src="docs/images/app-new-test.png" alt="PersonaTest web app: start a test by choosing the demo shop or your own website, a task, personas and the AI model" width="49%">
  <img src="docs/images/app-results.png" alt="PersonaTest web app: results of a run with outcomes per persona and frustration curves" width="49%">
</p>

The app runs the same command-line tool in the background and reads the run folders it writes, so both always agree.

## Usage

```powershell
# Test your own site with two personas, running two at a time, with visible browsers
python -m personatest --url https://example.com --task "Find the contact phone number" --personas senior,screen_reader --parallel 2 --headed

# Dry run with no model calls: save what each persona perceives on the first screen
python -m personatest --demo --preview
```

### Command-line options

| Option | Description | Default |
|---|---|---|
| `--url URL` | Website to test | |
| `--demo` | Serve and test a bundled demo site | |
| `--site` | Demo only: `shop` or `clinic` | `shop` |
| `--scenario` | Demo only: one task (`shop`, `bag`, `checkout`; for the clinic `book`, `time`, `details`), or `all` | the full journey |
| `--task TEXT` | What each persona should try to do | |
| `--personas LIST` | Comma-separated keys: `senior`, `screen_reader`, `impatient_mobile`, `low_english`, `power_user`. Or a no-persona [baseline](#baselines) on its own: `generic` (one agent) or `generic5` (five, same budget as the personas) | `all` |
| `--provider` | `claude` or `ollama` | `claude` |
| `--model` | Model name | `claude-opus-5-5` / `qwen2.5vl:3b` |
| `--effort` | `low`, `medium`, `high`, `xhigh`, `max` (Claude only) | `medium` |
| `--think` | Ollama only: let a thinking model reason before each step (slower) | off |
| `--parallel N` | Number of personas to run concurrently | `1` |
| `--out DIR` | Output folder for reports | `runs` |
| `--headed` | Show browser windows | off |
| `--preview` | Skip model calls; save each persona's perception | off |
| `--no-open` | Do not open the report when finished | off |
| `--port N` | Port for the demo site | `8765` |

## Evaluation

[demo_site/](demo_site) is a small shop, "Kapda Bazaar", containing **ten deliberately planted usability bugs**, documented in [demo_site/planted_bugs.json](demo_site/planted_bugs.json):

| ID | Bug |
|---|---|
| B1 | Icon-only cart button with no accessible label |
| B2 | Pale "Add to bag" button overshadowed by a promotional button |
| B3 | Form fields labelled only by placeholder text |
| B4 | Overly strict phone number validation |
| B5 | Loading spinner with no status message |
| B6 | Jargon ("Proceed to remittance") |
| B7 | Popup that is difficult to close |
| B8 | Vague error message shown at the top of the page |
| B9 | Size options that are not real form controls |
| B10 | No feedback after adding an item to the bag |

[demo_clinic/](demo_clinic) is a second, different kind of site: "Sehat Clinic", where a doctor is booked for a relative. Its ten bugs are documented in [demo_clinic/planted_bugs.json](demo_clinic/planted_bugs.json):

| ID | Bug |
|---|---|
| C1 | Departments named only in medical words ("Otorhinolaryngology") |
| C2 | Full times look like free ones, and clicking them silently does nothing |
| C3 | Later days hidden behind an unlabelled arrow |
| C4 | Paid membership ticked in advance |
| C5 | Date of birth must be month first, and nothing says so |
| C6 | An error empties the whole form |
| C7 | Grey Continue button that gives no reason |
| C8 | Terms checkbox that is not a real control |
| C9 | Chat bar covers the main button on phones |
| C10 | Booking fee first mentioned on the last page, in tiny pale text |

It was built after the personas, prompts and agent loop were finished, and none of them were changed for it, so it checks that the tool was not tuned to the shop. Its bugs and answer key were fixed before the first run. Eight of the ten can be seen on an ordinary desktop screen, so the generic agents can reach them; C8 needs a screen reader or keyboard and C9 a phone.

To score a completed demo run:

```powershell
python evals/score_run.py runs/<run folder>
```

The judge defaults to Claude. Pass `--provider ollama` to use the local model instead; it is a weaker judge, so its matches should be verified by hand.

Because the same bug can be described in many different ways, string matching is not sufficient. Instead, an LLM judge maps each reported issue to the planted bug it describes, and deterministic code then computes:

- **Detection rate:** the number of planted bugs found by at least one persona
- **Bug × persona matrix:** which persona found which bug (for example, whether the screen-reader persona finds the accessibility bugs)
- **Unplanted issues:** reports that match no planted bug. These require manual review; some are genuine problems and some are noise.

To validate the judge itself, label one run's matches by hand and compare them with `eval.json`.

### Baselines

A detection rate means little on its own, so simpler tools are scored on the same bugs:

| Baseline | Question it answers | How it runs |
|---|---|---|
| **axe-core** | Would a free rule-based checker have been enough? | No AI. A script walks it through every page and state of the site (for the shop: loading, popup open, item added, failed checkout) on a desktop and a phone screen. |
| **Single generic agent** | Do the personas add anything over one ordinary agent? | Same model, browser, tools, loop and interviews, but told only to test the site, with no person to play. It gets 35 actions, the most any persona has, and a phone number written with `+91` and spaces, so bug B4 is within its reach. |
| **Five generic agents** (`generic5`) | Is the personas' lead just extra attempts? | Five separate generic sessions, each with the step limit and checkout details of the persona it stands in for (125 actions in total, like the personas), and the same merge step. Only the character, device, network and screen reader are left out. |

```powershell
python evals/axe_baseline.py                                      # free, about 15 seconds; --site clinic for the second site
python -m personatest --demo --provider ollama --personas generic5 # or generic; or --provider claude
python evals/compare.py runs/<axe run> runs/<generic run> runs/<five-persona run>
```

`compare.py` scores each run from its `labels.json`, or from the judge's `eval.json` if there are no labels (marked "judge only"). Compare agent runs only when they use the same model and the same version of the code.

axe-core is deterministic, so its matches are a fixed table in [evals/axe_baseline.py](evals/axe_baseline.py). It gets full credit for two partial matches: for B2 it sees the low contrast but not the competing promo button, and for B3 it sees the unlabelled payment dropdown but accepts placeholders as names for the text boxes. On the clinic site, C10 is also partial: it sees that the fee is pale, not that it comes late.

**Budgets:** five personas have up to 125 actions per task and the single generic agent has 35, so part of a lead over it may come from extra attempts. `--personas generic5` removes that difference.

### Results

#### Shop: equal budgets, same model, same code, three rounds each

Both teams ran `gemma4:26b` through Ollama on one 22 GB GPU slice, on all three demo tasks (full purchase, open the bag, check out). The five generic agents had the same step limits and checkout details as the personas, but no character, device, slow network or screen reader. Two sessions ran at a time, so clock time is shorter than the 14-16 minutes of added-up session time that `compare.py` prints.

| System | Bugs reported, per round | Bugs found after review, per round | Tasks completed | Actions, all rounds | Clock time per round |
|---|---|---|---|---|---|
| **Five personas** | **2, 4, 4** of 10 | **6, 5, 5** of 10 | 29/45 (64%) | 437 | 8 min |
| Five generic agents | 1, 1, 1 of 10 | 3, 3, 3 of 10 | 30/45 (67%) | 549 | 9-10 min |
| axe-core 4.14.1 (deterministic, one run) | 3 of 10 | n/a | n/a | n/a | 14 s |

| Planted bug | Five personas | Five generic agents | axe-core |
|---|---|---|---|
| B1 Icon-only cart button | R in 2 rounds‡, m in 1 | | R |
| B2 Pale "Add to bag" beside a loud promo button | m in 1 | | R† |
| B3 Placeholders instead of labels | | | R† |
| B4 Strict phone format with no hint | | m in 3 | |
| B5 Slow, silent spinner | | | |
| B6 Jargon in buttons and headings | m in 3 | m in 3 | |
| B7 Hard-to-close popup | | | |
| B8 Vague error at the top of the page | R in 3 | R in 3 | |
| B9 Sizes are not real controls | R in 3 | | |
| B10 No feedback after "Add to bag" | R in 2, m in 1 | | |

R = reported by an agent or tool; m = recovered only by the merge step from the step logs. ‡ Borderline: the screen-reader user reported finding no cart button or link at all, which fits a button with no name.

B7 counts only if an item says the popup is hard to close and the step log agrees. In round 1 a merged finding said personas had to "hunt for a close button", but the log shows each of them closing it on the first try, so it gets no credit.

What this shows, and what it does not:

- **The personas' lead is not just extra attempts.** With equal limits they found 5-6 bugs per round against 3, using fewer actions. B1, B9 and B10 were found in every round by the personas and never by the generic agents.
- **Much of that lead comes from perceiving the page differently.** B9 and the direct reports of B1 came only from the screen-reader persona.
- **Generic agents found something the personas missed.** They worked out in all three rounds that the phone format was being rejected (B4); the personas reported the vague error (B8) but not its cause.
- **Personas are not better at finishing tasks.** Completion was about the same (29 and 30 of 45).
- **The tools complement each other.** All three together cover 8 of the 10 bugs; B5 and B7 were missed by everything.

#### Clinic: does it hold on a site the tool was not built on?

Same model, server, budgets and agent code as the shop comparison, three rounds each, on the clinic's three tasks (book from the home page, choose a time, fill in the details).

| System | Bugs reported, per round | Bugs found after review, per round | Tasks completed | Actions, all rounds | Clock time per round |
|---|---|---|---|---|---|
| **Five personas** | **3, 5, 4** of 10 | **4, 7, 5** of 10 | 11/45 (24%) | 689 | 14-16 min |
| Five generic agents | 3, 3, 2 of 10 | 5, 3, 3 of 10 | 15/45 (33%) | 848 | 16-18 min |
| axe-core 4.14.1 (deterministic, one run) | 2 of 10 | n/a | n/a | n/a | 7 s |

| Planted bug | Five personas | Five generic agents | axe-core |
|---|---|---|---|
| C1 Medical words only | m in 1 | | |
| C2 Full times look free | R in 3 | R in 3 | |
| C3 Unlabelled arrow to later days | m in 2 | | R |
| C4 Paid membership ticked in advance | | | |
| C5 Month-first date, not explained | R in 3 | R in 3 | |
| C6 An error empties the form | R in 1 | m in 2 | |
| C7 Grey Continue button gives no reason | R in 3 | R in 2 | |
| C8 Terms checkbox is not a real control | | m in 1§ | |
| C9 Chat bar covers the button on phones | R in 2, m in 1 | | |
| C10 Late booking fee in pale text | | | R† |

§ The finding calls it "just a clickable div", which leads to the bug, but the tool's own list of controls uses those words. C2 is credited for the symptom ("I clicked 10:00 am and it was not selected"); no agent worked out that the time was full.

What this shows, and what it does not:

- **The personas still led on average, but by less, and not in every round.** They found 5.3 bugs per round against 3.7 (on the shop, 5.3 against 3). In round 1 the generic agents found more, 5 against 4.
- **Part of the lead is the phone.** C9 can only be seen on a phone, which no generic agent uses. Without the two device-specific bugs (C8 and C9), the averages are 4.3 against 3.3.
- **The screen-reader persona was stopped by C8 but never named it.** It blamed the Continue button and the membership checkbox. It also saw that the membership was ticked in advance (C4) in every round, but never reported it.
- **C10 was hardly tested.** Only one of 60 sessions that could have reached the last page did, because the date field (C5) stopped almost everyone.
- **Reports were repetitive again.** The personas filed 134 reports, and 55 more were blocked as repeats; many of the 134 describe the same date or Continue problem in new words. The generic agents filed 48.
- All three tools together cover 9 of the 10 bugs; C4 was missed by everything.

#### Effect of blocking repeated reports

An earlier three-round run used the same model and personas without this feature, and a single generic agent (35 actions per task) as the baseline.

| Three rounds, five personas | Before | After |
|---|---|---|
| Reports filed | 387 | 48 (plus 40 repeats caught) |
| Bugs reported, per round | 3, 4, 3 | 2, 4, 4 |
| Bugs found after review, per round | 5, 5, 5 | 6, 5, 5 |
| Tasks completed | 27/45 | 29/45 |

Reports became far easier to read, but the number of bugs found barely changed. In the earlier run the single generic agent found 1 bug per round and completed 4 of 9 tasks.

**How the model was chosen:** `qwen3.6:27b`, `gemma4:26b` and `qwen3.5:9b` were each tried with thinking on and off, using one persona (Neha) on the three tasks. The rule, fixed before the results were seen, was most tasks completed, then fastest; bugs found played no part. Four settings completed all three tasks and `gemma4:26b` without thinking was the fastest. That is one session per task, so it is a quick filter, not a ranking of models.

**Who checked the matches:** for these comparisons an AI assistant (Claude) read all the reports and findings and matched them to the planted bugs; the matches are in each run's `labels.json`. The project's author then reviewed the seven closest calls (C1, C2, C8 and C9 on the clinic; B1, B2 and B4 on the shop) against the exact report text and accepted all seven. The other matches have not been checked by a person.

#### Earlier single runs

These used older versions of the code and only the full-purchase task, so do not compare them with the tables above.

The detection rates for the persona runs below were verified by hand: each match proposed by the judge was reviewed, and only correct matches were retained (recorded in `labels.json` in the run folder). *Reported* counts bugs that a persona reported directly; *after review* also includes findings the merger recovered from the step logs.

| Run | Provider and model | Bugs reported | Bugs found after review | Task completion | Time | Cost |
|---|---|---|---|---|---|---|
| Neha only, after the fixes below | Ollama `qwen2.5vl:3b`, laptop CPU | 0/10 | 2/10 (popup, size options) | 0/1 | 18 min | $0 |
| All five personas | Ollama `qwen2.5vl:3b`, laptop CPU | 0/10 | 3/10 (slow loading, pale "Add to bag", size options) | 0/5 | 79 min | $0 |
| All five personas | Ollama `qwen2.5vl:7b`, free Kaggle T4 GPU | 3/10 (size options, no feedback after "Add to bag", pale "Add to bag"\*) | merge step failed (fixed since) | 0/5 | 9 min | $0 |
| Baseline: axe-core 4.14.1 | none (rule-based) | 3/10 (icon-only cart button, pale "Add to bag"†, unlabelled payment dropdown†) | n/a | n/a | 14 s | $0 |
| Baseline: single generic agent | Ollama `qwen2.5vl:3b`, laptop CPU | 0/10 | 0/10 | 0/1 | 24 min | $0 |
| All five personas | Claude `claude-opus-5-5` | *Pending* | | | | |

\* Borderline match: the persona said the button was "not visible", which fits a pale button but is not certain.

† Partial match, given full credit (see [Baselines](#baselines)).

The generic agent ran on newer code than the five-persona runs above (it is also asked what went wrong when stuck or leaving), so those rows do not show which approach is better.

In the five-persona run, Riya's session terminated at step 11 due to a race between page navigation and screen capture; this has since been fixed. The local 3B judge agreed with the manual review on only 40–50% of bugs, mostly by crediting bugs that no persona had found, so local scores should always be verified by hand.

On the Kaggle GPU the 7B model took about 5 seconds per step instead of about 80 on the laptop CPU, and it reported 10 issues itself where the 3B model reported 2. The 7B judge agreed with the hand check on 6 of 10 bugs. Riya, on the slow phone connection, gave up before her first action ("I couldn't wait for the page to load"): a realistic reaction to the slow, silent spinner (B5), but she reported no issue, so it does not count. The step that merges findings failed on this run; it now shortens repeated steps, retries once, and can be re-run on a finished run with `python -m personatest.summarize runs/<run folder>`.

### Findings from local-model runs

1. **Small models copy their own past replies.** Given the full conversation history, the 3B model repeated the same thought and action ("type 'blue cotton t-shirt' in Search") for 12 steps, ignoring feedback that nothing had changed. Rebuilding a single fresh prompt each turn from a compact action log resolved this: reasoning began responding to the page, and frustration ratings began to vary.
2. **Agents must be told when they are looping.** The agent loop now appends "Nothing visible changed" and "You have repeated the same actions" to action results ([agent.py](personatest/agent.py)).
3. **A 3B model can navigate but rarely reports problems.** The model encountered the planted bugs (clicking size M eight times while noting "I'm not sure which one") but almost never called `report_issue`. The merger step recovers some of these from the logs, which is why both figures are reported.
4. **Model size and hardware matter more than prompt tweaks.** Moving from the 3B model on a laptop CPU to the 7B model on a free GPU made runs about 15 times faster per step and took reported bugs from 0 to 3 of 10, with no code changes.
5. **Judges must themselves be evaluated.** Asking the small judge about all bugs at once produced unusable output; asking about one bug at a time produced answers, but overly generous ones. This motivated the manual labels and the agreement score in [evals/score_run.py](evals/score_run.py).

## Testing

The test suite requires no API key and runs on every push via GitHub Actions ([.github/workflows/tests.yml](.github/workflows/tests.yml)).

```powershell
python tests/test_browser_flow.py   # Scripted checkout through the browser layer; verifies the planted bugs behave as intended
python tests/test_agent_loop.py     # Real agent loop against a mock Claude API; validates every request's structure
python tests/test_ollama_backend.py # Same loop against a mock Ollama server; validates the JSON protocol and context trimming
python tests/test_baselines.py      # axe-core on the demo shop, the generic agent's prompts, and the comparison table
python tests/test_clinic_site.py    # Every planted bug on the clinic site, and that its tasks can still be finished
python tests/test_long_pages.py     # The screen reader hears long pages in parts; long dropdown lists are not cut off silently
python tests/test_w3c_site.py       # W3C's demo site as served for testing (skipped until `python -m personatest.w3c_site` has downloaded it)
```

## Project structure

```
personatest/
  personas.py     Definitions of the five simulated users
  browser.py      Perception (screenshots, accessibility tree) and actions via Playwright
  agent.py        Agent loop and step log, shared by both backends
  backends.py     Claude backend (native tool use) and Ollama backend (JSON schema)
  llm.py          Ollama HTTP client; structured responses from either model
  env.py          Loads the API key from .env
  summarize.py    Merges all personas' issues into prioritised findings
  report.py       HTML report generation
  w3c_site.py     Downloads W3C's Before and After Demonstration and serves it locally for testing
  __main__.py     Command-line interface
demo_site/        Demo shop with planted bugs and answer key
demo_clinic/      Demo clinic booking site with planted bugs and answer key
evals/            Scoring against the planted bugs, baselines, comparison table (axe-core is vendored, MPL-2.0)
tests/            Tests that require no API key
docs/images/      README screenshots
```

## Implementation details

| Technique | Location |
|---|---|
| Agent with tool use (hand-written loop shared by all models) | [personatest/agent.py](personatest/agent.py) |
| Two model backends behind a common interface: hosted (Claude) and local open-source (Ollama) | [personatest/backends.py](personatest/backends.py) |
| Constrained decoding: local model replies forced to match a JSON schema | `ACTION_SCHEMA` in backends.py |
| Context management for small models: each turn is a fresh prompt built from a compact action log, never the model's own past replies | `OllamaBackend._messages` |
| Loop detection: the agent is notified when nothing changed (in the text or the screenshot) or when it repeats itself | `loop_feedback` in agent.py |
| Stuck and exit interviews: a persona that loops or leaves without finishing is asked what went wrong; for the local model the answer is constrained to a problem report. Answers are labelled so scoring can tell them apart. | `_interview` in agent.py, `ISSUE_SCHEMA` in backends.py |
| Vision: screenshots as model input | `Observation` in [personatest/browser.py](personatest/browser.py) |
| Set-of-marks prompting (numbered tags on elements) | `BADGES_JS` in browser.py |
| Persona prompting and role-play | [personatest/personas.py](personatest/personas.py), `system_prompt()` |
| Strict tool schemas (inputs always conform to the schema) | `TOOLS` in backends.py |
| Structured outputs (Pydantic) | [personatest/summarize.py](personatest/summarize.py), [evals/score_run.py](evals/score_run.py) |
| LLM-as-judge evaluation | [evals/score_run.py](evals/score_run.py) |
| Prompt caching of the growing conversation | `cache_control` in `ClaudeBackend.decide` |
| Mid-conversation system message (patience warning) | `ClaudeBackend.warn` |
| Refusal fallback to an alternative model | `fallbacks="default"` in `ClaudeBackend.decide` |
| Per-persona cost and latency tracking | `Usage` in backends.py |

### Tech stack

- **Python** with **Playwright** (Chromium; mobile and slow-network emulation via the Chrome DevTools Protocol)
- **Anthropic Python SDK** (Claude)
- **Ollama** with `qwen2.5vl:3b` or `gemma4:26b` (local vision models)
- **Pydantic** (structured outputs)
- Plain HTML, CSS, and JavaScript for the report and the demo shop

## Limitations

- **Simulated users are not real users.** A language model role-playing a 67-year-old is still more capable than most first-time users, so results should be treated as a lower bound on how confusing a site is.
- **Screen-reader output is approximate.** The screen-reader persona relies on the browser's accessibility tree and does not reproduce exactly what NVDA or VoiceOver would announce.
- **Results are non-deterministic.** Outcomes vary between runs; repeat important checks.
- **Measured on two small demo sites.** Both were built by this project, with ten planted bugs each, so the detection rates do not predict performance on real sites.
- **Repeat detection is approximate.** It compares words, so a reworded or translated repeat can still slip through. Blocked repeats are kept in `run.json` under `repeats`.

## Responsible use

Only test sites that you own or have permission to test. On third-party sites, restrict tasks to read-only actions (for example, "find the admission fees") and never submit forms. Personas use only the fictitious details defined in [personatest/personas.py](personatest/personas.py).

## Roadmap

- [ ] Test on a site whose problems were planted or documented by someone else
- [ ] Group reworded reports of the same problem
- [ ] Run on every pull request via a GitHub Action and compare reports across versions
- [ ] Add automated WCAG checks (axe-core) alongside persona findings
- [ ] GIF replay of each session
- [ ] Additional personas: colour-blind user, keyboard-only user, user with a hand tremor

## License

Released under the [MIT License](LICENSE).
