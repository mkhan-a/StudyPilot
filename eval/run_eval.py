"""Runs the test sets and writes results to eval/results/. Run:  python -m eval.run_eval

The three tests your professor asked to prioritize come first: extraction,
scheduling feasibility (with both baselines) and adaptive replanning.
The weight-settings test runs last.
"""
import difflib
import json
import statistics
from datetime import date
from pathlib import Path

import pandas as pd
from pydantic import BaseModel
from scipy.stats import spearmanr

from core.extract import extract_tasks, read_pdf
from core.llm import LOG, ask_json
from core.models import Availability, ChangeList, Session, Task
from core.priority import WEIGHTS, rank
from core.scheduler import check_schedule, find_conflicts, last_study_day, schedule
from core.sessions import fallback_sessions
from core.updates import apply_changes, match_task, parse_update, to_date, what_changed

HERE = Path(__file__).parent
SEMESTER_START = date(2026, 8, 24)
CLASS_DAY = 0          # 0 = Monday: the day used when a syllabus gives only a week


# ---- 1. Extraction: the app's tasks vs. your hand labels -----------------------

def match(found: list[Task], labels: list[dict]) -> dict:
    """Pair each labeled item with the extracted task whose title is closest.
    Returns {position of the label in the list: matched task}."""
    pairs, unused = {}, list(found)
    for i, label in enumerate(labels):
        names = [t.title.lower() for t in unused]
        best = difflib.get_close_matches(label["title"].lower(), names, n=1, cutoff=0.6)
        if best:
            pairs[i] = unused.pop(names.index(best[0]))
    return pairs


