"""Places study sessions on days. Plain code: no AI in this file."""
import math
from collections import defaultdict
from datetime import date, timedelta

from core.models import Availability, Session, Task
from core.priority import WEIGHTS, priority, rank

LEAD_DAYS = 14      # start each task at most this many days before it's due, if it fits


def last_study_day(task: Task) -> date:
    """Work must be finished the day before the due date."""
    return task.due_date - timedelta(days=1)


def days_to_try(task: Task, today: date) -> list[date]:
    """The days a task's sessions may use, best first: the last LEAD_DAYS days before
    it's due (earliest first), then, only if needed, earlier days (closest first)."""
    start = max(today, task.due_date - timedelta(days=LEAD_DAYS))
    window, before, day = [], [], start
    while day <= last_study_day(task):
        window.append(day)
        day += timedelta(days=1)
    day = start - timedelta(days=1)
    while day >= today:
        before.append(day)
        day -= timedelta(days=1)
    return window + before


def find_conflicts(tasks, avail: Availability, today: date) -> list[dict]:
    """Before scheduling: does the work due by each deadline fit in the time before it?"""
    open_tasks = sorted([t for t in tasks if not t.done and t.due_date],
                        key=lambda t: t.due_date)
    conflicts, needed = [], 0.0
    for i, task in enumerate(open_tasks):
        needed += task.hours_left
        is_last_with_this_date = (i == len(open_tasks) - 1
                                  or open_tasks[i + 1].due_date != task.due_date)
        if not is_last_with_this_date:
            continue
        free = avail.hours_between(today, last_study_day(task))
        if needed > free:
            conflicts.append({"by": task.due_date, "needed": needed,
                              "free": free, "short": round(needed - free, 1)})
    return conflicts


def fit_by_priority(tasks, avail: Availability, today: date, weights=WEIGHTS) -> dict:
    """Decide how many hours each task can get, most important task first.

    If everything fits, every task gets all its hours. If not, the least important
    work is cut first. Returns {task_id: hours to schedule}.
    """
    open_tasks = [t for t in tasks if not t.done and t.due_date]
    deadlines = sorted({t.due_date for t in open_tasks})
    free = {d: avail.hours_between(today, d - timedelta(days=1)) for d in deadlines}
    given = {d: 0.0 for d in deadlines}       # hours already handed out, by each deadline
    allowed = {}
    for task in rank(open_tasks, avail, today, weights):
        # A task's hours use up time before its own deadline and every later one.
        later = [d for d in deadlines if d >= task.due_date]
        room = min(free[d] - given[d] for d in later)
        hours = math.floor(max(0.0, min(task.hours_left, room)) * 100) / 100
        allowed[task.id] = hours
        for d in later:
            given[d] += hours
    return allowed


def schedule(tasks, sessions, avail: Availability, today: date, weights=WEIGHTS):
    """Place sessions on days. Returns (placed_sessions, unscheduled_sessions).

    Step 1: decide what fits, cutting the lowest-priority work first if needed.
    Step 2: earliest deadline first, place that work in the two weeks before each
            deadline, using earlier days only when those are full.
    """
    by_id = {t.id: t for t in tasks}
    allowed = fit_by_priority(tasks, avail, today, weights)
    todo, unscheduled = [], []
    for s in sessions:
        if s.status not in ("planned", "in_progress") or s.task_id not in by_id:
            continue
        take = min(s.hours, allowed.get(s.task_id, 0.0))
        allowed[s.task_id] = allowed.get(s.task_id, 0.0) - take
        if take > 0.01:
            todo.append(s.model_copy(update={"hours": round(take, 2)}))
        if s.hours - take > 0.01:              # this part was cut to make the rest fit
            unscheduled.append(Session(task_id=s.task_id, activity=s.activity,
                                       hours=round(s.hours - take, 2)))

    # Most urgent deadline first; for equal deadlines, higher priority first.
    todo.sort(key=lambda s: (by_id[s.task_id].due_date,
                             -priority(by_id[s.task_id], avail, today, weights)))
    used = defaultdict(float)                  # hours already planned on each day
    placed = []
    for s in todo:
        task, left, part = by_id[s.task_id], s.hours, 1
        for day in days_to_try(task, today):
            if left <= 0.01:
                break
            room = avail.hours_on(day) - used[day]
            if room > 0.01:
                chunk = round(min(left, room), 2)
                name = s.activity if part == 1 and chunk == s.hours else f"{s.activity} (part {part})"
                placed.append(Session(task_id=s.task_id, activity=name, hours=chunk, day=day,
                                      status=s.status))
                used[day] += chunk
                left -= chunk
                part += 1
        if left > 0.01:                        # safety net: should not happen after step 1
            unscheduled.append(Session(task_id=s.task_id, activity=s.activity,
                                       hours=round(left, 2)))

    # Within each day, put the highest-priority task first (the best time slot).
    placed.sort(key=lambda s: (s.day, -priority(by_id[s.task_id], avail, today, weights)))
    return placed, unscheduled


def check_schedule(placed, tasks, avail: Availability) -> list[str]:
    """Lists every broken rule. An empty list means the schedule is valid."""
    by_id = {t.id: t for t in tasks}
    problems, per_day = [], defaultdict(float)
    for s in placed:
        per_day[s.day] += s.hours
        if s.day > last_study_day(by_id[s.task_id]):
            problems.append(f"{s.activity} on {s.day} is after its deadline")
    for day, hours in per_day.items():
        if hours > avail.hours_on(day) + 1e-9:
            problems.append(f"{day}: {hours} h planned, only {avail.hours_on(day)} h free")
    return problems

def without_classes(avail: Availability, class_hours: dict[str, float]) -> Availability:
    """The student's free hours with class time taken out of each weekday.
    E.g. 4 h free on Monday with a 1.25 h class leaves 2.75 h for studying."""
    hours = {d: max(0.0, h - class_hours.get(d, 0.0)) for d, h in avail.weekly_hours.items()}
    return avail.model_copy(update={"weekly_hours": hours})