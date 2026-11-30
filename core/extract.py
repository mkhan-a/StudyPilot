"""Syllabus -> list of Tasks. The AI reads; plain code checks."""
import pdfplumber

from core.llm import ask_json
from core.models import ExtractionResult, Task
from core.verify import check_estimate, check_weight_total, verify_task

SYSTEM = """You extract every GRADED item from a course syllabus.
Rules:
- One entry per graded item (assignment, exam, quiz, project, graded reading).
- due_text: copy the due-date words EXACTLY as written, e.g. "Week 9 Thursday",
  "Oct 30", "TBA". Never convert, calculate or guess a date.
- weight: the item's % of the course grade as a number (20 for 20%).
  If no weight is stated, use null. Never invent a weight.
- est_hours: a realistic estimate of the total hours a student needs
  (reading, studying and doing the work).
- Include every deliverable listed in the course schedule (e.g. a project
  proposal), even if it has no weight of its own; use weight null.
- Skip ungraded items, holidays, office hours and readings with no grade."""

EXAMPLES = """EXAMPLE SYLLABUS:
Grading: Problem sets (4 x 5%) 20%, Midterm 30% (Week 8 Wednesday), Final project 50%.
Problem Set 1 due Sept 12. Problem Set 2 due Sept 26. Final project due Dec 4.

EXAMPLE ANSWER:
{"tasks": [
 {"title": "Problem Set 1", "type": "assignment", "due_text": "Sept 12", "weight": 5, "est_hours": 4},
 {"title": "Problem Set 2", "type": "assignment", "due_text": "Sept 26", "weight": 5, "est_hours": 4},
 {"title": "Midterm", "type": "exam", "due_text": "Week 8 Wednesday", "weight": 30, "est_hours": 12},
 {"title": "Final project", "type": "project", "due_text": "Dec 4", "weight": 50, "est_hours": 30}
]}
(Problem sets 3 and 4 are left out because the syllabus gives no dates for them.)
"""


def read_pdf(file) -> str:
    """Text of every page, plus every table turned into 'cell | cell | cell' lines."""
    parts = []
    with pdfplumber.open(file) as pdf:
        for page in pdf.pages:
            parts.append(page.extract_text() or "")
            for table in page.extract_tables():
                for row in table:
                    parts.append(" | ".join(cell or "" for cell in row))
    return "\n".join(parts)


def extract_tasks(course: str, syllabus: str, semester_start, difficulty: int = 3,
                  class_day: int = 0) -> list[Task]:
    result = ask_json(SYSTEM, EXAMPLES + "\nNOW THE REAL SYLLABUS:\n" + syllabus,
                      ExtractionResult)
    tasks = []
    for i, item in enumerate(result.tasks):
        checked = verify_task(item.model_dump(), syllabus, semester_start, class_day)
        tasks.append(Task(
            id=f"{course}-{i + 1}", course=course, title=item.title, type=item.type,
            due_date=checked["due_date"], due_text=item.due_text, weight=item.weight,
            est_hours=item.est_hours, difficulty=difficulty,
            flags=checked["flags"] + check_estimate(item.type, item.est_hours)))
    check_weight_total(tasks)
    return tasks