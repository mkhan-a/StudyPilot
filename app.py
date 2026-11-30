"""StudyPilot: the screens. Run with:  streamlit run app.py"""
from datetime import date

import pandas as pd
import streamlit as st

from core.extract import extract_tasks, read_pdf
from core.models import WEEKDAYS, Availability, Task
from core.priority import factors, rank
from core.scheduler import check_schedule, find_conflicts, schedule
from core.sessions import explain_priority, plan_sessions
from core.updates import apply_changes, parse_update, what_changed

st.set_page_config(page_title="StudyPilot", page_icon="📚", layout="wide")

# ---- Memory: Streamlit reruns this whole file on every click, so we keep
# ---- everything the app must remember in st.session_state.
ss = st.session_state
ss.setdefault("tasks", [])
ss.setdefault("sessions", [])
ss.setdefault("placed", [])
ss.setdefault("unscheduled", [])
ss.setdefault("avail", Availability(weekly_hours={d: 2.0 for d in WEEKDAYS}))
ss.setdefault("syllabus_text", "")


def load_example():
    with open("data/samples/sample_syllabus.txt") as f:
        ss.syllabus_text = f.read()


st.title("📚 StudyPilot")
st.caption("Upload a syllabus, confirm your tasks, set your free time, get a study plan.")
today = st.sidebar.date_input("Today's date", date.today())   # change it to demo any day
st.sidebar.info("Uploaded text is sent to an AI service for processing. "
                "Don't upload anything with personal information.")

tab1, tab2, tab3, tab4, tab5 = st.tabs(
    ["1. Courses", "2. Tasks", "3. Free time", "4. Plan", "5. Progress"])

# ---- 1. Courses: syllabus in, tasks out ----------------------------------
with tab1:
    semester_start = st.date_input("First day of the semester", date(2026, 8, 24))
    course = st.text_input("Course name", "BIO 101")
    difficulty = st.slider("How hard is this course for you?", 1, 5, 3)
    class_day = st.selectbox("Which day does this class meet? (Used when the syllabus "
                             "gives only a week number.)", WEEKDAYS)
    upload = st.file_uploader("Upload the syllabus (PDF)", type="pdf")
    st.text_area("...or paste the syllabus text", key="syllabus_text", height=200)
    st.button("Try an example syllabus", on_click=load_example)
    if st.button("Extract tasks", type="primary"):
        text = read_pdf(upload) if upload else ss.syllabus_text
        if not text.strip():
            st.warning("Upload a PDF or paste some text first.")
        else:
            with st.spinner("Reading the syllabus..."):
                new = extract_tasks(course, text, semester_start, difficulty,
                                    WEEKDAYS.index(class_day))
            ss.tasks = [t for t in ss.tasks if t.course != course] + new
            st.success(f"Found {len(new)} graded items. Check them on the Tasks tab.")

# ---- 2. Tasks: the student reviews and edits everything ------------------
with tab2:
    if not ss.tasks:
        st.info("No tasks yet. Add a syllabus on the Courses tab.")
    else:
        st.write("Check every row, fix anything wrong, then press **Confirm tasks**. "
                 "Rows with flags need your attention.")
        table = pd.DataFrame([{
            "course": t.course, "title": t.title, "type": t.type, "due_date": t.due_date,
            "weight": t.weight, "est_hours": t.est_hours, "difficulty": t.difficulty,
            "flags": "; ".join(t.flags)} for t in ss.tasks])
        edited = st.data_editor(
            table, num_rows="dynamic", width="stretch",
            column_config={
                "due_date": st.column_config.DateColumn("Due date"),
                "weight": st.column_config.NumberColumn("Weight (%)", min_value=0, max_value=100),
                "est_hours": st.column_config.NumberColumn("Hours needed", min_value=0.5, step=0.5),
                "difficulty": st.column_config.NumberColumn("Difficulty", min_value=1, max_value=5),
                "flags": st.column_config.TextColumn("Flags", disabled=True)})
        if st.button("Confirm tasks", type="primary"):
            rows = edited.to_dict("records")
            missing = [r["title"] for r in rows if pd.isna(r["due_date"])]
            if missing:
                st.error("These tasks still need a due date: " + ", ".join(map(str, missing)))
            else:
                def value(r, key, default):        # rows you add by hand may have blanks
                    return default if pd.isna(r[key]) or r[key] == "" else r[key]

                ss.tasks = [Task(
                    id=f"t{i}", course=value(r, "course", "Other"), title=value(r, "title", "Task"),
                    type=value(r, "type", "other"), due_date=pd.Timestamp(r["due_date"]).date(),
                    weight=None if pd.isna(r["weight"]) else float(r["weight"]),
                    est_hours=float(value(r, "est_hours", 2)),
                    difficulty=int(value(r, "difficulty", 3)),
                    confirmed=True) for i, r in enumerate(rows)]
                ss.sessions, ss.placed = [], []
                st.success("Tasks confirmed.")

