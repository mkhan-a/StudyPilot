"""Simple user accounts and saved study plans: one JSON file per user. Plain code, no AI.

Passwords are never stored. Only a salted hash is kept (PBKDF2), so the file
can't be read back into the password.
"""
import hashlib
import json
import re
import secrets
from datetime import time
from pathlib import Path

from core.models import Availability, Session, Task

USERS_DIR = Path(__file__).resolve().parent.parent / "data" / "users"


def _file(username: str) -> Path:
    return USERS_DIR / f"{username.lower()}.json"


def _hash(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000).hex()


def create_account(username: str, password: str) -> str | None:
    """Make a new account. Returns an error message, or None if it worked."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,30}", username):
        return "Usernames are 3-30 letters, numbers, dots, dashes or underscores."
    if len(password) < 6:
        return "Use a password of at least 6 characters."
    if _file(username).exists():
        return "That username is taken."
    salt = secrets.token_hex(16)
    USERS_DIR.mkdir(parents=True, exist_ok=True)
    _file(username).write_text(json.dumps(
        {"password": {"salt": salt, "hash": _hash(password, salt)}, "plan": None}))
    return None


def check_login(username: str, password: str) -> bool:
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,30}", username) or not _file(username).exists():
        return False
    stored = json.loads(_file(username).read_text())["password"]
    return secrets.compare_digest(_hash(password, stored["salt"]), stored["hash"])


def change_password(username: str, current: str, new: str) -> str | None:
    """Replace the password after checking the current one. Returns an error message, or None."""
    if not check_login(username, current):
        return "Your current password is wrong."
    if len(new) < 6:
        return "Use a new password of at least 6 characters."
    data = json.loads(_file(username).read_text())
    salt = secrets.token_hex(16)                 # a fresh salt for the new password
    data["password"] = {"salt": salt, "hash": _hash(new, salt)}
    _file(username).write_text(json.dumps(data))
    return None


def delete_account(username: str) -> None:
    """Delete the account and its saved plan for good."""
    _file(username).unlink(missing_ok=True)


def save_plan(username: str, ss) -> None:
    """Write the student's tasks, sessions, schedule, free time and classes to their file."""
    data = json.loads(_file(username).read_text())
    data["plan"] = {
        "tasks": [t.model_dump(mode="json") for t in ss.tasks],
        "sessions": [s.model_dump(mode="json") for s in ss.sessions],
        "placed": [s.model_dump(mode="json") for s in ss.placed],
        "unscheduled": [s.model_dump(mode="json") for s in ss.unscheduled],
        "avail": ss.avail.model_dump(mode="json"),
        "classes": {name: {"days": c["days"],
                           "times": {d: {"start": x["start"].isoformat(), "end": x["end"].isoformat()}
                                     for d, x in c["times"].items()}}
                    for name, c in ss.classes.items()},
    }
    _file(username).write_text(json.dumps(data))


def load_plan(username: str, ss) -> None:
    """Put a saved plan back into the app's memory (st.session_state)."""
    plan = json.loads(_file(username).read_text())["plan"]
    if not plan:
        return                                   # new account: nothing saved yet
    ss.tasks = [Task.model_validate(t) for t in plan["tasks"]]
    ss.sessions = [Session.model_validate(s) for s in plan["sessions"]]
    ss.placed = [Session.model_validate(s) for s in plan["placed"]]
    ss.unscheduled = [Session.model_validate(s) for s in plan["unscheduled"]]
    ss.avail = Availability.model_validate(plan["avail"])
    ss.classes = {}
    for name, c in plan["classes"].items():
        # Plans saved before per-day times had one start and end for every day.
        times = c.get("times") or {d: {"start": c["start"], "end": c["end"]} for d in c["days"]}
        ss.classes[name] = {"days": c["days"],
                            "times": {d: {"start": time.fromisoformat(x["start"]),
                                          "end": time.fromisoformat(x["end"])}
                                      for d, x in times.items()}}
