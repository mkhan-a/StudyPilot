"""Checks the AI's extracted tasks against the syllabus text. Plain code: no AI."""
import re
from datetime import date, datetime, timedelta

from dateutil import parser as dateparser

WEEKDAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
VAGUE = ["tba", "tbd", "to be announced", "end of term", "end of semester", "finals week"]


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def appears_in(snippet: str, source: str, gap: int = 6) -> bool:
    words = re.findall(r"[a-z0-9]+", normalize(snippet))
    if not words:
        return False
    between = rf"(?:\W+\w+){{0,{gap}}}?\W+"
    pattern = r"\b" + between.join(re.escape(w) for w in words) + r"\b"
    return re.search(pattern, normalize(source)) is not None


def resolve_date(due_text: str, semester_start: date,
                 class_day: int = 0) -> tuple[date | None, list[str]]:
    text = normalize(due_text)
    if not text or any(v in text for v in VAGUE):
        return None, ["No date in the syllabus (e.g. a pop quiz). It won't be scheduled "
                      "until you add a date"]

    # Non specific dates like "Week 9 Thursday" or "Thursday of week 9"
    week = re.search(r"week\s*(\d+)", text)
    if week:
        monday = semester_start - timedelta(days=semester_start.weekday())
        start_of_week = monday + timedelta(weeks=int(week.group(1)) - 1)
        for i, name in enumerate(WEEKDAY_NAMES):
            if name in text:
                return start_of_week + timedelta(days=i), []
        return (start_of_week + timedelta(days=class_day),
                [f"No weekday given; assumed {DAY_NAMES[class_day]} (your first class day that week)"])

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
    if no_year_given and parsed < semester_start:
        parsed = parsed.replace(year=parsed.year + 1)

    # "Aug 29, 2026" in a Fall 2025 syllabus: probably a typo in the year
    if not semester_start - timedelta(days=30) <= parsed <= semester_start + timedelta(days=200):
        flags.append(f"{parsed:%b %d, %Y} is far outside this semester (typo?); please check")

    # "Friday, February 22" when Feb 22 is really a Saturday: the syllabus contradicts itself
    named = re.search(r"\b(mon|tue|wed|thu|fri|sat|sun)(day|sday|nesday|rsday|urday|s|r|rs)?\b", text)
    if named and WEEKDAY_NAMES.index(named.group(1)) != parsed.weekday():
        flags.append(f"Syllabus says {named.group(0).capitalize()}, but {parsed:%b %d, %Y} "
                     f"is a {DAY_NAMES[parsed.weekday()]}; please confirm")
    return parsed, flags


SKIP_WORDS = {"and", "the", "for", "with", "due"}


def week_row_found(due_text: str, title: str, source: str) -> bool:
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

#Adds real date and a list of flags to one extracted task
def verify_task(task: dict, source: str, semester_start: date, class_day: int = 0) -> dict:
    flags = []
    due_text = task.get("due_text", "")
    if due_text.strip() and not (appears_in(due_text, source)
            or week_row_found(due_text, task.get("title", ""), source)):
        flags.append("Due date words not found in the syllabus")
    weight = task.get("weight")
    if weight is not None and not re.search(rf"\b{weight:g}\s*%", source):
        flags.append("Grade weight not found in the syllabus")
    points = task.get("points")
    if points is not None and not re.search(rf"\b{points:g}\b", source):
        flags.append("Points not found in the syllabus")
    group = task.get("category_weight")
    if group is not None and not re.search(rf"\b{group:g}\s*%", source):
        flags.append("Category weight not found in the syllabus")
    if weight is None and points is None and group is None:
        flags.append("No grade weight given")
    due, date_flags = resolve_date(due_text, semester_start, class_day)
    return {**task, "due_date": due, "flags": flags + date_flags}


# Typical total hours per task type. Outside this range = ask the student to check.
USUAL_HOURS = {"quiz": (1, 4), "assignment": (0.5, 15), "reading": (1, 6),
               "exam": (4, 25), "project": (8, 50), "other": (1, 30)}


