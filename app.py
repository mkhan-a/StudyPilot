"""StudyPilot: the screens. Run with:  streamlit run app.py"""
import uuid
from datetime import date, datetime, time
from pathlib import Path

import pandas as pd
import streamlit as st

from core.extract import extract_tasks, read_pdf
from core.models import WEEKDAYS, Availability, Task
from core.priority import factors, rank
from core.storage import check_login, create_account, load_plan, save_plan
from core.scheduler import check_schedule, find_conflicts, schedule, without_classes
from core.sessions import explain_priority, plan_sessions
from core.updates import apply_changes, parse_update, update_progress, what_changed

st.set_page_config(page_title="StudyPilot", page_icon=":mortar_board:", layout="wide")

# ---- Memory: Streamlit reruns this whole file on every click, so we keep
# ---- everything the app must remember in st.session_state.
ss = st.session_state
ss.setdefault("tasks", [])
ss.setdefault("sessions", [])
ss.setdefault("placed", [])
ss.setdefault("unscheduled", [])
ss.setdefault("avail", Availability(weekly_hours={d: 4.0 for d in WEEKDAYS}))
ss.setdefault("classes", {})   # course -> {"days": ["Mon", "Wed"], "start": time, "end": time}
ss.setdefault("syllabus_text", "")
ss.setdefault("user", None)    # the username of whoever is logged in


# ---- Course colors: each course gets its own color everywhere in the app.
# (name for st.markdown badges, light background for table rows)
COLORS = [("blue", "#dbeafe"), ("green", "#dcfce7"), ("orange", "#ffedd5"),
          ("violet", "#ede9fe"), ("red", "#fee2e2"), ("gray", "#e5e7eb")]


def course_color(course: str) -> tuple[str, str]:
    """Courses in alphabetical order take the colors in turn, so a course
    keeps its color as long as the same courses are loaded."""
    courses = sorted({t.course for t in ss.tasks})
    i = courses.index(course) if course in courses else len(courses)
    return COLORS[i % len(COLORS)]


def badge(course: str) -> str:
    """A colored label for st.markdown, e.g. ':blue-background[PSYC 447]'."""
    return f":{course_color(course)[0]}-background[{course}]"


def tint(df: pd.DataFrame, courses: list[str]):
    """Color each table row by its course. courses[i] is the course of row i."""
    def row_style(row):
        i = df.index.get_loc(row.name)
        color = course_color(courses[i])[1] if i < len(courses) else ""
        return [f"background-color: {color}; color: #111827" if color else ""] * len(row)
    numbers = df.select_dtypes("number").columns          # show 1.5, not 1.500000
    return df.style.apply(row_style, axis=1).format("{:g}", subset=numbers, na_rep="")


def class_hours() -> dict[str, float]:
    """Hours spent in class on each weekday, from every course's class times."""
    per_day = {d: 0.0 for d in WEEKDAYS}
    for c in ss.classes.values():
        length = (datetime.combine(date.today(), c["end"])
                  - datetime.combine(date.today(), c["start"])).total_seconds() / 3600
        for d in c["days"]:
            per_day[d] += max(0.0, length)          # an end time before the start counts as 0
    return per_day


def study_time():
    """The student's free hours with class time taken out: what the scheduler may use."""
    return without_classes(ss.avail, class_hours())


def load_example():
    """Fill in a made-up example course so a new visitor can try the app right away."""
    with open(Path(__file__).parent / "data" / "samples" / "sample_syllabus.txt") as f:
        ss.syllabus_text = f.read()
    ss.course_name = "BIO 110"


st.title("StudyPilot", icon=":material/school:")
st.caption("Upload a syllabus, confirm your tasks, set your free time, get a study plan.")

# ---- Log in: nothing below this block runs until someone is logged in. ----
if not ss.user:
    login_tab, signup_tab = st.tabs(["Log in", "Create account"])
    with login_tab:
        with st.form("login"):
            name = st.text_input("Username")
            password = st.text_input("Password", type="password")
            if st.form_submit_button("Log in", type="primary"):
                if check_login(name, password):
                    ss.user = name.lower()
                    load_plan(ss.user, ss)          # bring back the saved study plan
                    st.rerun()
                st.error("Wrong username or password.")
    with signup_tab:
        with st.form("signup"):
            name = st.text_input("Choose a username")
            password = st.text_input("Choose a password (at least 6 characters)", type="password")
            if st.form_submit_button("Create account", type="primary"):
                problem = create_account(name, password)
                if problem:
                    st.error(problem)
                else:
                    ss.user = name.lower()
                    st.rerun()
    st.stop()

