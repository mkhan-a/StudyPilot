"""Task -> concrete study sessions (AI), plus short explanations of the ranking (AI)."""
import re

from core.llm import ask, ask_json
from core.models import PlannedSession, Session, SessionPlan, Task

SYSTEM = """You plan study sessions for ONE task a student must complete.
Rules:
- Each session is a specific, concrete activity: what to read, solve, write or
  review. Bad: "Study for midterm". Good: "Redo practice problems 1-10, Ch. 4".
- Each session lasts 0.5 to 3 hours.
- List sessions in the order the student should do them.
- The hours must add up to the total hours given. Do not change the total.
- The details may include notes the student added (e.g. "Colab notebook from
  the professor's GitHub, plus a short report"). Follow them: they describe
  the real format better than the syllabus.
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
  * Coding work (programming homework, implementation, coding project): read
    the instructions, work through the parts, run and check the results, fix
    what doesn't work, then finish anything else the instructions ask for and
    submit. No practice questions. Don't assume the format (a notebook, a
    repository, a README, a report): plan the steps the details state.
  * Art or design work the student makes (drawing, painting, portfolio,
    design, video): gather references, sketch ideas, make THE ACTUAL piece,
    refine it, then prepare it for critique or submission.
  * Presentations or pitches: prepare the content, make the slides, then
    rehearse out loud and time it.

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


# How a task is completed, decided by plain code from whole words in its title (and, for
# coding and art, the course code). "Take-home" is read as "take home". Chosen from the assignment types in 10 real syllabi.
PRESENTATION_WORDS = ["presentation", "presentations", "pitch", "symposium", "speech"]
WRITTEN_WORDS = ["essay", "paper", "reflection", "take home", "report",
                 "proposal", "draft", "outline", "thesis", "bibliography", "analysis",
                 "memo", "journal", "resume", "cover letter"]
CODING_WORDS = ["coding", "programming", "program", "implement", "implementation", "code",
                "app", "website", "software", "algorithm", "github"]
ART_WORDS = ["portfolio", "sketch", "sketches", "sketchbook", "drawing", "painting",
             "sculpture", "artwork", "illustration", "photograph", "photography", "ceramics", "collage", "mural",
             "storyboard", "animation", "studio", "art project", "design project", "video", "film"]
# Course codes of computer science classes: their homework, labs and projects are coding
# work unless the title says otherwise (e.g. "Final Report" in a CS writing course).
CODING_COURSES = ["cosc", "csci", "cmsc", "cis", "cs", "comp", "cse", "itec", "swe"]
CODING_TASKS = ["hw", "homework", "assignment", "lab", "project", "exercise"]
# Course codes of studio art and design classes: their projects are art work.
ART_COURSES = ["art", "arts", "dsgn", "des", "gd", "phot", "studio"]
ART_TASKS = ["project", "assignment", "piece", "critique"]
PRACTICE_WORDS = ["practice", "timed", "mock", "sample question"]

# What the AI is told about each kind of task.
HOW = {
    "presentation": "the student prepares and gives a presentation. Plan preparing the "
                    "content, making the slides and rehearsing out loud.",
    "written": "the student writes and submits it. Plan review, outline, draft and revise "
               "of the actual piece.",
    "coding": "the student completes and submits programming work. Plan reading the "
              "instructions, working through the parts, running and checking the results, "
              "and fixing what fails. Include a write-up, README or report only if the "
              "details mention one.",
    "art": "the student makes and submits a piece of art or design. Plan references, "
           "sketches, making the actual piece and refining it.",
}

# If the AI keeps planning practice work for one of these, plain code uses a fixed plan.
# Each step is (activity, share of the task's hours).
PLANS = {
    "presentation": [("Read the presentation requirements and rubric", 0.1),
                     ("Read and take notes on the material you will present", 0.3),
                     ("Outline the talk and make the slides", 0.3),
                     ("Rehearse out loud and time it; trim what runs long", 0.2),
                     ("Final run-through; submit the slides if required", 0.1)],
    "written": [("Read the instructions and rubric on Blackboard", 0.1),
                ("Review your notes and readings on the topics it covers", 0.3),
                ("Outline it: main argument and points, in order", 0.15),
                ("Write the full first draft", 0.3),
                ("Revise, proofread and submit", 0.15)],
    "coding": [("Read the assignment instructions and any starter code or notebook", 0.1),
               ("Plan the parts and get your tools ready", 0.1),
               ("Work through the main parts of the assignment", 0.4),
               ("Run and check the results; fix what fails", 0.25),
               ("Finish anything else the instructions ask for, then submit", 0.15)],
    "art": [("Read the project brief and critique criteria", 0.05),
            ("Gather references and inspiration", 0.15),
            ("Sketch ideas or studies and choose one", 0.2),
            ("Make the piece", 0.4),
            ("Refine and finish; prepare it for critique or submission", 0.2)],
}


def has_any(text: str, words: list[str]) -> bool:
    """True if any of the words or phrases appears as whole words: "lab" is found in
    "Lab 4" but not in "syllabus", and "script" would not match "description"."""
    padded = " " + " ".join(re.findall(r"[a-z]+|[0-9]+", text.lower())) + " "   # "HW1" -> "hw 1"
    return any(f" {w} " in padded for w in words)


def task_kind(task: Task) -> str | None:
    """'presentation', 'written', 'coding', 'art', or None (e.g. exams: the AI decides)."""
    title = task.title
    course_code = (re.findall(r"[a-z]+", task.course.lower()) or [""])[0]   # "COSC 462" -> "cosc"
    if has_any(title, PRESENTATION_WORDS):
        return "presentation"            # first: "Paper presentation" is not a paper
    if has_any(title, WRITTEN_WORDS):
        return "written"
    if has_any(title, CODING_WORDS) or (course_code in CODING_COURSES
                                        and has_any(title, CODING_TASKS)):
        return "coding"
    if has_any(title, ART_WORDS) or (course_code in ART_COURSES
                                     and has_any(title, ART_TASKS)):
        return "art"
    return None


def is_written(task: Task) -> bool:
    return task_kind(task) == "written"


def has_practice(items) -> bool:
    return any(w in p.activity.lower() for p in items for w in PRACTICE_WORDS)


def plan_sessions(task: Task, context: str = "") -> list[Session]:
    kind = task_kind(task)
    message = (f"Course: {task.course}\nTask: {task.title} (type: {task.type})\n"
               f"Due: {task.due_date}\nTotal hours: {task.hours_left:g}\n"
               f"What the syllabus says about it: {context or task.details or 'nothing more'}")
    if kind:   # plain code decides how the task is completed, not the AI
        message += (f"\nHow it is completed: {HOW[kind]} NO practice essays, "
                    "practice questions or timed practice.")
    items = []
    for attempt in range(2):            # one retry if the plan has practice work it shouldn't
        try:
            plan = ask_json(SYSTEM, message, SessionPlan)
            items = [p for p in plan.sessions if p.hours > 0]
        except ValueError:
            items = []
        if not (kind and has_practice(items)):
            break
        message += "\nYour last plan included practice work. Remove it."
    if kind and has_practice(items):    # still there: use the fixed plan instead
        items = [PlannedSession(activity=a, hours=share * task.hours_left)
                 for a, share in PLANS[kind]]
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