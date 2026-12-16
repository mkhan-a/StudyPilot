"""Evaluation 6: the AI's study-session plans, end to end (uses the real AI).

For a sample of labeled tasks, it asks the AI for a session plan twice:
  * "with kind": the app as it is. Plain code decides the task kind (written, coding, art,
    presentation) and tells the AI, and falls back to a fixed plan if needed.
  * "AI only":   the same prompt, but no kind is decided: the AI plans on its own
    (the baseline).
COSC 462 homework is also planned with a student note in Details ("Colab notebook on the
professor's GitHub; complete it and write a short report in it"), to test whether plans
follow notes the syllabus leaves out.

Each plan is checked automatically:
  practice_free    no practice questions / practice tests in work that isn't an exam
  no_made_up_format  coding plans without a note don't invent a README, repository or GitHub step
  note_followed    with a note: the plan mentions the notebook (or Colab) AND the report
  within_hours     the plan's hours don't go over the task's hours
  fixed_plan       plain code had to replace the AI's plan with the fixed one

Costs about 55 AI calls (a few cents). Results differ a little between runs.
Run from the project folder:   python -m eval.eval_plans
"""
import csv
import time
from pathlib import Path

import pandas as pd

import core.sessions as sessions
from core.llm import LOG
from core.models import Task

HERE = Path(__file__).parent
RESULTS = HERE / "results"
NOTE = "Colab notebook on the professor's GitHub; complete it and write a short report in it."
HOURS = {"coding": 6, "presentation": 5, "art": 6, "written": 6, "none": 4}
MADE_UP_FORMAT = ["readme", "repository", "repo ", "github", "git "]


def sample(labels: list[dict]) -> list[dict]:
    """Every coding, art and presentation item, 6 written items from different syllabi,
    and 3 exams, so each kind is represented."""
    picked, written_from = [], set()
    for item in labels:
        kind = item["expected_kind"]
        if kind in ("coding", "art", "presentation"):
            picked.append(item)
        elif kind == "written" and item["syllabus"] not in written_from and len(written_from) < 6:
            written_from.add(item["syllabus"])
            picked.append(item)
    exams = [i for i in labels if i["expected_kind"] == "none" and "exam" in i["title"].lower()]
    return picked + exams[:3]


def plan(item: dict, details: str, use_kind: bool):
    """Ask for one plan. Returns (activities, total hours, used the fixed plan, seconds)."""
    kind = item["expected_kind"]
    hours = 20 if item["title"].lower() == "final project" else HOURS[kind]
    task = Task(id="x", course=item["course"], title=item["title"], type="other",
                est_hours=hours, details=details)
    real_task_kind = sessions.task_kind
    if not use_kind:                              # baseline: no kind decided by code
        sessions.task_kind = lambda t: None
    start = time.time()
    try:
        result = sessions.plan_sessions(task)
    finally:
        sessions.task_kind = real_task_kind
    activities = [s.activity for s in result]
    k = sessions.task_kind(task)
    fixed = bool(k) and use_kind and activities and all(
        any(step in a for a in activities) for step, _ in sessions.PLANS[k][:2])
    return activities, sum(s.hours for s in result), hours, fixed, round(time.time() - start, 1)


def check(item, activities, total, hours, details) -> dict:
    text = " ".join(activities).lower() + " "
    kind = item["expected_kind"]
    row = {"practice_free": None, "no_made_up_format": None, "note_followed": None,
           "within_hours": total <= hours + 1e-9}
    if kind != "none":
        row["practice_free"] = not any(w in text for w in sessions.PRACTICE_WORDS)
    if kind == "coding" and not details:
        row["no_made_up_format"] = not any(w in text for w in MADE_UP_FORMAT)
    if details:
        row["note_followed"] = ("notebook" in text or "colab" in text) and "report" in text
    return row


def main() -> None:
    with open(HERE / "kind_labels.csv", newline="", encoding="utf-8") as f:
        labels = list(csv.DictReader(f))
    runs = [(item, "") for item in sample(labels)]
    runs += [(item, NOTE) for item in labels
             if item["course"] == "COSC 462" and item["title"].lower().startswith("hw")]

    RESULTS.mkdir(exist_ok=True)
    rows = []
    for n, (item, details) in enumerate(runs, 1):
        for mode, use_kind in [("with kind", True), ("AI only", False)]:
            print(f"{n}/{len(runs)} {mode}: {item['course']} {item['title'][:50]}"
                  f"{' (with note)' if details else ''}")
            try:
                activities, total, hours, fixed, seconds = plan(item, details, use_kind)
            except Exception as error:            # keep going if one call fails
                print("   failed:", error)
                continue
            rows.append({"mode": mode, "course": item["course"], "title": item["title"],
                         "expected_kind": item["expected_kind"], "with_note": bool(details),
                         "hours": hours, "planned_hours": total, "fixed_plan": fixed,
                         "seconds": seconds, **check(item, activities, total, hours, details),
                         "plan": " | ".join(activities)})
            pd.DataFrame(rows).to_csv(RESULTS / "plans_items.csv", index=False)  # save as we go

    items = pd.DataFrame(rows)
    summary = []
    for mode, g in items.groupby("mode", sort=False):
        def rate(col, of=g):
            vals = of[col].dropna()
            return f"{int(vals.sum())}/{len(vals)}" if len(vals) else "-"
        summary.append({"mode": mode, "plans": len(g),
                        "practice-free (non-exam work)": rate("practice_free"),
                        "no made-up README/repo (coding, no note)": rate("no_made_up_format"),
                        "note followed (with note)": rate("note_followed"),
                        "within the task's hours": rate("within_hours"),
                        "fixed plan used": int(g["fixed_plan"].sum()),
                        "avg seconds per plan": round(g["seconds"].mean(), 1)})
    summary = pd.DataFrame(summary)
    summary.to_csv(RESULTS / "plans_summary.csv", index=False)
    pd.DataFrame(LOG).to_csv(RESULTS / "plans_llm_calls.csv", index=False)

    print()
    print(summary.T.to_string(header=False))
    print(f"\nAI calls: {len(LOG)}, tokens in/out: "
          f"{sum(c['input_tokens'] for c in LOG)}/{sum(c['output_tokens'] for c in LOG)}")
    print("Plans saved in eval/results/plans_items.csv (read a few: the checks are word-based).")


if __name__ == "__main__":
    main()