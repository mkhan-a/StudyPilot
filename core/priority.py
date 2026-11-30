"""The priority score from the proposal: 0.40U + 0.25W + 0.20D + 0.15E."""
from datetime import date, timedelta

from core.models import Availability, Task

WEIGHTS = {"U": 0.40, "W": 0.25, "D": 0.20, "E": 0.15}  # change these to test
HORIZON_DAYS = 14
WEIGHT_CAP = 40.0


def clip(x: float) -> float:
    """Keep a number between 0 and 1."""
    return min(1.0, max(0.0, x))


def factors(task: Task, avail: Availability, today: date) -> dict:
    d = (task.due_date - today).days
    U = clip(1 - d / HORIZON_DAYS)
    W = clip((task.weight or 0) / WEIGHT_CAP)
    D = (task.difficulty - 1) / 4
    A = avail.hours_between(today, task.due_date - timedelta(days=1))
    h = task.hours_left
    E = 1.0 if A == 0 else clip(h / A)
    return {"U": U, "W": W, "D": D, "E": E, "at_risk": A == 0 or h > A}


def priority(task: Task, avail: Availability, today: date, weights=WEIGHTS) -> float:
    f = factors(task, avail, today)
    return sum(weights[k] * f[k] for k in "UWDE")


def rank(tasks, avail, today, weights=WEIGHTS):
    """Open tasks, highest priority first; ties go to the earlier due date."""
    open_tasks = [t for t in tasks if not t.done and t.due_date]
    return sorted(open_tasks,
                  key=lambda t: (-priority(t, avail, today, weights), t.due_date))