# ---- 3. Free time ----------------------------------------------------------
with tab3:
    st.write("How many hours can you study on each day of the week?")
    cols = st.columns(7)
    for col, day in zip(cols, WEEKDAYS):
        ss.avail.weekly_hours[day] = col.number_input(
            day, 0.0, 12.0, ss.avail.weekly_hours.get(day, 2.0), 0.5)
    ss.avail.daily_cap = st.number_input("Never more than this many hours in one day",
                                         0.5, 12.0, ss.avail.daily_cap, 0.5)

# ---- 4. Plan ----------------------------------------------------------------
with tab4:
    ready = [t for t in ss.tasks if t.confirmed and not t.done]
    if not ready:
        st.info("Confirm your tasks on the Tasks tab first.")
    else:
        st.subheader("Priorities")
        ranked = rank(ready, ss.avail, today)
        st.dataframe(pd.DataFrame([{
            "task": t.title, "course": t.course, "due": t.due_date,
            **{k: round(v, 2) for k, v in factors(t, ss.avail, today).items() if k != "at_risk"},
            "at risk": factors(t, ss.avail, today)["at_risk"]} for t in ranked]),
            width="stretch")
        if st.button("Explain the top 3"):
            for t in ranked[:3]:
                st.write(f"**{t.title}:** {explain_priority(t, factors(t, ss.avail, today))}")

        st.subheader("Step 1: Plan study sessions")
        for c in find_conflicts(ready, ss.avail, today):
            st.error(f"Not enough time before {c['by']:%a %b %d}: you need {c['needed']:g} h "
                     f"but have {c['free']:g} h free ({c['short']:g} h short). Add free time, "
                     "raise your daily limit, or lower some estimates. Otherwise the most "
                     "important work (by priority) is planned and the rest is left out.")
        if st.button("Break tasks into sessions"):
            with st.spinner("Planning sessions..."):
                ss.sessions = [s for t in ready for s in plan_sessions(t)]
        if ss.sessions:
            st.write("Edit any session before scheduling:")
            sess = pd.DataFrame([{"task_id": s.task_id, "activity": s.activity,
                                  "hours": s.hours} for s in ss.sessions])
            sess = st.data_editor(sess, width="stretch",
                                  column_config={"task_id": st.column_config.TextColumn(disabled=True)})

            st.subheader("Step 2: Schedule")
            if st.button("Make my schedule", type="primary"):
                for s, (_, row) in zip(ss.sessions, sess.iterrows()):
                    s.activity, s.hours = row["activity"], float(row["hours"])
                ss.placed, ss.unscheduled = schedule(ready, ss.sessions, ss.avail, today)

    if ss.placed:
        names = {t.id: t.title for t in ss.tasks}
        for day, group in pd.DataFrame([s.model_dump() for s in ss.placed]).groupby("day"):
            with st.container(border=True):
                st.markdown(f"**{day:%A, %b %d}**")
                for _, s in group.iterrows():
                    st.write(f"{s['hours']:g} h — {names[s['task_id']]}: {s['activity']}")
        left_out = {}                            # add up the cut hours for each task
        for s in ss.unscheduled:
            left_out[s.task_id] = left_out.get(s.task_id, 0) + s.hours
        for task_id, hours in left_out.items():
            st.warning(f"Left out {hours:g} h of {names[task_id]}: not enough time before "
                       "its deadline, and higher-priority work came first.")
        problems = check_schedule(ss.placed, ss.tasks, ss.avail)
        st.caption("Schedule check: " + ("all rules met ✓" if not problems else "; ".join(problems)))

# ---- 5. Progress and replanning --------------------------------------------
with tab5:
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
                if not any(s.task_id == t.id and s.status == "planned" for s in ss.sessions):
                    ss.sessions += plan_sessions(t)
            ss.placed, ss.unscheduled = schedule(open_tasks, ss.sessions, ss.avail, today)
        diff = what_changed(old, ss.placed)
        st.success(f"Plan updated. {diff['unchanged_share']:.0%} of your plan stayed the same; "
                   "see the Plan tab for the new schedule.")