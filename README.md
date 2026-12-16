# StudyPilot: An AI Student Study Planner

**Live app:** [PASTE YOUR STREAMLIT URL HERE]
**Author:** Mahnoor Khan · COSC 462/661 Generative AI and Large Language Models, Fall 2026

StudyPilot turns course syllabi into a week-by-week study plan. A student pastes or uploads a syllabus, checks the tasks the AI found, enters their free time and class times, and gets a schedule of concrete study sessions that fits the hours they actually have. When plans change, the student can tell StudyPilot in plain words ("Lab 3 moved to Friday, I'm busy Saturday") and the plan updates.

The design rule throughout is **AI suggests, plain code decides**: the language model reads and writes language, and ordinary Python code owns every number that must be right (dates, weights, hours, and where each session goes).

---

## 1. Project overview and main features

- **Syllabus to task list.** Paste text or upload a PDF syllabus. The AI extracts every graded item with its due date, weight and an hour estimate.
- **Automatic checking.** Code verifies each item against the syllabus text, works out dates given only as week numbers, splits category weights (e.g. "Homework 30%" across five homeworks), caps unrealistic hour estimates and flags anything it is unsure about.
- **Student review.** Every task is shown in an editable table with its flags. Nothing is scheduled until the student confirms.
- **Multiple courses.** Add as many syllabi as needed; each course gets its own color in every table and schedule.
- **Class times taken out.** Students enter when each class meets (the same time every day, or different times on different days), and those hours are removed from their study time.
- **Priorities.** Tasks are ranked with a formula from urgency, grade weight, difficulty and effort, and the AI can explain the top priorities in plain words.
- **Study sessions.** The AI breaks each task into concrete sessions (e.g. "outline the essay", "draft the body"). Code first decides how the task is completed (written, coding, art, presentation, or an exam) from the title and course code, so an essay gets outline-draft-revise steps instead of practice essays, and coding homework gets build-run-fix steps.
- **Student notes.** A Details column on the Tasks page lets students add what the syllabus leaves out (e.g. "Colab notebook on the professor's GitHub + short report"); the AI follows it when planning.
- **Schedule.** A deterministic scheduler places sessions on days before each deadline, never over the student's free hours, and reports clearly when there isn't enough time.
- **Progress and replanning.** Students mark sessions done or in progress, or type changes in their own words; the plan is rebuilt around them.
- **Optional accounts.** Anyone can use the app without an account. Logging in saves the plan between visits; students can change their password or delete their account.

## 2. GenAI components and architecture

StudyPilot uses Claude Haiku through the Anthropic API. All AI calls go through one file, `core/llm.py`, which requests structured JSON, validates it against a Pydantic schema and retries with the error message if the reply doesn't fit.

| # | GenAI component | Technique | Where |
|---|---|---|---|
| 1 | **Task extraction** | Information extraction with structured output and few-shot prompting (due-date words copied exactly, weights, category weights, hour estimates) | `core/extract.py` |
| 2 | **Output verification** | Code checks every AI answer against the syllabus: date words must appear in the text, weights are checked and split, estimates are capped, doubtful items are flagged | `core/verify.py` |
| 3 | **Session planning** | Prompt-engineered planning: tasks broken into concrete study steps; code decides the task kind (written, coding, art, presentation) first, retries once, and falls back to a fixed plan for that kind | `core/sessions.py` |
| 4 | **Natural-language replanning** | Free-text updates parsed into structured changes (work done, missed, new due date, new task, free-time change) that code then applies | `core/updates.py` |
| 5 | **Priority explanations** | Short explanations of why a task ranks where it does | `core/sessions.py` |

**Pipeline**

```
Syllabus ──► [AI] Extract ──► [Code] Verify ──► [Student] Confirm ──► [AI] Plan sessions ──► [Code] Schedule ──► Weekly plan
                                                                                                   ▲                  │
                                                                                                   │                  ▼
                                                                                     [AI] Replan ◄── [Student] Progress / "did 2 h of bio"
```

**Project layout**

```
studypilot/
├── app.py                 # the Streamlit app (all pages)
├── requirements.txt
├── assets/style.css       # custom styles
├── .streamlit/config.toml # blue and green theme
├── core/
│   ├── llm.py             # the only file that calls the AI
│   ├── models.py          # data shapes (Pydantic)
│   ├── extract.py         # syllabus -> tasks (AI)
│   ├── verify.py          # checks the AI's output (code)
│   ├── priority.py        # priority formula (code)
│   ├── scheduler.py       # places sessions on days (code)
│   ├── sessions.py        # task -> study sessions (AI)
│   ├── updates.py         # free text -> changes (AI)
│   └── storage.py         # optional accounts and saved plans (code)
├── data/samples/          # example syllabus for the "Try an example" button
└── eval/
    ├── run_eval.py        # Tests 1-4: extraction, scheduling, replanning, weights
    ├── eval_kinds.py      # Test 5: task kinds and hour caps (no AI calls)
    ├── eval_plans.py      # Test 6: session plans, with vs. without code-decided kinds
    ├── kind_labels.csv    # labels for Tests 5 and 6
    ├── scenarios/         # 20 test students
    ├── replanning/        # 10 free-text update messages
    ├── syllabi/           # hand-labeled answer keys (syllabus PDFs not included)
    └── results/           # CSV results of every test
```

## 3. Installation and local run

You need Python 3.10 or newer and an Anthropic API key.

