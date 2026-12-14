"""Ideas card and the ask box (agent/assistant.py): suggestions, accepting one, and asking a question."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import assistant, refresh
from ..config import load

router = APIRouter()


@router.get("/api/suggestions")
def suggestions(force: bool = False):
    """Ideas card. Always the local model (Basalt); if it's off, the last ideas stay up."""
    try:
        return assistant.suggestions(refresh.live_snapshot(), load(), force=force)
    except Exception as e:
        raise HTTPException(502, str(e)[:300])


@router.post("/api/action")
def action(a: dict):
    """Accept one suggestion (same allowed actions as the ask box)."""
    try:
        return {"done": assistant.apply(a)}
    except Exception as e:
        raise HTTPException(400, str(e))


class AskIn(BaseModel):
    question: str
    history: list[dict] = []


@router.post("/api/ask")
def ask(a: AskIn):
    """Ask the local model about your dashboard; it can also add, complete or reschedule your own tasks."""
    if not a.question.strip():
        raise HTTPException(400, "empty question")
    try:
        return assistant.ask(a.question, refresh.live_snapshot(), a.history, load())
    except Exception as e:
        raise HTTPException(502, str(e)[:300])
