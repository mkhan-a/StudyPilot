"""Syllabus -> list of Tasks. The AI reads; plain code checks."""
import pdfplumber

from core.llm import ask_json
from core.models import ExtractionResult, Task
from core.verify import (cap_estimate, check_estimate, check_weight_total, flag_possible_parts,
                         share_copied_weights, verify_task)

SYSTEM = """You extract every GRADED item from a course syllabus.
Rules:
- One entry per graded item (assignment, exam, quiz, project, graded reading).
- due_text: copy the due-date words EXACTLY as written, e.g. "Week 9 Thursday",
  "Oct 30", "TBA". Never convert, calculate or guess a date.
- weight: the item's % of the course grade as a number (20 for 20%).
  If no weight is stated, use null. Never invent a weight.
- points: if the syllabus gives points instead of percentages, copy the item's
  points here, leave weight null, and put the course's total points (if stated)
  in total_points.
- category, category_weight: if the syllabus gives a % for a whole category
  (e.g. "Homework 30%") rather than for each item, put the category name in
  category and its % in category_weight on EVERY item in that category, and
  leave weight null. Do not divide it yourself.
- Items with no date (e.g. pop quizzes, or in-class work "scheduled during the
  semester"): include them once with due_text "". Never invent a date.
- details: copy what the syllabus says about this item (one or two sentences),
  word for word. Use "" if it says nothing more.
- est_hours: a realistic estimate of the hours a student needs OUTSIDE class
  (reading, studying and doing the work). Time spent in class does not count.
  Small items need little time: an in-class activity or participation grade
  at most 1 hour, a short reflection at most 2 hours.
- Include every deliverable you hand in that is listed in the course schedule
  (e.g. a project proposal), even if it has no weight of its own. If it belongs
  to a graded category, give it that category and category_weight (a project
  proposal is part of the final project); otherwise use weight null.
- One task per graded item. If the schedule mentions the same item more than
  once (e.g. choosing or preparing a paper in one week and presenting it in a
  later week), make ONE task due on the last date and put the earlier step
  in details.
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
    # Points-based syllabi: use the stated total, or else add up the items' points.
    total = result.total_points or sum(item.points or 0 for item in result.tasks)
    # Category-based syllabi ("Homework 30%" with HW1-HW5): count the items in each
    # category, so plain code can split the category's weight equally between them.
    in_category = {}
    for item in result.tasks:
        if item.category:
            key = item.category.strip().lower()
            in_category[key] = in_category.get(key, 0) + 1
    tasks = []
    for i, item in enumerate(result.tasks):
        checked = verify_task(item.model_dump(), syllabus, semester_start, class_day)
        weight, flags = item.weight, checked["flags"]
        if weight is None and item.points and total:
            weight = round(item.points / total * 100, 2)      # e.g. 50 of 500 points = 10%
            how = "" if result.total_points else ", total added up from the items found"
            flags.append(f"Weight worked out from points ({item.points:g} of {total:g}{how}); "
                         "please check")
        if item.category and item.category_weight is not None and (
                weight is None or weight == item.category_weight):
            n = in_category[item.category.strip().lower()]
            weight = round(item.category_weight / n, 2)       # e.g. Homework 30% / 5 = 6%
            if n > 1:
                flags.append(f"Weight split from the category ({item.category} "
                             f"{item.category_weight:g}% / {n} items); please check")
        hours, cap_flags = cap_estimate(item.title, item.est_hours)   # plain-code limit
        tasks.append(Task(
            id=f"{course}-{i + 1}", course=course, title=item.title, type=item.type,
            due_date=checked["due_date"], due_text=item.due_text, details=item.details,
            weight=weight,
            est_hours=hours, difficulty=difficulty,
            flags=flags + (cap_flags or check_estimate(item.type, hours))))
    share_copied_weights(tasks)
    check_weight_total(tasks)
    flag_possible_parts(tasks)
    return tasks