def eval_extraction() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Returns (one row per syllabus, one row per kind of item: plain/table/relative/ambiguous)."""
    per_syllabus, items = [], []
    for label_file in sorted((HERE / "syllabi").glob("*.json")):
        labels = json.loads(label_file.read_text())
        start, class_day = SEMESTER_START, CLASS_DAY
        if isinstance(labels, dict):           # an answer key with its own settings
            start = date.fromisoformat(labels.get("semester_start", str(start)))
            class_day = labels.get("class_day", class_day)
            labels = labels["items"]
        pdf, txt = label_file.with_suffix(".pdf"), label_file.with_suffix(".txt")
        text = read_pdf(pdf) if pdf.exists() else txt.read_text()
        found = extract_tasks(label_file.stem, text, start, class_day=class_day)
        pairs = match(found, labels)
        for i, label in enumerate(labels):
            task = pairs.get(i)
            date_ok = task is not None and str(task.due_date) == str(label["due_date"])
            weight_ok = task is not None and task.weight == label["weight"]
            items.append({"syllabus": label_file.stem, "case": label.get("case", "plain"),
                          "found": task is not None, "date_correct": date_ok,
                          "weight_correct": weight_ok,
                          # a wrong item the verifier warned about (None = not wrong)
                          "error_flagged": (bool(task.flags) if task is not None
                                            and not (date_ok and weight_ok) else None)})
        p = len(pairs) / len(found) if found else 0
        r = len(pairs) / len(labels) if labels else 0
        per_syllabus.append({"syllabus": label_file.stem, "labeled": len(labels),
                             "extracted": len(found), "precision": p, "recall": r,
                             "f1": 2 * p * r / (p + r) if p + r else 0})
    items = pd.DataFrame(items)
    by_case = items.groupby("case").agg(
        items=("found", "size"), recall=("found", "mean"),
        date_correct=("date_correct", "mean"), weight_correct=("weight_correct", "mean"),
        errors_flagged=("error_flagged", lambda s: s.dropna().astype(float).mean()))
    syllabi = pd.DataFrame(per_syllabus).merge(
        items.groupby("syllabus")[["date_correct", "weight_correct"]].mean(), on="syllabus")
    return syllabi, by_case.reset_index()


# ---- 2. Scheduling: StudyPilot vs. two baselines on the test students ---------

def load_scenario(path: Path):
    s = json.loads(path.read_text())
    tasks = [Task(**t, confirmed=True) for t in s["tasks"]]
    return s, tasks, Availability(**s["availability"]), date.fromisoformat(s["today"])


def plan_metrics(placed, tasks, avail, conflict_reported: bool) -> dict:
    open_tasks = [t for t in tasks if not t.done and t.due_date]
    # only count work placed on or before the last allowed day
    planned = {t.id: sum(s.hours for s in placed
                         if s.task_id == t.id and s.day <= last_study_day(t)) for t in open_tasks}
    per_day = {}
    for s in placed:
        per_day[s.day] = per_day.get(s.day, 0) + s.hours
    by_id = {t.id: t for t in open_tasks}
    last_day = sum(s.hours for s in placed
                   if s.task_id in by_id and s.day == last_study_day(by_id[s.task_id]))
    total = sum(s.hours for s in placed) or 1
    return {"deadlines_met": (sum(planned[t.id] >= t.hours_left - 0.01 for t in open_tasks)
                              / len(open_tasks) if open_tasks else 1.0),
            "violations": len(check_schedule(placed, tasks, avail)),
            "conflict_reported": conflict_reported,
            "daily_hours_sd": statistics.pstdev(per_day.values()) if per_day else 0,
            "share_on_last_day": last_day / total}


def run_studypilot(tasks, avail, today, weights=WEIGHTS):
    sessions = [s for t in tasks for s in fallback_sessions(t)]   # no AI needed to test timing
    placed, _ = schedule(tasks, sessions, avail, today, weights)
    return placed, bool(find_conflicts(tasks, avail, today))


def run_rule_based(tasks, avail, today):
    """Baseline: no AI estimates, so every task gets the same number of hours."""
    avg = sum(t.est_hours for t in tasks) / len(tasks)
    equal = [t.model_copy(update={"est_hours": avg}) for t in tasks]
    placed, _ = schedule(equal, [s for t in equal for s in fallback_sessions(t)], avail, today)
    return placed, False


class LLMPlanItem(BaseModel):
    task_title: str
    day: date
    hours: float


class LLMPlan(BaseModel):
    sessions: list[LLMPlanItem]
    not_enough_time: bool


def run_llm_only(tasks, avail, today):
    """Baseline: one prompt, no scheduler, no checks."""
    facts = json.dumps({"today": str(today), "free_hours_per_weekday": avail.weekly_hours,
                        "max_hours_per_day": avail.daily_cap,
                        "tasks": [{"title": t.title, "due": str(t.due_date),
                                   "hours_needed": t.est_hours} for t in tasks]})
    plan = ask_json("Make a day-by-day study schedule. Finish each task before its due "
                    "date. Say if there is not enough time.", facts, LLMPlan)
    by_title = {t.title: t.id for t in tasks}
    placed = [Session(task_id=by_title[p.task_title], activity=p.task_title,
                      hours=p.hours, day=p.day) for p in plan.sessions if p.task_title in by_title]
    return placed, plan.not_enough_time


def eval_scheduling() -> pd.DataFrame:
    rows = []
    for path in sorted((HERE / "scenarios").glob("*.json")):
        s, tasks, avail, today = load_scenario(path)
        for name, planner in [("StudyPilot", run_studypilot), ("Rule-based", run_rule_based),
                              ("LLM-only", run_llm_only)]:
            try:
                placed, conflict = planner(tasks, avail, today)
            except ValueError:                 # the AI never gave valid JSON: count as no plan
                placed, conflict = [], False
            rows.append({"scenario": path.stem, "group": s["group"], "planner": name,
                         **plan_metrics(placed, tasks, avail, conflict)})
    return pd.DataFrame(rows)


# ---- 3. Replanning: free-text updates applied to a test student ----------------

def change_matches(expected: dict, change, tasks, today) -> bool:
    """Did the AI produce this expected change (right kind, task, date and hours)?"""
    if change.kind != expected["kind"]:
        return False
    if "task" in expected:
        task = match_task(change.task_title, tasks)
        if task is None or task.title != expected["task"]:
            return False
    if "date" in expected and str(to_date(change.date_text, today)) != expected["date"]:
        return False
    if "hours" in expected and change.hours != expected["hours"]:
        return False
    return True


def eval_replanning() -> pd.DataFrame:
    rows = []
    for path in sorted((HERE / "replanning").glob("*.json")):
        event = json.loads(path.read_text())
        scenario_file = HERE / "scenarios" / f"{event['scenario']}.json"
        if not scenario_file.exists():         # the event names a test student that isn't there
            print(f"Skipping {path.name}: no scenarios/{scenario_file.name}")
            continue
        s, tasks, avail, today = load_scenario(scenario_file)
        sessions = [x for t in tasks for x in fallback_sessions(t)]
        old, _ = schedule(tasks, sessions, avail, today)

        try:
            parsed = parse_update(event["message"], tasks, today).changes
        except ValueError:
            parsed = []
        hits = [any(change_matches(e, c, tasks, today) for c in parsed) for e in event["expected"]]

        apply_changes(ChangeList(changes=parsed), tasks, sessions, avail, today)
        open_tasks = [t for t in tasks if not t.done and t.due_date]
        for t in open_tasks:                   # e.g. a new task added from the message
            if not any(x.task_id == t.id and x.status == "planned" for x in sessions):
                sessions += fallback_sessions(t)
        new, _ = schedule(open_tasks, sessions, avail, today)

        rows.append({"event": path.stem, "scenario": event["scenario"],
                     "changes_expected": len(event["expected"]),
                     "changes_understood": sum(hits),
                     "all_understood": all(hits),
                     "extra_changes": max(0, len(parsed) - sum(hits)),
                     "valid_after": not check_schedule(new, open_tasks, avail),
                     "conflict_reported": bool(find_conflicts(open_tasks, avail, today)),
                     "plan_unchanged_share": what_changed(old, new)["unchanged_share"]})
    return pd.DataFrame(rows)


# ---- 4. Weight settings: do they change rankings AND schedules? -----------------

WEIGHT_SETTINGS = {"original": WEIGHTS,
                   "equal": {"U": .25, "W": .25, "D": .25, "E": .25},
                   "deadline-heavy": {"U": .60, "W": .20, "D": .10, "E": .10},
                   "grade-heavy": {"U": .25, "W": .45, "D": .15, "E": .15}}


def eval_weights() -> pd.DataFrame:
    rows = []
    for path in sorted((HERE / "scenarios").glob("*.json")):
        s, tasks, avail, today = load_scenario(path)
        expected = s["expected_rank"]
        baseline, _ = run_studypilot(tasks, avail, today, WEIGHTS)
        for name, weights in WEIGHT_SETTINGS.items():
            got = [t.title for t in rank(tasks, avail, today, weights)]
            rho = spearmanr([expected.index(x) for x in got], range(len(got))).statistic
            placed, _ = run_studypilot(tasks, avail, today, weights)
            planned = {t.id: sum(x.hours for x in placed if x.task_id == t.id) for t in tasks}
            cut = [f"{t.title} {t.hours_left - planned[t.id]:g} h"
                   for t in tasks if t.hours_left - planned[t.id] > 0.01]
            rows.append({"scenario": path.stem, "group": s["group"], "weights": name,
                         "spearman_vs_yours": rho,
                         "top3_agreement": (len(set(got[:3]) & set(expected[:3]))
                                            / min(3, len(got))),
                         "plan_same_as_original": what_changed(baseline, placed)["unchanged_share"],
                         "work_cut": "; ".join(cut) or "none",
                         "ranking": " > ".join(got)})
    return pd.DataFrame(rows)


def save(name: str, table: pd.DataFrame, out: Path) -> None:
    """Save one results table right away, so a later error can't lose it."""
    table.to_csv(out / f"{name}.csv", index=False)
    print(f"\n== {name} ==\n{table.to_string(index=False)}", flush=True)


if __name__ == "__main__":
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    print("1/4 Extraction (reads every syllabus with the AI; the slowest part)...", flush=True)
    syllabi, by_case = eval_extraction()
    save("extraction_by_syllabus", syllabi, out)
    save("extraction_by_case", by_case, out)
    print("\n2/4 Scheduling: StudyPilot vs. Rule-based vs. LLM-only...", flush=True)
    save("scheduling", eval_scheduling(), out)
    print("\n3/4 Replanning...", flush=True)
    save("replanning", eval_replanning(), out)
    print("\n4/4 Weight settings...", flush=True)
    save("weights", eval_weights(), out)
    pd.DataFrame(LOG).to_csv(out / "llm_calls.csv", index=False)
    print(f"\nAI calls: {len(LOG)}, tokens in/out: "
          f"{sum(r['input_tokens'] for r in LOG)}/{sum(r['output_tokens'] for r in LOG)}")