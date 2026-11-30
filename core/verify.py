"""Checks the AI's extracted tasks against the syllabus text. Plain code: no AI."""
import re
from datetime import date, datetime, timedelta

from dateutil import parser as dateparser

WEEKDAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
VAGUE = ["tba", "tbd", "to be announced", "end of term", "end of semester", "finals week"]


def normalize(text: str) -> str:
    """Lowercase and squeeze spaces, so small formatting differences don't matter."""
    return re.sub(r"\s+", " ", text).strip().lower()


def appears_in(snippet: str, source: str) -> bool:
    return bool(snippet) and normalize(snippet) in normalize(source)


def resolve_date(due_text: str, semester_start: date,
                 class_day: int = 0) -> tuple[date | None, list[str]]:
    """Turns the syllabus's words into a real date. Returns (date, flags).
    class_day: the weekday to use when only a week is given (0 = Monday ... 6 = Sunday)."""
    text = normalize(due_text)
    if not text or any(v in text for v in VAGUE):
        return None, ["No exact date given; please enter it"]

    # Relative dates such as "Week 9 Thursday" or "Thursday of week 9"
    week = re.search(r"week\s*(\d+)", text)
    if week:
        monday = semester_start - timedelta(days=semester_start.weekday())
        start_of_week = monday + timedelta(weeks=int(week.group(1)) - 1)
        for i, name in enumerate(WEEKDAY_NAMES):
            if name in text:
                return start_of_week + timedelta(days=i), []
        return (start_of_week + timedelta(days=class_day),
                [f"No weekday given; assumed {DAY_NAMES[class_day]} (your class day)"])

    # Numeric dates like 11/12 could be Nov 12 or Dec 11
    flags = []
    numeric = re.search(r"\b(\d{1,2})/(\d{1,2})\b", text)
    if numeric and int(numeric.group(1)) <= 12 and int(numeric.group(2)) <= 12 \
            and numeric.group(1) != numeric.group(2):
        flags.append("Ambiguous date (month/day or day/month?); please confirm")

    try:
        # The semester start supplies the year when the syllabus leaves it out
        parsed = dateparser.parse(due_text, fuzzy=True,
                                  default=datetime(semester_start.year, 1, 1)).date()
    except (ValueError, OverflowError):
        return None, ["Could not read this date; please enter it"]
    no_year_given = not re.search(r"\b20\d\d\b", text)
    if no_year_given and parsed < semester_start:   # e.g. "Jan 15" in a fall syllabus
        parsed = parsed.replace(year=parsed.year + 1)
    return parsed, flags


SKIP_WORDS = {"and", "the", "for", "with", "due"}


def week_row_found(due_text: str, title: str, source: str) -> bool:
    """For dates taken from a Week column ("Week 2" when the table just says 2):
    is there a line that starts with that number and also mentions the task?"""
    week = re.search(r"week\s*(\d+)", normalize(due_text))
    if not week:
        return False
    words = [w for w in re.findall(r"[a-z0-9]+", title.lower())
             if len(w) >= 3 and w not in SKIP_WORDS]
    for line in source.splitlines():
        line = normalize(line)
        if re.match(rf"(week\s*)?{week.group(1)}\b", line) and any(w in line for w in words):
            return True
    return False


def verify_task(task: dict, source: str, semester_start: date, class_day: int = 0) -> dict:
    """Adds a real date and a list of flags to one extracted task."""
    flags = []
    due_text = task.get("due_text", "")
    if not (appears_in(due_text, source)
            or week_row_found(due_text, task.get("title", ""), source)):
        flags.append("Due date words not found in the syllabus")
    weight = task.get("weight")
    if weight is not None and not re.search(rf"\b{weight:g}\s*%", source):
        flags.append("Grade weight not found in the syllabus")
    if weight is None:
        flags.append("No grade weight given")
    due, date_flags = resolve_date(due_text, semester_start, class_day)
    return {**task, "due_date": due, "flags": flags + date_flags}


# Typical total hours per task type. Outside this range = ask the student to check.
USUAL_HOURS = {"quiz": (1, 4), "assignment": (2, 15), "reading": (1, 6),
               "exam": (4, 25), "project": (8, 50), "other": (1, 30)}


def check_estimate(task_type: str, hours: float) -> list[str]:
    low, high = USUAL_HOURS.get(task_type, (1, 30))
    if hours < low or hours > high:
        return [f"Unusual time estimate ({hours:g} h for this {task_type}); please check"]
    return []


def check_weight_total(tasks) -> None:
    """If the weights add up to more than 100%, a group weight (such as
    "Homework 30%") was probably copied onto every item. Flag them all."""
    total = sum(t.weight or 0 for t in tasks)
    if total > 100.5:
        for t in tasks:
            if t.weight is not None:
                t.flags.append(f"Weights add up to {total:g}%, more than 100%; please check")