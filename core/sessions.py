"""Task -> concrete study sessions (AI), plus short explanations of the ranking (AI)."""
from core.llm import ask, ask_json
from core.models import PlannedSession, Session, SessionPlan, Task

SYSTEM = """You plan study sessions for ONE task a student must complete.
Rules:
- Each session is a specific, concrete activity: what to read, solve, write or
  review. Bad: "Study for midterm". Good: "Redo practice problems 1-10, Ch. 4".
- Each session lasts 0.5 to 3 hours.
- List sessions in the order the student should do them.
- The hours must add up to the total hours given. Do not change the total.
- Use only the details given. Do not name chapter topics or content that
  aren't in the details (say "chapters 1-2", not what they cover).
- Do not assume a format the details don't state: number of questions,
  timed or take-home, past exams, readings. If the instructions are posted
  elsewhere (e.g. Blackboard or Canvas), make the first session reading them.
- Do not mention specific times ("the morning before", "the night before"):
  the scheduler decides which day each session happens.
- Plan only work done outside class. Attending class is not a study session.
- Match the plan to how the task is completed:
  * Work the student writes and submits (essay, paper, reflection, take-home
    exam): review the material, then outline, draft and revise THE ACTUAL
    piece, then submit. No practice essays.
  * Exams taken in class or online under a time limit: review, then practice
    questions or a practice test.

Example (take-home essay, 8 hours total):
{"sessions": [
 {"activity": "Read the essay instructions and rubric on Blackboard", "hours": 0.5},
 {"activity": "Review your notes on the topics the essay covers", "hours": 2},
 {"activity": "Outline the essay: thesis and main points", "hours": 1},
 {"activity": "Write the full first draft", "hours": 3},
 {"activity": "Revise, proofread and submit", "hours": 1.5}]}"""


def fallback_sessions(task: Task, block: float = 1.5) -> list[Session]:
    """If the AI fails, split the work into plain 1.5-hour blocks."""
    sessions, left, n = [], task.hours_left, 1
    while left > 0:
        hours = min(block, left)
        sessions.append(Session(task_id=task.id, activity=f"{task.title}: work block {n}",
                                hours=round(hours, 2)))
        left, n = left - hours, n + 1
    return sessions


# Tasks the student writes and submits, found by words in the title.
WRITTEN_WORDS = ["essay", "paper", "reflection", "take-home", "take home", "report"]
PRACTICE_WORDS = ["practice", "timed", "mock", "sample question"]

# If the AI keeps planning practice work for a written task, plain code uses this plan.
WRITTEN_PLAN = [("Read the instructions and rubric on Blackboard", 0.1),
                ("Review your notes and readings on the topics it covers", 0.3),
                ("Outline it: main argument and points, in order", 0.15),
                ("Write the full first draft", 0.3),
                ("Revise, proofread and submit", 0.15)]


def is_written(task: Task) -> bool:
    return any(w in task.title.lower() for w in WRITTEN_WORDS)


def has_practice(items) -> bool:
    return any(w in p.activity.lower() for p in items for w in PRACTICE_WORDS)


def plan_sessions(task: Task, context: str = "") -> list[Session]:
    written = is_written(task)
    message = (f"Course: {task.course}\nTask: {task.title} (type: {task.type})\n"
               f"Due: {task.due_date}\nTotal hours: {task.hours_left:g}\n"
               f"What the syllabus says about it: {context or task.details or 'nothing more'}")
    if written:   # plain code decides how the task is completed, not the AI
        message += ("\nHow it is completed: the student writes and submits it. Plan review, "
                    "outline, draft and revise of the actual piece. NO practice essays, "
                    "practice questions or timed practice.")
    items = []
    for attempt in range(2):            # one retry if a written task gets practice work
        try:
            plan = ask_json(SYSTEM, message, SessionPlan)
            items = [p for p in plan.sessions if p.hours > 0]
        except ValueError:
            items = []
        if not (written and has_practice(items)):
            break
        message += "\nYour last plan included practice work. Remove it."
    if written and has_practice(items):  # still there: use the fixed plan instead
        items = [PlannedSession(activity=a, hours=share * task.hours_left)
                 for a, share in WRITTEN_PLAN]
    if not items:
        return fallback_sessions(task)
    return fit_to_hours(task, items)


def fit_to_hours(task: Task, items) -> list[Session]:
    """The student's hours are a limit, not a target: keep the AI's hours if they fit,
    shrink them only if they go over. Hours are counted in quarter hours (0.25)."""
    scale = min(1.0, task.hours_left / sum(p.hours for p in items))
    exact = [p.hours * scale * 4 for p in items]          # in quarter hours
    quarters = [int(e) for e in exact]                     # round each one down...
    budget = min(int(task.hours_left * 4), round(sum(exact)))
    by_leftover = sorted(range(len(items)), key=lambda i: exact[i] - quarters[i], reverse=True)
    for i in by_leftover[:budget - sum(quarters)]:         # ...then hand back the spare
        quarters[i] += 1                                   # quarters, biggest leftover first

    sessions, waiting = [], []        # waiting: steps too short to get a quarter hour
    for p, q in zip(items, quarters):
        if q == 0:
            waiting.append(p.activity)
            continue
        name = "; then ".join(waiting + [p.activity])   # fold short steps into this one
        sessions.append(Session(task_id=task.id, activity=name, hours=q / 4))
        waiting = []
    if waiting and sessions:                            # short steps at the very end
        sessions[-1].activity += "; then " + "; then ".join(waiting)
    if not sessions:                                    # under 15 minutes in total
        return fallback_sessions(task)
    return sessions


def explain_priority(task: Task, f: dict) -> str:
    """One friendly sentence explaining a task's rank, using ONLY the computed factors."""
    facts = (f"Task: {task.title} ({task.course}). Urgency {f['U']:.2f}, "
             f"grade weight {f['W']:.2f}, difficulty {f['D']:.2f}, "
             f"effort pressure {f['E']:.2f}. At risk: {f['at_risk']}. "
             f"Due {task.due_date}, worth {task.weight}% of the grade.")
    return ask("Explain in one short sentence to a student why this task has its priority. "
               "Use only the facts given. Mention the one or two biggest factors.", facts)