today = st.sidebar.date_input("Today's date", date.today(), format="MM/DD/YYYY")   # change it to demo any day

# Navigation in the sidebar: only the chosen page is drawn on each run.
# A button can send the student to the next page: it saves the page name in
# ss.go_to and reruns the app; the menu then switches here, before it is drawn.
if "go_to" in ss:
    ss.page = ss.pop("go_to")
page = st.sidebar.radio("Go to", ["1. Courses", "2. Tasks", "3. Free time",
                                  "4. Plan", "5. Progress"], key="page")
# The app's custom styles (sidebar menu, class-time dash): see assets/style.css.
css = Path(__file__).parent / "assets" / "style.css"
st.markdown(f"<style>{css.read_text()}</style>", unsafe_allow_html=True)
st.sidebar.divider()
if "flash" in ss:                        # a message saved before switching pages
    st.success(ss.pop("flash"))
st.sidebar.info("Uploaded text is sent to an AI service for processing. "
                "Don't upload anything with personal information.")

# The logged-in student's name and Log out, at the bottom of the sidebar.
st.sidebar.divider()
st.sidebar.markdown(f"**{ss.user}**")
if st.sidebar.button("Log out"):
    save_plan(ss.user, ss)
    for key in list(ss.keys()):                 # forget everything in this browser tab
        del ss[key]
    st.rerun()

# ---- 1. Courses: syllabus in, tasks out ----------------------------------
if page == "1. Courses":
    semester_start = st.date_input("First day of the semester", date(2026, 8, 24), format="MM/DD/YYYY")
    course = st.text_input("Course name (e.g. PSYC 447)", key="course_name")
    difficulty = st.slider("How hard is this course for you?", 1, 5, 3)
    class_days = st.multiselect("Which days does this class meet? (When the syllabus gives "
                                "only a week number, the first of these days is used.)",
                                WEEKDAYS, default=["Mon"])
    # "Class time  [10:00 AM] - [11:15 AM]": one label, two time boxes with a dash between.
    start_col, dash_col, end_col = st.columns([10, 1, 10], vertical_alignment="bottom")
    class_start = start_col.time_input("Class time", time(10, 0), step=900, format="12h")
    dash_col.markdown("<div class='class-time-dash'>–</div>",
                      unsafe_allow_html=True)
    class_end = end_col.time_input("Class ends", time(11, 15), step=900, format="12h",
                                   label_visibility="hidden")    # hidden, but keeps the row level
    times_ok = class_end > class_start
    if not times_ok:
        st.error(f"Class ends ({class_end:%I:%M %p}) must be after it starts "
                 f"({class_start:%I:%M %p}). Check AM and PM.")
    upload = st.file_uploader("Upload the syllabus (PDF)", type="pdf")
    st.text_area("...or paste the syllabus text", key="syllabus_text", height=200)
    st.button("Try an example syllabus", on_click=load_example,
              help="Fills in a made-up BIO 110 syllabus (Tue/Thu 10:00-11:15 AM) to test with.")
    if st.button("Extract tasks", type="primary"):
        text = read_pdf(upload) if upload else ss.syllabus_text
        if not course.strip():
            st.warning("Enter the course name first. The AI uses it when planning sessions.")
        elif not class_days:
            st.warning("Pick at least one day the class meets.")
        elif not times_ok:
            st.warning("Fix the class times first (the end must be after the start).")
        elif not text.strip():
            st.warning("Upload a PDF or paste some text first.")
        else:
            with st.spinner("Reading the syllabus..."):
                first_day = min(WEEKDAYS.index(d) for d in class_days)   # Tue+Thu -> Tue
                new = extract_tasks(course, text, semester_start, difficulty, first_day)
            ss.tasks = [t for t in ss.tasks if t.course != course] + new
            ss.classes[course] = {"days": class_days, "start": class_start, "end": class_end}
            ss.flash = f"Found {len(new)} graded items in {course}. Check every row below."
            ss.go_to = "2. Tasks"
            st.rerun()

