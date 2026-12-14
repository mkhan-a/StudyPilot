"""Free-text progress updates -> structured changes (AI) -> applied by plain code."""
import difflib
from datetime import date, datetime

from dateutil import parser as dateparser

from core.llm import ask_json
from core.models import ChangeList, Session, Task, WEEKDAYS

SYSTEM = """A student describes changes to their study plan in their own words.
Turn the message into a list of changes. Kinds:
- session_done: they finished some work (hours = hours done, if stated)
- session_missed: they skipped planned work
- deadline_moved: a due date changed (date_text = the new date in their words)
- new_task: a new assignment or exam (hours = estimated hours if stated)
- availability_changed: their free time changed (day = Mon..Sun, hours = new free hours,
  date_text = the specific date if they gave one; busy or can't study = hours 0)
- unclear: anything you cannot map to the kinds above (put their words in note)
For task_title, use the closest title from the task list given. Copy dates as words;
do not calculate dates."""


def to_date(words: str | None, today: date) -> date | None:
    """'Friday' -> the next Friday from today; 'Dec 3' -> Dec 3."""
    if not words:
        return None
    try:
        return dateparser.parse(words, fuzzy=True,
                                default=datetime(today.year, today.month, today.day)).date()
    except (ValueError, OverflowError):
        return None


def match_task(title: str | None, tasks: list[Task]) -> Task | None:
    """Find the task the student meant, even if they shortened or misspelled it."""
    if not title:
        return None
    wanted = title.lower().strip()
    # 1. Short names: "bio" is inside "BIO Biology Midterm" (course + title).
    inside = [t for t in tasks if wanted in f"{t.course} {t.title}".lower()]
    if len(inside) == 1:
        return inside[0]
    # 2. Otherwise the closest spelling: "lab 3" -> "lab report 3".
    names = {t.title.lower(): t for t in tasks}
    best = difflib.get_close_matches(wanted, list(names), n=1, cutoff=0.5)
    return names[best[0]] if best else None


def parse_update(message: str, tasks: list[Task], today: date) -> ChangeList:
    titles = ", ".join(t.title for t in tasks if not t.done)
    return ask_json(SYSTEM, f"Today is {today:%A, %B %d, %Y}.\nTasks: {titles}\n"
                            f"Student's message: {message}", ChangeList)


def apply_changes(changes: ChangeList, tasks, sessions, avail, today: date) -> list[str]:
    """Changes the data in place. Returns plain-language notes for the student."""
    notes = []
    for c in changes.changes:
        task = match_task(c.task_title, tasks)
        if c.kind in ("session_done", "session_missed", "deadline_moved") and not task:
            notes.append(f"Couldn't tell which task you meant by '{c.task_title}'.")
            continue
        if c.kind == "session_done":
            todo = [s for s in sessions if s.task_id == task.id
                    and s.status in ("planned", "in_progress")]
            hours = c.hours or (todo[0].hours if todo else 0)
            task.hours_done += hours
            for s in todo:                      # tick off sessions covered by those hours
                if hours >= s.hours - 1e-9:
                    s.status, hours = "done", hours - s.hours
            task.done = task.hours_left == 0
            notes.append(f"Logged progress on {task.title}.")
        elif c.kind == "session_missed":
            notes.append(f"Missed work on {task.title} will be moved to a later day.")
        elif c.kind == "deadline_moved":
            new = to_date(c.date_text, today)
            if new:
                task.due_date = new
                notes.append(f"{task.title} is now due {new:%a %b %d}.")
            else:
                notes.append(f"Couldn't read the new date for {task.title}; please enter it.")
        elif c.kind == "new_task":
            new = Task(id=f"new-{len(tasks) + 1}", course="(added)",
                       title=c.task_title or "New task", due_date=to_date(c.date_text, today),
                       est_hours=c.hours or 2.0, flags=["Added from your message; please check"])
            tasks.append(new)
            notes.append(f"Added {new.title}. Please check its date and hours.")
        elif c.kind == "availability_changed":
            day = to_date(c.date_text or c.day, today)   # "Sat" -> the coming Saturday
            if day and not c.hours:                       # busy that day: no hours, or 0
                avail.blackout.append(day)
                notes.append(f"No studying planned on {day:%a %b %d}.")
            elif c.day in WEEKDAYS and c.hours is not None:
                avail.weekly_hours[c.day] = c.hours
                notes.append(f"You now have {c.hours:g} h free on {c.day}s.")
            else:
                notes.append("Couldn't tell how your free time changed; please edit it.")
        else:
            notes.append(f"I didn't understand: '{c.note}'. Please update it by hand.")
    return notes


def what_changed(old: list[Session], new: list[Session]) -> dict:
    """Compare two plans day by day: which tasks' days changed, and how much stayed put."""
    def hours_by_task(plan):
        out = {}
        for s in plan:
            days = out.setdefault(s.task_id, {})
            days[s.day] = days.get(s.day, 0) + s.hours
        return out

    before, after = hours_by_task(old), hours_by_task(new)
    changed = [tid for tid in before.keys() | after.keys() if before.get(tid) != after.get(tid)]
    old_slots = {(s.task_id, s.day, s.hours) for s in old}
    new_slots = {(s.task_id, s.day, s.hours) for s in new}
    kept = len(old_slots & new_slots) / len(old_slots) if old_slots else 1.0
    return {"tasks_changed": changed, "before": before, "after": after,
            "unchanged_share": round(kept, 2)}


def update_progress(tasks: list[Task], sessions: list[Session]) -> list[str]:
    """After the student ticks off sessions: a task is complete only when ALL of its
    sessions are done. Otherwise only the ticked sessions count. Returns notes."""
    notes = []
    for task in tasks:
        mine = [s for s in sessions if s.task_id == task.id]
        if not mine:
            continue
        done = [s for s in mine if s.status == "done"]
        was_done = task.done
        task.done = len(done) == len(mine)
        task.hours_done = task.est_hours if task.done else sum(s.hours for s in done)
        name = f"{task.course}: {task.title}"
        if task.done and not was_done:
            notes.append(f"✓ {name} is complete and taken off your plan.")
        elif not task.done:
            if was_done:
                notes.append(f"{name} is open again.")
            if done or any(s.status == "in_progress" for s in mine):
                left = sum(s.hours for s in mine if s.status != "done")
                notes.append(f"{name}: {len(done)} of {len(mine)} sessions done, "
                             f"{left:g} h of sessions still planned.")
    return notes