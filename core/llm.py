"""The ONLY file that talks to the AI. Every AI step in the app goes through here."""
import json
import os
import time

from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError

load_dotenv()                                   # reads ANTHROPIC_API_KEY from .env
MODEL = os.getenv("STUDYPILOT_MODEL", "claude-haiku-5-5")
LOG: list[dict] = []                            # one row per call, for cost and speed results

_client = None


def _get_client():
    global _client
    if _client is None:
        import anthropic
        key = os.getenv("ANTHROPIC_API_KEY")    # from .env on your computer
        if not key:
            import streamlit as st              # from Secrets when deployed
            key = st.secrets["ANTHROPIC_API_KEY"]
        _client = anthropic.Anthropic(api_key=key)
    return _client


def ask(system: str, user: str, max_tokens: int = 8000) -> str:
    """Send one message to the model and return its text reply."""
    start = time.time()
    response = _get_client().messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    text = "".join(block.text for block in response.content if block.type == "text")
    LOG.append({"model": MODEL,
                "input_tokens": response.usage.input_tokens,
                "output_tokens": response.usage.output_tokens,
                "seconds": round(time.time() - start, 2)})
    return text


def find_json(text: str) -> str:
    """Cut the JSON object out of a reply, in case the model added words around it."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("No JSON object in the reply")
    return text[start:end + 1]


def ask_json(system: str, user: str, shape: type[BaseModel], retries: int = 2) -> BaseModel:
    """Ask for JSON that fits `shape`. If the reply doesn't fit, tell the model and retry."""
    system = (system + "\n\nReply with ONLY one JSON object that matches this JSON schema. "
              "No other text.\n" + json.dumps(shape.model_json_schema()))
    message = user
    for _ in range(retries + 1):
        reply = ask(system, message)
        try:
            return shape.model_validate_json(find_json(reply))
        except (ValidationError, ValueError) as error:
            message = (user + "\n\nYour last reply did not match the schema. "
                       f"The problem was: {error}\nTry again with valid JSON only.")
    raise ValueError("The AI did not return valid JSON after several tries")