# ---- 2. Tasks: the student reviews and edits everything ------------------
if page == "2. Tasks":
    if not ss.tasks:
        st.info("No tasks yet. Add a syllabus on the Courses page.")
    else:
        st.write("Check every row, fix anything wrong, then press **Confirm tasks**. "
                 "Rows with flags need your attention.")
        table = pd.DataFrame([{
            "course": t.course, "title": t.title, "type": t.type, "due_date": t.due_date,
            "weight": t.weight, "est_hours": t.est_hours, "difficulty": t.difficulty,
            "details": t.details, "flags": "; ".join(t.flags)} for t in ss.tasks])
        edited = st.data_editor(
            tint(table, [t.course for t in ss.tasks]), num_rows="dynamic", width="stretch",
            column_config={
                "due_date": st.column_config.DateColumn("Due date", format="MM/DD/YYYY"),
                "weight": st.column_config.NumberColumn("Weight (%)", min_value=0, max_value=100),
                "est_hours": st.column_config.NumberColumn("Hours needed", min_value=0.5, step=0.5),
                "difficulty": st.column_config.NumberColumn("Difficulty", min_value=1, max_value=5),
                "details": st.column_config.TextColumn("What the syllabus says", width="large"),
                "flags": st.column_config.TextColumn("Flags", disabled=True)})
        if st.button("Confirm tasks", type="primary"):
            rows = edited.to_dict("records")
            # Tasks without a date (e.g. pop quizzes) are allowed: they wait until you add one.
            def value(r, key, default):        # rows you add by hand may have blanks
                return default if pd.isna(r[key]) or r[key] == "" else r[key]

            # Same course + title as before = same task: keep its id and progress,
            # so adding a second syllabus doesn't wipe the first one's sessions.
            old = {(t.course, t.title): t for t in ss.tasks if t.confirmed}
            def same(r):
                return old.get((value(r, "course", "Other"), value(r, "title", "Task")))

            ss.tasks = [Task(
                id=same(r).id if same(r) else f"t{uuid.uuid4().hex[:6]}",
                done=bool(same(r) and same(r).done),
                hours_done=same(r).hours_done if same(r) else 0.0,
                course=value(r, "course", "Other"), title=value(r, "title", "Task"),
                type=value(r, "type", "other"),
                due_date=None if pd.isna(r["due_date"]) else pd.Timestamp(r["due_date"]).date(),
                weight=None if pd.isna(r["weight"]) else float(r["weight"]),
                est_hours=float(value(r, "est_hours", 2)),
                difficulty=int(value(r, "difficulty", 3)),
                details=str(value(r, "details", "")),
                confirmed=True) for r in rows]
            # Keep sessions of tasks that still exist with the same hours needed.
            before = {t.id: t.est_hours for t in old.values()}
            now = {t.id: t.est_hours for t in ss.tasks}
            ss.sessions = [s for s in ss.sessions
                           if s.task_id in now and now[s.task_id] == before.get(s.task_id)]
            ss.placed = []
            ss.flash = "Tasks confirmed. Now set how many hours you can study each day."
            ss.go_to = "3. Free time"
            st.rerun()

# ---- 3. Free time ----------------------------------------------------------
if page == "3. Free time":
    st.write("How many hours are you free on each day, **including time in class**? "
             "Your class times are taken out automatically.")
    cols = st.columns(7)
    for col, day in zip(cols, WEEKDAYS):
        ss.avail.weekly_hours[day] = col.number_input(
            day, 0.0, 12.0, ss.avail.weekly_hours.get(day, 2.0), 0.5)
    ss.avail.daily_cap = st.number_input("Never more than this many study hours in one day",
                                         0.5, 12.0, ss.avail.daily_cap, 0.5)

    st.subheader("Your class times")
    if not ss.classes:
        st.info("Class times are saved when you extract a course's tasks.")
    else:
        table = pd.DataFrame([{"course": name, "days": ", ".join(c["days"]),
                               "starts": c["start"], "ends": c["end"]}
                              for name, c in ss.classes.items()])
        edited = st.data_editor(
            tint(table, list(ss.classes)), width="stretch", hide_index=True,
            disabled=["course"],
            column_config={"days": st.column_config.TextColumn("Days (e.g. Mon, Wed)"),
                           "starts": st.column_config.TimeColumn("Starts", format="h:mm a", step=900),
                           "ends": st.column_config.TimeColumn("Ends", format="h:mm a", step=900)})
        for _, row in edited.iterrows():           # keep any edits the student makes
            days = [d for d in WEEKDAYS if d.lower() in str(row["days"]).lower()]
            ss.classes[row["course"]] = {"days": days, "start": row["starts"], "end": row["ends"]}
            if row["ends"] <= row["starts"]:       # counted as 0 h until it's fixed
                st.error(f"{row['course']}: class ends ({row['ends']:%I:%M %p}) before it starts "
                         f"({row['starts']:%I:%M %p}). Check AM and PM.")

    # What the scheduler will use: free hours minus class hours, day by day.
    study, in_class = study_time(), class_hours()
    st.subheader("Hours left for studying")
    st.dataframe(pd.DataFrame(
        [{"day": d, "free": ss.avail.weekly_hours[d], "in class": round(in_class[d], 2),
          "left for studying": round(min(study.weekly_hours[d], study.daily_cap), 2)} for d in WEEKDAYS]
    ).style.format("{:g}", subset=["free", "in class", "left for studying"]),
        hide_index=True, width="stretch")

    # Everything above is saved as you type; the button confirms it and moves on.
    if st.button("Confirm free time", type="primary"):
        ss.flash = (f"Free time saved: {sum(min(h, study.daily_cap) for h in study.weekly_hours.values()):g} h "
                    "a week for studying. Now plan your study sessions.")
        ss.go_to = "4. Plan"
        st.rerun()

