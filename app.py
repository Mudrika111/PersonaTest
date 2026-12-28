"""PersonaTest web app: start a test, watch the personas live, and browse results.

    pip install -r requirements-app.txt
    streamlit run app.py

The app runs the same command-line tool in the background (python -m personatest ...)
and reads the run folders it writes, so the web app and the command line always agree.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

ROOT = Path(__file__).resolve().parent
RUNS = ROOT / "runs"
sys.path.insert(0, str(ROOT))

from personatest.__main__ import DEMO_SCENARIOS  # noqa: E402
from personatest.llm import DEFAULT_MODELS  # noqa: E402
from personatest.personas import PERSONAS  # noqa: E402

st.set_page_config(page_title="PersonaTest", layout="wide")

OUTCOME_LABEL = {"completed": "Completed", "gave_up": "Gave up", "blocked": "Blocked",
                 "ran_out_of_patience": "Ran out of patience", "error": "Error"}
SCENARIO_LABEL = {"shop": "Shop: buy a t-shirt from the home page",
                  "bag": "Bag: open the bag and go to checkout",
                  "checkout": "Checkout: fill in details and place the order",
                  "all": "All three tasks, one after another"}


# ---------------------------------------------------------------- run folders

def task_dirs(run: Path) -> list[Path]:
    """A run folder holds run.json itself, or one sub-folder per task (--scenario all)."""
    if (run / "run.json").exists():
        return [run]
    return [d for d in sorted(run.iterdir()) if d.is_dir() and (d / "run.json").exists()]


def list_runs() -> list[Path]:
    if not RUNS.exists():
        return []
    runs = [d for d in RUNS.iterdir() if d.is_dir() and (task_dirs(d) or any(d.glob("*_perceives.txt")))]
    return sorted(runs, key=lambda d: d.stat().st_mtime, reverse=True)


def run_label(run: Path) -> str:
    try:
        when = datetime.strptime(run.name, "%Y%m%d-%H%M%S").strftime("%d %b %Y, %H:%M")
    except ValueError:
        when = run.name
    dirs = task_dirs(run)
    if not dirs:
        return f"{when}  ·  preview"
    data = json.loads((dirs[0] / "run.json").read_text(encoding="utf-8"))
    tasks = f"{len(dirs)} tasks" if len(dirs) > 1 else (data.get("scenario") or "1 task")
    return f"{when}  ·  {data.get('model', '?')}  ·  {tasks}  ·  {len(data['runs'])} personas"


def screenshot_path(task_dir: Path, persona: str, stored: str | None) -> Path | None:
    """Runs made on Kaggle store paths from that machine, so look the file up by name."""
    if not stored:
        return None
    p = task_dir / persona / Path(stored).name
    return p if p.exists() else None


def inline_report(task_dir: Path) -> str:
    """The HTML report with its screenshots embedded, so it can be shown inside the app."""
    html = (task_dir / "report.html").read_text(encoding="utf-8")

    def embed(m: re.Match) -> str:
        f = task_dir / m.group(1)
        if f.exists():
            return f"src='data:image/jpeg;base64,{base64.b64encode(f.read_bytes()).decode()}'"
        return m.group(0)

    html = re.sub(r"src='([^':]+?\.(?:jpg|png))'", embed, html)
    return re.sub(r"<a href='[^']+?\.(?:jpg|png)' target='_blank'>(.*?)</a>", r"\1", html, flags=re.S)


# ---------------------------------------------------------------- pages

def page_new_test() -> None:
    st.header("Start a test")
    st.caption("Five AI personas use a website in a real browser and report where they get stuck.")

    source = st.radio("What to test", ["Demo shop (10 planted bugs)", "My own website"], horizontal=True)
    if source.startswith("Demo"):
        scenario = st.selectbox("Task", list(SCENARIO_LABEL), format_func=SCENARIO_LABEL.get, index=3)
        task = "" if scenario == "all" else st.text_area("What the personas should do", DEMO_SCENARIOS[scenario]["task"])
        url, allowed = None, True
    else:
        scenario = None
        url = st.text_input("Website address", placeholder="https://your-site.example")
        task = st.text_area("What the personas should do", placeholder="Find the admission fees for B.Tech")
        allowed = st.checkbox("I own this website or have permission to test it. The task does not submit real forms or orders.")

    names = {k: f"{p.name}: {p.tagline}" for k, p in PERSONAS.items()}
    personas = st.multiselect("Personas", list(PERSONAS), default=list(PERSONAS), format_func=names.get)

    c1, c2 = st.columns(2)
    provider = c1.radio("AI model", ["ollama", "claude"], horizontal=True,
                        format_func={"ollama": "Local model (Ollama, free)", "claude": "Claude API (paid)"}.get)
    model = c2.text_input("Model name", DEFAULT_MODELS[provider])
    with st.expander("More options"):
        effort = st.selectbox("Claude effort", ["low", "medium", "high"], index=1)
        preview = st.checkbox("Preview only: save what each persona sees on the first screen, without calling the AI")
        headed = st.checkbox("Show the browser windows while they work")
    if provider == "ollama" and not preview:
        st.info("On a laptop without a GPU, each step takes about a minute; a full run can take over an hour. "
                "Start with one or two personas.")

    ready = personas and allowed and (url or source.startswith("Demo")) and (task or scenario == "all" or preview)
    if not st.button("Run test", type="primary", disabled=not ready):
        return

    cmd = [sys.executable, "-u", "-m", "personatest", "--no-open", "--out", str(RUNS),
           "--provider", provider, "--model", model, "--personas", ",".join(personas)]
    cmd += ["--demo", "--scenario", scenario] if scenario else ["--url", url]
    if task and not (scenario and task == DEMO_SCENARIOS.get(scenario, {}).get("task")):
        cmd += ["--task", task]
    if provider == "claude":
        cmd += ["--effort", effort]
    if preview:
        cmd.append("--preview")
    if headed:
        cmd.append("--headed")
    run_command(cmd)


def run_command(cmd: list[str]) -> None:
    before = {d.name for d in list_runs()}
    status = st.status("Starting...", expanded=True)
    issues_box = status.empty()
    log_box = status.empty()
    lines: list[str] = []
    issues: list[str] = []
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", env=env)
    for line in proc.stdout:
        line = line.rstrip()
        lines.append(line)
        m = re.match(r"\s*\[(\w+)\] (\d+) ", line)
        if m:
            p = PERSONAS.get(m.group(1))
            status.update(label=f"{p.name if p else m.group(1)}: step {int(m.group(2))}")
        elif line.startswith("=== Task:"):
            status.update(label=line.strip("= "))
        elif "Merging findings" in line:
            status.update(label="Merging everyone's findings...")
        if "ISSUE" in line:
            issues.append(line.strip())
            issues_box.markdown("**Problems reported so far**\n\n" + "\n".join(f"- {i}" for i in issues[-15:]))
        log_box.code("\n".join(lines[-25:]), language=None)
    code = proc.wait()
    new = [d for d in list_runs() if d.name not in before]
    if code != 0:
        status.update(label="The test stopped with an error", state="error")
        return
    status.update(label="Done", state="complete", expanded=False)
    if new:
        st.session_state["run"] = new[0].name
        st.success("Finished. Open **Results** in the sidebar to see the report.")


def page_results() -> None:
    st.header("Results")
    runs = list_runs()
    if not runs:
        st.info("No runs yet. Start a test, or import results from Kaggle.")
        return
    names = [r.name for r in runs]
    default = names.index(st.session_state["run"]) if st.session_state.get("run") in names else 0
    run = runs[st.selectbox("Run", range(len(runs)), index=default, format_func=lambda i: run_label(runs[i]))]
    st.session_state["run"] = run.name

    dirs = task_dirs(run)
    if not dirs:
        show_preview(run)
        return
    tabs = st.tabs([d.name if d != run else "Result" for d in dirs] + ["Score"])
    for tab, d in zip(tabs, dirs):
        with tab:
            show_task(d)
    with tabs[-1]:
        show_score(run)


def show_preview(run: Path) -> None:
    st.caption("Preview run: what each persona perceives on the first screen. No AI was called.")
    for txt in sorted(run.glob("*_perceives.txt")):
        key = txt.name.replace("_perceives.txt", "")
        st.subheader(PERSONAS[key].name if key in PERSONAS else key)
        img = run / f"{key}_perceives.jpg"
        c1, c2 = st.columns(2)
        if img.exists():
            c1.image(str(img))
        else:
            c1.info("No screenshot: this persona uses a screen reader.")
        c2.code(txt.read_text(encoding="utf-8"), language=None, wrap_lines=True)


def show_task(d: Path) -> None:
    data = json.loads((d / "run.json").read_text(encoding="utf-8"))
    runs = data["runs"]
    st.markdown(f"**Task:** {data['task']}  \n**Model:** `{data.get('provider', '')}:{data.get('model', '')}`")

    findings = (data.get("findings") or {}).get("findings", [])
    c = st.columns(4)
    c[0].metric("Personas", len(runs))
    c[1].metric("Completed the task", sum(r["outcome"] == "completed" for r in runs))
    c[2].metric("Problems reported", sum(len(r["issues"]) for r in runs))
    c[3].metric("Merged findings", len(findings))

    st.dataframe(pd.DataFrame([{
        "Persona": r["persona_name"], "Who": r["tagline"], "Outcome": OUTCOME_LABEL.get(r["outcome"], r["outcome"]),
        "Actions": len(r["steps"]), "Problems": len(r["issues"]), "Minutes": round(r["seconds"] / 60, 1),
    } for r in runs]), hide_index=True, use_container_width=True)

    curves = {r["persona_name"]: pd.Series([s["frustration"] for s in r["steps"]], index=[s["n"] for s in r["steps"]])
              for r in runs if r["steps"]}
    if curves:
        st.markdown("**Frustration at each step** (0 calm, 10 about to give up)")
        st.line_chart(pd.DataFrame(curves), x_label="Step", y_label="Frustration")

    if findings:
        st.subheader("Findings")
        if data["findings"].get("overall_summary"):
            st.write(data["findings"]["overall_summary"])
        for f in findings:
            st.markdown(f"**{f['severity'].upper()}: {f['title']}**  \n{f['what_happens']}  \n"
                        f"*Fix:* {f['recommendation']}")

    st.subheader("Problems each persona reported")
    asked = {"stuck": " · reported when asked (stuck)", "exit": " · reported when asked (leaving)"}
    for r in runs:
        with st.expander(f"{r['persona_name']}: {len(r['issues'])} problems · {OUTCOME_LABEL.get(r['outcome'], r['outcome'])}"):
            if r.get("summary"):
                st.markdown(f"*\"{r['summary']}\"*")
            if r.get("error"):
                st.error(r["error"])
            for i in r["issues"]:
                st.markdown(f"**{i['severity']}: {i['title']}** (step {i['step']}{asked.get(i.get('source'), '')})  \n"
                            f"{i['what_happened']}")
                shot = screenshot_path(d, r["persona_key"], i.get("screenshot"))
                if shot:
                    st.image(str(shot), width=360)

    if (d / "report.html").exists():
        with st.expander("Full report with every step"):
            components.html(inline_report(d), height=900, scrolling=True)


def show_score(run: Path) -> None:
    if not (ROOT / "demo_site" / "planted_bugs.json").exists():
        return
    data = json.loads((task_dirs(run)[0] / "run.json").read_text(encoding="utf-8"))
    if "127.0.0.1" not in data.get("url", ""):
        st.info("Scoring compares results with the demo shop's planted bugs, so it only applies to demo runs.")
        return
    ev = run / "eval.json"
    if ev.exists():
        e = json.loads(ev.read_text(encoding="utf-8"))
        st.caption(f"Judge: {e['judge_model']}")
        if e.get("judge_overmatched"):
            st.warning(f"The judge matched {', '.join(e['judge_overmatched'])} to half or more of all items. "
                       "Do not trust these numbers without a hand check.")
        c = st.columns(3)
        c[0].metric("Planted bugs reported by personas", f"{len(e['reported'])}/10")
        c[1].metric("Found after review", f"{len(e['after_review'])}/10")
        if "hand_checked" in e:
            c[2].metric("Hand-checked", f"{len(e['hand_checked']['found'])}/10",
                        help=f"Judge agreed with the hand check on {e['hand_checked']['judge_agreement']:.0%} of bugs")
        st.dataframe(pd.DataFrame(e["matrix"]).T, use_container_width=True)
    else:
        st.info("This run has not been scored yet.")
    provider = st.radio("Judge", ["ollama", "claude"], horizontal=True,
                        format_func={"ollama": "Local model (free)", "claude": "Claude API (paid)"}.get)
    model = st.text_input("Judge model", DEFAULT_MODELS[provider] if provider == "claude" else data["model"] if data.get("provider") == "ollama" else DEFAULT_MODELS["ollama"])
    if st.button("Score this run against the planted bugs"):
        with st.spinner("The judge is reading every reported problem..."):
            out = subprocess.run([sys.executable, "evals/score_run.py", str(run), "--provider", provider, "--model", model],
                                 cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                 env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        st.code((out.stdout + out.stderr)[-4000:], language=None)
        if out.returncode == 0:
            st.rerun()


def page_import() -> None:
    st.header("Import results from Kaggle")
    st.caption("Upload the personatest_runs.zip you downloaded from the Kaggle notebook's Output panel.")
    up = st.file_uploader("Results zip", type="zip")
    if not up:
        return
    RUNS.mkdir(exist_ok=True)
    with zipfile.ZipFile(up) as z:
        bad = [n for n in z.namelist() if n.startswith(("/", "\\")) or ".." in Path(n).parts]
        if bad:
            st.error("This zip contains unsafe paths, so it was not imported.")
            return
        tops = sorted({Path(n).parts[0] for n in z.namelist() if Path(n).parts})
        z.extractall(RUNS)
    st.success(f"Imported {len(tops)} run folder(s): {', '.join(tops)}. Open **Results** to see them.")
    if tops:
        st.session_state["run"] = tops[-1]


# ---------------------------------------------------------------- layout

st.sidebar.title("PersonaTest")
st.sidebar.caption("AI personas that usability-test websites in a real browser.")
page = st.sidebar.radio("Go to", ["New test", "Results", "Import from Kaggle"], label_visibility="collapsed")
st.sidebar.divider()
st.sidebar.caption("Only test websites you own or have permission to test.")

{"New test": page_new_test, "Results": page_results, "Import from Kaggle": page_import}[page]()