```bash
git clone [PASTE YOUR GITHUB REPO URL HERE]
cd studypilot

python3 -m venv .venv            # Windows: python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Create a file named `.env` in the project folder with your key (this file is in `.gitignore` and is never uploaded):

```
ANTHROPIC_API_KEY=your-key-here
```

Run the app:

```bash
streamlit run app.py
```

A browser tab opens at `http://localhost:8501`.

**Deploying:** on Streamlit Community Cloud, add `ANTHROPIC_API_KEY` under the app's **Settings → Secrets** instead of using a `.env` file.

**Running the evaluation** (optional): put the test syllabi in `eval/syllabi/` (the PDFs are not included in this repo; see Known limitations), then run:

```bash
python -m eval.run_eval
```

Results are written to `eval/results/` as CSV files. Two more tests score the task kinds and hour caps (free, no AI calls) and the AI's session plans (about 55 AI calls):

```bash
python -m eval.eval_kinds
python -m eval.eval_plans
```

## 4. Deployed application

**[PASTE YOUR STREAMLIT URL HERE]**

No installation or account is needed. If the app shows "This app has gone to sleep", click the button to wake it; it takes about a minute.

## 5. Sample inputs and usage

**Quick start with the built-in example**

1. In the sidebar, set **Today's date** to **08/24/2026**, the first day of the example semester. If you keep today's real date, the example's deadlines are already past and nothing gets scheduled.
2. On **1. Courses**, click **Try an example syllabus**. This fills in a sample COSC 462 syllabus, the course name and its class times (Mon/Wed, 4:30–7:10 PM). Click **Extract tasks**.
3. On **2. Tasks**, review the rows. Notice the flags: quizzes have no dates (pop quizzes), and category weights such as Homework 30% are split across HW1–HW5. Click **Confirm tasks**.
4. On **3. Free time**, enter your free hours per day (for example 3 on weekdays, 5 on weekends). Class time is subtracted automatically. Click **Confirm free time**.
5. On **4. Plan**, click **Break tasks into sessions**, then **Make my schedule**.
6. On **5. Progress**, mark a session done, or type an update such as:
   - `I did 2 hours of HW1`
   - `HW2 moved to Friday`
   - `I'm busy Saturday`
   - `Add a quiz due next Monday, about 2 hours`

**Using your own syllabus:** enter the course name, the days and times the class meets, and the first day of the semester, then upload the PDF or paste the text.

**Accounts (optional):** click **Log in** in the sidebar to create an account and save your plan. Click **Hi \<name\>!** at the top of the sidebar to change your password or delete your account.

## 6. Known limitations

- **Week-number dates are the weakest case.** When a syllabus gives only "Week 9" and states the weekday somewhere else (e.g. "due Sundays"), the date is often wrong. In testing, only 18% of these dates were correct (vs. 95% for dates in tables). Such items are flagged for the student to check.
- **Class details are entered by hand.** The course name, class days, class times and semester start are typed by the student and can't be checked against the syllabus. A mistake (wrong day, AM vs. PM) carries into the plan.
- **One study plan per student.** Each account holds a single plan covering all courses; there are no separate plans per semester or "what-if" plans.
- **Hours, not clock times.** The scheduler plans hours per day, not specific times of day.
- **Title-based rules.** Task kinds and hour caps come from words in the task title, so written work with an uninformative title (e.g. "LD #1") gets no kind. Category weights are split equally among items.
- **Undated items aren't scheduled.** Pop quizzes and other items with no date stay off the plan until the student adds a date.
- **No calendar or Blackboard link.** If a due date changes, the student updates it by hand or by typing the change.
- **Saved accounts don't last on Streamlit Cloud.** The deployed app stores accounts as files, and Streamlit Community Cloud deletes those files when the app restarts (after about 12 hours without visitors, or on each redeploy). Accounts persist when the app is run locally; a hosted database would fix this.
- **Pasted text or text-based PDFs only.** Scanned syllabi or photos are not supported.
- **Privacy.** Syllabus text is sent to the Anthropic API for processing; don't upload anything with personal information.
- **Evaluation scope.** The test sets are small (10 syllabi with 148 hand-labeled items, 20 test students, 10 update messages, 27 planning tasks), labeled by one person who also designed the rules, and the AI tests were run once or twice. The syllabus PDFs used for testing belong to their instructors and are not included in this repository, so the extraction test can't be rerun without them.

## Evaluation summary

| Test | Result |
|---|---|
| 1. Extraction (148 items, 10 syllabi) | Precision 78.9%, recall 75.7%; 70.3% correct weights, 47.3% correct dates (94.7% for dates in tables, 18.5% for week numbers); 100% of wrong items flagged by the verifier |
| 2. Scheduling (20 test students) | Plans breaking a rule: StudyPilot 0/20, rule-based 0/20, LLM-only 4/20 (6 violations). Deadlines met: 61%, 34%, 64%. Shortfall reported for impossible workloads: 5/5, 0/5, 5/5 |
| 3. Replanning (10 messages) | 12/12 changes understood, no invented changes, 10/10 schedules still valid, 68% of each plan unchanged |
| 4. Weight settings | Changing the weights changed the schedule for 9 of 20 students |
| 5. Task kinds and hour caps (148 items) | Kind accuracy 61.5% (Dec 7 rules) to 92.6%; hour-cap accuracy 88.5% to 98.0% |
| 6. Session plans (108 plans) | 100% pass on all checks with and without code-decided kinds; read by hand, the AI alone added unrequested write-ups to 3 of 6 coding plans vs. 0 of 6 |

Full results are in `eval/results/`.