# ---- 4. Plan ----------------------------------------------------------------
if page == "4. Plan":
    ready = [t for t in ss.tasks if t.confirmed and not t.done and t.due_date]
    no_date = [t for t in ss.tasks if t.confirmed and not t.done and not t.due_date]
    if no_date:                           # e.g. pop quizzes: nothing to schedule yet
        st.info("No date yet, so not scheduled: "
                + ", ".join(f"{t.course}: {t.title}" for t in no_date)
                + ". Add the date on the Tasks page when it's announced.")
    if not ready:
        st.info("Confirm your tasks on the Tasks page first.")
    else:
        st.markdown("**Your courses:** " + "  ".join(badge(c) for c in
                                                     sorted({t.course for t in ready})))
        st.subheader("Priorities")
        ranked = rank(ready, study_time(), today)
        st.dataframe(tint(pd.DataFrame([{
            "task": t.title, "course": t.course, "due": f"{t.due_date:%m/%d/%Y}",
            **{k: round(v, 2) for k, v in factors(t, study_time(), today).items() if k != "at_risk"},
            "at risk": factors(t, study_time(), today)["at_risk"]} for t in ranked]),
            [t.course for t in ranked]), width="stretch")
        if st.button("Explain the top 3"):
            for t in ranked[:3]:
                st.write(f"**{t.title}:** {explain_priority(t, factors(t, study_time(), today))}")

        st.subheader("Step 1: Plan study sessions")
        for c in find_conflicts(ready, study_time(), today):
            st.error(f"Not enough time before {c['by']:%m/%d/%Y}: you need {c['needed']:g} h "
                     f"but have {c['free']:g} h free ({c['short']:g} h short). Add free time, "
                     "raise your daily limit, or lower some estimates. Otherwise the most "
                     "important work (by priority) is planned and the rest is left out.")
        redo = st.checkbox("Also re-plan tasks that already have sessions")
        if st.button("Break tasks into sessions"):
            with st.spinner("Planning sessions..."):
                has_open = {s.task_id for s in ss.sessions if s.status != "done"}
                todo = [t for t in ready if redo or t.id not in has_open]
                redo_ids = {t.id for t in todo}
                # Keep finished work, and open sessions of tasks we're not re-planning.
                ss.sessions = [s for s in ss.sessions
                               if s.status == "done" or s.task_id not in redo_ids]
                ss.sessions += [s for t in todo for s in plan_sessions(t)]
        if ss.sessions:
            st.write("Edit any session before scheduling:")
            names = {t.id: f"{t.course}: {t.title}" for t in ss.tasks}
            sess = pd.DataFrame([{"task": names[s.task_id], "activity": s.activity,
                                  "hours": s.hours} for s in ss.sessions])
            course_of = {t.id: t.course for t in ss.tasks}
            sess = st.data_editor(tint(sess, [course_of[s.task_id] for s in ss.sessions]),
                                  width="stretch",
                                  column_config={"task": st.column_config.TextColumn(disabled=True)})

            st.subheader("Step 2: Schedule")
            if st.button("Make my schedule", type="primary"):
                for s, (_, row) in zip(ss.sessions, sess.iterrows()):
                    s.activity, s.hours = row["activity"], float(row["hours"])
                ss.placed, ss.unscheduled = schedule(ready, ss.sessions, study_time(), today)

    if ss.placed:
        names = {t.id: f"{t.course}: {t.title}" for t in ss.tasks}
        by_id = {t.id: t for t in ss.tasks}
        for day, group in pd.DataFrame([s.model_dump() for s in ss.placed]).groupby("day"):
            with st.container(border=True):
                st.markdown(f"**{day:%A, %m/%d/%Y}**")
                for _, s in group.iterrows():
                    started = " (in progress)" if s["status"] == "in_progress" else ""
                    task = by_id[s["task_id"]]
                    activity = s["activity"].replace("$", "\\$")   # $ would start math in markdown
                    st.markdown(f"{badge(task.course)} {s['hours']:g} h — **{task.title}**: "
                                f"{activity}{started}")
        left_out = {}                            # add up the cut hours for each task
        for s in ss.unscheduled:
            left_out[s.task_id] = left_out.get(s.task_id, 0) + s.hours
        for task_id, hours in left_out.items():
            st.warning(f"{badge(by_id[task_id].course)} Left out {hours:g} h of "
                       f"{by_id[task_id].title}: not enough time before "
                       "its deadline, and higher-priority work came first.")
        problems = check_schedule(ss.placed, ss.tasks, study_time())
        st.caption("Schedule check: " + ("all rules met ✓" if not problems else "; ".join(problems)))

