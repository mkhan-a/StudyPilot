# StudyPilot: An AI Student Study Planner

StudyPilot is an AI-powered study planner that helps students turn their course syllabi into a weekly study schedule. Students can paste or upload their syllabi, review the assignments and deadlines extracted by the AI, enter their class schedules and available study hours, and generate a study plan based on their availability.

Students can also update their schedules without having to start over. For example, they can tell StudyPilot that an assignment was moved to Friday or that they are busy on Saturday, and the app will adjust the schedule accordingly.

The main idea behind StudyPilot is AI suggests, plain code decides. I wanted to use AI for tasks that involve understanding and generating language, while using Python for calculations and decisions that need to be accurate, such as due dates, grade weights, study hours, and scheduling.

---

## Main features

Class schedules and availability: 
Students enter their class days and times, along with the number of hours they are available to study each day. Class hours are automatically accounted for when calculating available study time.

Task priorities: 
Tasks are ranked based on urgency, grade weight, difficulty, and estimated effort. The AI also explains why certain tasks have a higher priority.

Study session planning: 
The AI breaks assignments into smaller steps. For example, an essay might be divided into outlining, drafting, and revising, while a coding assignment might involve building, testing, and fixing code. Python first determines the type of assignment so the AI can generate more relevant study sessions.

Additional task details: 
Students can add notes when the syllabus doesn't provide enough information. For example, they can specify that an assignment requires a Google Colab notebook and a short report. The AI uses these details when generating study sessions.

Automatic scheduling: 
Python schedules study sessions on available days before their deadlines. It also checks that the schedule stays within the student's available hours and reports when there isn't enough time to complete everything.

Progress tracking and replanning: S
tudents can mark sessions as completed or in progress. They can also describe changes in their own words, such as updating a due date, adding an assignment, or changing their availability. The app then rebuilds the schedule around those changes.

Optional accounts:
 Users can use the app without creating an account. Creating an account allows them to save their study plan, change their password, or delete their account.





## 2. GenAI components and architecture

StudyPilot uses Claude Haiku through the Anthropic API. All AI requests are handled in one file, `core/llm.py`. The file asks the AI to return structured JSON, checks the response against a Pydantic schema, and retries the request with the validation error if the response doesn't match the expected format.

### GenAI components

1. **Task extraction** (`core/extract.py`)

   Uses information extraction and few-shot prompting to pull assignments, due dates, grade weights, category weights, and estimated completion hours from a syllabus. Due-date wording is copied directly from the syllabus.

2. **Output verification** (`core/verify.py`)

   Python checks the extracted information against the original syllabus. It checks whether due-date wording appears in the text, verifies and splits grade weights, applies limits to hour estimates, and flags information that may need to be reviewed.

3. **Study session planning** (`core/sessions.py`)

   Uses prompt engineering to break assignments into smaller, more specific study steps. Python first determines the assignment type (written, coding, art, or presentation), which helps the AI generate more relevant sessions. If the response doesn't work, the system retries once and then uses a predefined plan for that assignment type.

4. **Natural-language replanning** (`core/updates.py`)

   Allows students to describe changes in their own words. The AI converts these updates into structured changes, such as completed work, missed sessions, new due dates, added assignments, or changes to available study time. Python then applies those changes to the existing plan.

5. **Priority explanations** (`core/sessions.py`)

   Generates short explanations of why an assignment has a particular priority based on its ranking.

### Pipeline

The diagram below shows how AI, Python, and student input work together throughout the planning process.

```text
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

**https://studypilot-3i8vswfhui4fxyq3zdpqsn.streamlit.app/**

No installation or account is needed. If the app shows "This app has gone to sleep", click the button to wake it; it takes about a minute.



## 5. Sample inputs and usage

### Trying the built-in example

1. In the sidebar, change **Today's date** to **08/24/2026**, which is the first day of the example semester. If you leave it set to today's actual date, the example deadlines will already be in the past, so no study sessions will be scheduled.

2. Go to **1. Courses** and click **Try an example syllabus**. This loads a sample COSC 462 syllabus, along with the course name and class schedule (Monday and Wednesday, 4:30–7:10 PM). Then click **Extract tasks**.

3. Go to **2. Tasks** and review the extracted assignments. You may notice that the quizzes have no due dates because they are pop quizzes. You will also see that category weights, such as Homework (30%), are divided across the individual assignments (HW1–HW5). Click **Confirm tasks** when you're done.

4. Go to **3. Free time** and enter how many hours you are available to study each day. For example, you can enter 3 hours on weekdays and 5 hours on weekends. StudyPilot automatically accounts for your class time. Click **Confirm free time**.

5. Go to **4. Plan**. Click **Break tasks into sessions** to divide assignments into smaller steps, then click **Make my schedule** to generate your study plan.

6. Go to **5. Progress** to track your work. You can mark a study session as completed or enter an update in your own words. For example:
   - `I did 2 hours of HW1`
   - `HW2 moved to Friday`
   - `I'm busy Saturday`
   - `Add a quiz due next Monday, about 2 hours`

