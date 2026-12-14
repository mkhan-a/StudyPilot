"""Data shapes: what a Task, a Session and the student's availability look like."""
from datetime import date, timedelta
from typing import Literal, Optional

from pydantic import BaseModel, Field

TaskType = Literal["assignment", "exam", "quiz", "project", "reading", "other"]
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


class Task(BaseModel):
    id: str
    course: str
    title: str
    type: TaskType = "assignment"
    due_date: Optional[date] = None   # None until we know the real date
    due_text: str = ""                # the exact words the syllabus used
    details: str = ""                 # the syllabus's own description of the task
    weight: Optional[float] = None    # % of the course grade, e.g. 20
    est_hours: float = 2.0            # total hours the task needs
    hours_done: float = 0.0
    difficulty: int = Field(3, ge=1, le=5)
    flags: list[str] = []             # problems the student must look at
    confirmed: bool = False           # has the student checked this task?
    done: bool = False

    @property
    def hours_left(self) -> float:
        return max(0.0, self.est_hours - self.hours_done)


class Session(BaseModel):
    task_id: str
    activity: str                     # e.g. "Practice problems 1-10, Ch. 4"
    hours: float
    day: Optional[date] = None        # None = not placed on the calendar yet
    status: Literal["planned", "in_progress", "done", "missed"] = "planned"


class Availability(BaseModel):
    weekly_hours: dict[str, float]    # {"Mon": 3, "Tue": 1.5, ...}
    daily_cap: float = 4.0            # never plan more than this in one day
    blackout: list[date] = []         # days the student can't study at all

    def hours_on(self, day: date) -> float:
        if day in self.blackout:
            return 0.0
        free = self.weekly_hours.get(WEEKDAYS[day.weekday()], 0.0)
        return min(free, self.daily_cap)

    def hours_between(self, start: date, end: date) -> float:
        """Total study hours from start to end, both days included."""
        total, day = 0.0, start
        while day <= end:
            total += self.hours_on(day)
            day += timedelta(days=1)
        return total


# ---- Shapes the AI must return -------------------------------------------

class ExtractedTask(BaseModel):
    title: str
    type: TaskType
    due_text: str                     # copied word for word from the syllabus
    weight: Optional[float] = None    # % of grade, or None if not stated
    points: Optional[float] = None    # points instead of %, if that's what the syllabus uses
    category: Optional[str] = None    # the grading category it belongs to, e.g. "Homework"
    category_weight: Optional[float] = None   # that category's % of the grade, e.g. 30
    details: str = ""                 # the syllabus's description of the item, copied
    est_hours: float                  # the AI's guess; the student confirms it


class ExtractionResult(BaseModel):
    tasks: list[ExtractedTask]
    total_points: Optional[float] = None   # the course's total points, if stated


class PlannedSession(BaseModel):
    activity: str
    hours: float


class SessionPlan(BaseModel):
    sessions: list[PlannedSession]


class Change(BaseModel):
    kind: Literal["session_done", "session_missed", "deadline_moved",
                  "new_task", "availability_changed", "unclear"]
    task_title: Optional[str] = None  # which task the student means
    date_text: Optional[str] = None   # a date in the student's words, e.g. "Friday"
    hours: Optional[float] = None     # hours done, or hours for a new task
    day: Optional[str] = None         # e.g. "Sat" for an availability change
    note: str = ""                    # anything else, in plain words


class ChangeList(BaseModel):
    changes: list[Change]