# ---- 5. Progress and replanning --------------------------------------------
if page == "5. Progress":
    st.subheader("Check off your sessions")
    if not ss.sessions:
        st.info("Plan your sessions on the Plan page first.")
    else:
        LABELS = {"planned": "Not started", "missed": "Not started",
                  "in_progress": "In progress", "done": "Done"}
        STATUS = {"Not started": "planned", "In progress": "in_progress", "Done": "done"}
        by_id = {t.id: t for t in ss.tasks}

        def planned_for(s):                  # the day(s) the schedule put this session on
            days = sorted({p.day for p in ss.placed if p.task_id == s.task_id
                           and p.activity.startswith(s.activity)})
            return ", ".join(f"{d:%a %m/%d/%Y}" for d in days)

        order = sorted(range(len(ss.sessions)), key=lambda i: (
            by_id[ss.sessions[i].task_id].due_date or date.max, i))
        table = pd.DataFrame([{
            "task": f"{by_id[ss.sessions[i].task_id].course}: {by_id[ss.sessions[i].task_id].title}",
            "activity": ss.sessions[i].activity, "hours": ss.sessions[i].hours,
            "planned for": planned_for(ss.sessions[i]),
            "status": LABELS[ss.sessions[i].status]} for i in order])
        edited = st.data_editor(
            tint(table, [by_id[ss.sessions[i].task_id].course for i in order]),
            width="stretch", hide_index=True,
            disabled=["task", "activity", "hours", "planned for"],
            column_config={"status": st.column_config.SelectboxColumn(
                options=list(STATUS), required=True)})
        if st.button("Save progress", type="primary"):
            for i, (_, row) in zip(order, edited.iterrows()):
                ss.sessions[i].status = STATUS[row["status"]]
            for note in update_progress(ss.tasks, ss.sessions):
                st.write("• " + note)
            open_tasks = [t for t in ss.tasks if t.confirmed and not t.done and t.due_date]
            ss.placed, ss.unscheduled = schedule(open_tasks, ss.sessions, study_time(), today)
            st.success("Plan updated: finished sessions are off your schedule. "
                       "See the Plan page.")

    st.subheader("Something else changed?")
    message = st.text_area("Tell me what changed",
                           placeholder="e.g. Lab 3 moved to Friday, I did 2 hours of bio, busy Saturday")
    if st.button("Update my plan", type="primary") and message:
        with st.spinner("Updating..."):
            changes = parse_update(message, ss.tasks, today)
            for note in apply_changes(changes, ss.tasks, ss.sessions, ss.avail, today):
                st.write("• " + note)
            old = ss.placed
            open_tasks = [t for t in ss.tasks if not t.done and t.due_date]
            for t in open_tasks:                 # e.g. a new task added from the message
                if not any(s.task_id == t.id and s.status in ("planned", "in_progress")
                           for s in ss.sessions):
                    ss.sessions += plan_sessions(t)
            ss.placed, ss.unscheduled = schedule(open_tasks, ss.sessions, study_time(), today)
        diff = what_changed(old, ss.placed)
        st.success(f"Plan updated. {diff['unchanged_share']:.0%} of your plan stayed the same; "
                   "see the Plan page for the new schedule.")

# ---- Save: after every click, the logged-in student's plan is written to their file.
save_plan(ss.user, ss)