def check_estimate(task_type: str, hours: float) -> list[str]:
    low, high = USUAL_HOURS.get(task_type, (1, 30))
    if hours < low or hours > high:
        return [f"Unusual time estimate ({hours:g} h for this {task_type}); please check"]
    return []


# Upper limits (hours outside class) for small tasks, found by whole words in the title.
# Chosen from the assignment types in 10 real syllabi. The AI's guess is lowered to the
# limit if it goes over. First match wins.
MAX_HOURS = [("in class", 1), ("participation", 1), ("attendance", 1),
             ("feedback form", 1), ("peer review", 2),
             ("reflection", 2), ("lab assignment", 3), ("lab journal", 3)]
# Big graded work is never capped, even if a small-task word is in the title
# (e.g. "Lab Exam 1", "Historical Impact Reflection Paper", "Final Reflection").
BIG_WORDS = {"exam", "midterm", "final", "practical", "project", "paper", "thesis",
             "portfolio"}

# Lower an estimate that is too high for a small task. Returns (hours, flags).
def cap_estimate(title: str, hours: float) -> tuple[float, list[str]]:
    words = re.findall(r"[a-z0-9]+", title.lower())   # "In-class" -> ["in", "class"]
    name = " " + " ".join(words) + " "
    if BIG_WORDS & set(words):
        return hours, []
    for phrase, limit in MAX_HOURS:
        if f" {phrase} " in name and hours > limit:
            return limit, [f"AI estimated {hours:g} h; lowered to {limit:g} h, the most "
                           "this kind of task should take outside class. Please check"]
    return hours, []

#If the weights add up to more than 100%, a group weight (such as
#"Homework 30%") was probably copied onto every item. Flag them all.
def check_weight_total(tasks) -> None:
    total = sum(t.weight or 0 for t in tasks)
    if total > 100.5:
        for t in tasks:
            if t.weight is not None:
                t.flags.append(f"Weights add up to {total:g}%, more than 100%; please check")

def title_words(title: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{3,}", title.lower())) - SKIP_WORDS


def core_words(title: str) -> set[str]:
    main = re.split(r"\(|:| - | – | — ", title)[0]
    return title_words(main) or title_words(title)


def all_words(task) -> set[str]:
    return title_words(task.title + " " + (getattr(task, "details", "") or ""))

#Sees if one task is a subtask. Ex. Project Proposal is a subtask of Final Project
def same_item(a, b) -> bool:
    core_a, core_b = core_words(a.title), core_words(b.title)
    if not core_a or not core_b:
        return False
    return core_a <= all_words(b) or core_b <= all_words(a)

#If weights add > 100, look for a category weight the AI copied multi times. If there are subtasks
#, share the weight. Ex. task: 'Final Proj' 25% & subtask:'Project Proposal' 25%. Share the weight
# so the weight for each is 12.5% and flags it
def share_copied_weights(tasks) -> None:
    if sum(t.weight or 0 for t in tasks) <= 100.5:
        return
    done = set()
    for t in tasks:
        if t.weight is None or id(t) in done:
            continue
        group = [t] + [o for o in tasks if o is not t and o.weight == t.weight
                       and id(o) not in done and same_item(t, o)]
        if len(group) > 1:
            whole = t.weight
            share = round(whole / len(group), 2)
            for g in group:
                g.flags.append(f"Weight shared: {whole:g}% split between "
                               f"{len(group)} parts of the same graded item; please check")
                g.weight = share
                done.add(id(g))

#A task with no weight whose title or details contain a weighted task's main name is
#probably a step of that task: 'Presentation - select a paper' and 'Paper
#Presentation', or 'Project Proposal ... for final project' and 'Final Project'.
def flag_possible_parts(tasks) -> None:
    for t in tasks:
        if t.weight is not None:
            continue
        for other in tasks:
            if other is not t and other.weight is not None and core_words(other.title) \
                    and core_words(other.title) <= all_words(t):
                t.flags.append(f"No weight of its own; it may be part of '{other.title}'. "
                               "If it's the same task, delete this row; if it's a separate "
                               "piece, give it a share of that weight")
                break