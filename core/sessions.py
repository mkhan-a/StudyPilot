"""Task -> concrete study sessions (AI), plus short explanations of the ranking (AI)."""
from core.llm import ask, ask_json
from core.models import Session, SessionPlan, Task

SYSTEM = """You plan study sessions for ONE task a student must complete.
Rules:
- Each session is a specific, concrete activity: what to read, solve, write or
  review. Bad: "Study for midterm". Good: "Redo practice problems 1-10, Ch. 4".
- Each session lasts 0.5 to 3 hours.
- List sessions in the order the student should do them.
- The hours must add up to the total hours given. Do not change the total.
- Use only the details given. Do not name chapter topics or content that
  aren't in the details (say "chapters 1-2", not what they cover)."""


def fallback_sessions(task: Task, block: float = 1.5) -> list[Session]:
    """If the AI fails, split the work into plain 1.5-hour blocks."""
    sessions, left, n = [], task.hours_left, 1
    while left > 0:
        hours = min(block, left)
        sessions.append(Session(task_id=task.id, activity=f"{task.title}: work block {n}",
                                hours=round(hours, 2)))
        left, n = left - hours, n + 1
    return sessions


def plan_sessions(task: Task, context: str = "") -> list[Session]:
    message = (f"Course: {task.course}\nTask: {task.title} (type: {task.type})\n"
               f"Total hours: {task.hours_left:g}\nExtra details: {context or 'none'}")
    try:
        plan = ask_json(SYSTEM, message, SessionPlan)
        items = [p for p in plan.sessions if p.hours > 0]
    except ValueError:
        items = []
    if not items:
        return fallback_sessions(task)
    # The student's confirmed hours win: stretch or shrink the AI's sessions to match.
    scale = task.hours_left / sum(p.hours for p in items)
    return [Session(task_id=task.id, activity=p.activity, hours=round(p.hours * scale, 2))
            for p in items]


def explain_priority(task: Task, f: dict) -> str:
    """One friendly sentence explaining a task's rank, using ONLY the computed factors."""
    facts = (f"Task: {task.title} ({task.course}). Urgency {f['U']:.2f}, "
             f"grade weight {f['W']:.2f}, difficulty {f['D']:.2f}, "
             f"effort pressure {f['E']:.2f}. At risk: {f['at_risk']}. "
             f"Due {task.due_date}, worth {task.weight}% of the grade.")
    return ask("Explain in one short sentence to a student why this task has its priority. "
               "Use only the facts given. Mention the one or two biggest factors.", facts)