### Using your own syllabus

Enter the course name, class days and times, and the first day of the semester. Then upload a text-based PDF of your syllabus or paste the syllabus text directly into the app.

### Optional accounts

You can use StudyPilot without creating an account. If you want to save your study plan, click **Log in** in the sidebar to create an account. To change your password or delete your account, click **Hi \<name\>!** at the top of the sidebar.

##  Known limitations

Week-number dates are less reliable: 
The AI has a harder time determining due dates when a syllabus only provides a week number instead of an actual date. For example, if a syllabus says "Week 9" and mentions elsewhere that assignments are due on Sundays, the calculated date may be incorrect. In testing, only 18.5% of these dates were correct, compared to 94.7% for dates listed in tables. These items are flagged for students to double-check.

Class information is entered manually:
 Students must enter their course names, class days, class times, and semester start dates themselves. The app does not verify this information against the syllabus, so incorrect entries can affect the schedule.

One study plan per account: 
Each account can have one study plan covering all courses. There is currently no option to create separate plans for different semesters or compare different scheduling scenarios.

Schedules are based on hours: 
The scheduler determines how many hours a student should spend studying each day, but it does not assign specific start and end times to individual sessions.

Assignment types depend on task titles:
 Python uses keywords in assignment titles to determine the type of work required and which hour caps to apply. Assignments with unclear titles, such as "LD #1," may not be categorized correctly. Category weights are also divided equally among assignments.

Assignments without due dates are not scheduled:
 Pop quizzes and other assignments without a specific due date remain off the schedule until the student adds a date.

No calendar or Blackboard integration: 
StudyPilot does not currently connect to a student's calendar or Blackboard account. Students must update assignment deadlines themselves or tell the app when something changes.

Account persistence on Streamlit Cloud: 
The current deployment stores account information in files. Streamlit Community Cloud can delete these files when the app restarts, meaning saved accounts may not persist. Accounts work when running the app locally, but using a hosted database would be a better solution.

Scanned syllabi are not supported:
 Students can upload text-based PDFs or paste syllabus text, but scanned documents and images are not supported.

Privacy: 
Syllabus text is sent to the Anthropic API for processing. Students should avoid uploading documents containing personal information.

Cost: Every syllabus extraction, session plan and progress update is a separate paid request to the Anthropic API, so the cost of running StudyPilot grows as students add more syllabi and as more accounts are created. Longer syllabi use more tokens and cost more to read. In testing, 40 AI requests used about 107,000 input and 69,000 output tokens. Supporting many users would also need paid hosting and a database, adding to the cost.

Limited evaluation data:
 The evaluation used a relatively small dataset: 10 syllabi, 20 test students, 10 replanning messages, and 27 planning tasks. The test cases were labeled by one person who also designed the rules, and the AI evaluations were only run once or twice. The original syllabus PDFs were not included in the repository, so the extraction evaluation cannot be fully reproduced without them.
## Evaluation summary

I tested StudyPilot across six areas to see how well it extracts assignments, creates schedules, handles changes, and generates study sessions.

### 1. Task extraction (148 items across 10 syllabi)

- Precision: 78.9%
- Recall: 75.7%
- Correct grade weights: 70.3%
- Correct due dates: 47.3% overall
  - Dates listed in tables: 94.7%
  - Dates based on week numbers: 18.5%
- The verifier flagged 100% of incorrect items.

### 2. Scheduling (20 test students)

- StudyPilot generated schedules without breaking any scheduling rules (0/20).
- The rule-based scheduler also had no scheduling rule violations (0/20).
- The LLM-only approach broke a scheduling rule in 4 out of 20 plans, with 6 total violations.
- Deadline completion rates:
  - StudyPilot: 61%
  - Rule-based: 34%
  - LLM-only: 64%
- StudyPilot correctly identified all 5 impossible workloads.

### 3. Replanning (10 messages)

- All 12 requested changes were understood correctly.
- No changes were invented by the AI.
- All 10 updated schedules still followed the scheduling rules.
- On average, 68% of each original plan remained unchanged.

### 4. Weight settings

Changing the priority formula weights affected the schedules of 9 out of 20 students.

### 5. Task types and hour caps (148 items)

After updating the classification rules:

- Task type accuracy improved from 61.5% to 92.6%.
- Hour-cap accuracy improved from 88.5% to 98.0%.

### 6. Study session plans (108 plans)

- All plans passed the automated checks, both with and without Python determining the assignment type first.
- During manual review, the AI alone added unrequested written reports to 3 out of 6 coding plans.
- When Python determined the assignment type first, this happened in 0 out of 6 coding plans.

### Additional testing notes

One thing I noticed during testing was that AI-generated results can vary between runs. Using Python to verify extracted information and handle scheduling helped keep StudyPilot's plans within the scheduling rules, even when the AI's output changed.

Full results are available in `eval/results/`.
