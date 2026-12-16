"""Evaluation 5: task kinds and hour caps (plain code, no AI calls, so it's free and repeatable).

For every hand-labeled item in eval/kind_labels.csv it checks two decisions StudyPilot makes:
  1. Task kind: how the task is completed (written, coding, art, presentation, or none),
     which decides what kind of study sessions the AI is asked to plan.
  2. Hour cap: whether the AI's hour estimate for a small task is lowered, and to what.

Each decision is scored for the new rules (core/sessions.py task_kind, core/verify.py
cap_estimate) and for the old rules from the Dec 7 demo version, written out below, as
the baseline.

Run from the project folder:   python -m eval.eval_kinds
"""
import csv
from collections import Counter
from pathlib import Path

import pandas as pd

from core.models import Task
from core.sessions import task_kind
from core.verify import cap_estimate

HERE = Path(__file__).parent
RESULTS = HERE / "results"
KINDS = ["written", "coding", "art", "presentation", "none"]
HIGH_ESTIMATE = 20   # an AI estimate high enough that any matching cap is applied

# ---- Baseline: the rules in the Dec 7 demo version (letters anywhere in the title) ----
OLD_WRITTEN_WORDS = ["essay", "paper", "reflection", "take-home", "take home", "report"]
OLD_MAX_HOURS = [("in-class", 1), ("in class", 1), ("participation", 1), ("attendance", 1),
                 ("reflection", 2)]


def old_kind(title: str) -> str:
    """The old version only knew written work; everything else was left to the AI."""
    return "written" if any(w in title.lower() for w in OLD_WRITTEN_WORDS) else "none"


def old_cap(title: str):
    for words, limit in OLD_MAX_HOURS:
        if words in title.lower():
            return limit
    return None


def new_kind(course: str, title: str) -> str:
    task = Task(id="x", course=course, title=title, type="other", est_hours=HIGH_ESTIMATE)
    return task_kind(task) or "none"


def new_cap(title: str):
    hours, _ = cap_estimate(title, HIGH_ESTIMATE)
    return hours if hours < HIGH_ESTIMATE else None


def cap_outcome(expected, got) -> str:
    """How one cap decision went."""
    if expected is None and got is None:
        return "correctly not capped"
    if expected is not None and got == expected:
        return "correctly capped"
    if expected is None:
        return "wrongly capped"          # the harmful case: real work loses study time
    if got is None:
        return "missed cap"              # safe: the student can lower the hours themselves
    return "wrong limit"


def main() -> None:
    with open(HERE / "kind_labels.csv", newline="", encoding="utf-8") as f:
        labels = list(csv.DictReader(f))

    rows = []
    for item in labels:
        expected_cap = float(item["expected_cap"]) if item["expected_cap"] else None
        for version, kind, cap in [
                ("old (Dec 7)", old_kind(item["title"]), old_cap(item["title"])),
                ("new", new_kind(item["course"], item["title"]), new_cap(item["title"]))]:
            rows.append({"version": version, "syllabus": item["syllabus"], "title": item["title"],
                         "expected_kind": item["expected_kind"], "kind": kind,
                         "kind_correct": kind == item["expected_kind"],
                         "expected_cap": expected_cap, "cap": cap,
                         "cap_outcome": cap_outcome(expected_cap, cap)})
    items = pd.DataFrame(rows)
    RESULTS.mkdir(exist_ok=True)
    items.to_csv(RESULTS / "kinds_items.csv", index=False)

    # Summary: kind accuracy overall and per kind, and cap outcomes, for each version.
    summary = []
    for version, group in items.groupby("version", sort=False):
        row = {"version": version, "items": len(group),
               "kind accuracy": round(group["kind_correct"].mean(), 3)}
        for k in KINDS:
            of_kind = group[group["expected_kind"] == k]
            row[f"{k} correct"] = f"{of_kind['kind_correct'].sum()}/{len(of_kind)}"
        outcomes = Counter(group["cap_outcome"])
        for o in ["correctly capped", "correctly not capped", "wrongly capped",
                  "missed cap", "wrong limit"]:
            row[o] = outcomes.get(o, 0)
        row["cap accuracy"] = round((outcomes["correctly capped"]
                                     + outcomes["correctly not capped"]) / len(group), 3)
        summary.append(row)
    summary = pd.DataFrame(summary)
    summary.to_csv(RESULTS / "kinds_summary.csv", index=False)

    # Confusion table for the new rules: expected kind (rows) vs. the kind given (columns).
    new = items[items["version"] == "new"]
    confusion = pd.crosstab(new["expected_kind"], new["kind"]).reindex(
        index=KINDS, columns=KINDS, fill_value=0)
    confusion.to_csv(RESULTS / "kinds_confusion.csv")

    pd.set_option("display.width", 200)
    print(summary.T.to_string(header=False))
    print("\nNew rules, expected kind (rows) vs. given kind (columns):")
    print(confusion.to_string())
    print("\nEvery item the new rules got wrong:")
    wrong = new[~new["kind_correct"] | ~new["cap_outcome"].str.startswith("correctly")]
    print(wrong[["syllabus", "title", "expected_kind", "kind", "expected_cap", "cap",
                 "cap_outcome"]].to_string(index=False))


if __name__ == "__main__":
    main()
