import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import config
from ..database import get_db
from ..models import Conversation, Message
from ..persona import SYSTEM_PROMPT, SESSION_DISCLOSURE
from ..schemas import ChatRequest, ChatResponse, MessageOut

router = APIRouter()


def _get_or_create_conversation(db: Session, session_id: str | None) -> Conversation:
    if session_id:
        convo = db.query(Conversation).filter(Conversation.id == session_id).first()
        if not convo:
            raise HTTPException(404, "Session not found")
        return convo
    # New session: create it and immediately record the AI-disclosure notice as
    # the first message, satisfying the "disclose at the start of each session" rule.
    convo = Conversation()
    db.add(convo)
    db.commit()
    db.refresh(convo)
    db.add(Message(conversation_id=convo.id, role="notice", content=SESSION_DISCLOSURE))
    db.commit()
    return convo


@router.post("", response_model=ChatResponse)
async def chat(payload: ChatRequest, db: Session = Depends(get_db)):
    """Send a message and get an AI reply. Pass session_id back on later calls to continue the conversation."""
    if not config.GEMINI_API_KEY:
        raise HTTPException(500, "GEMINI_API_KEY is not configured on the server")

    convo = _get_or_create_conversation(db, payload.session_id)

    user_msg = Message(conversation_id=convo.id, role="user", content=payload.message)
    db.add(user_msg)
    db.commit()

    history = (
        db.query(Message)
        .filter(Message.conversation_id == convo.id, Message.role.in_(["user", "assistant"]))
        .order_by(Message.created_at.asc())
        .all()
    )
    # Gemini's "contents" array uses role "model" instead of "assistant".
    gemini_contents = [
        {"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
        for m in history
    ]

    async with httpx.AsyncClient(timeout=60) as client:
        resp = await client.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent",
            params={"key": config.GEMINI_API_KEY},
            json={
                "contents": gemini_contents,
                "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                "generationConfig": {"maxOutputTokens": 1024},
            },
        )

    if resp.status_code != 200:
        raise HTTPException(502, f"Chat request failed: {resp.text}")

    data = resp.json()
    candidates = data.get("candidates", [])
    reply_text = ""
    if candidates:
        reply_text = "".join(part.get("text", "") for part in candidates[0].get("content", {}).get("parts", []))

    assistant_msg = Message(conversation_id=convo.id, role="assistant", content=reply_text)
    db.add(assistant_msg)
    db.commit()

    all_messages = (
        db.query(Message)
        .filter(Message.conversation_id == convo.id)
        .order_by(Message.created_at.asc())
        .all()
    )

    return ChatResponse(
        session_id=convo.id,
        reply=reply_text,
        messages=[MessageOut.model_validate(m) for m in all_messages],
    )


@router.get("/{session_id}", response_model=ChatResponse)
def get_conversation(session_id: str, db: Session = Depends(get_db)):
    convo = db.query(Conversation).filter(Conversation.id == session_id).first()
    if not convo:
        raise HTTPException(404, "Session not found")
    messages = (
        db.query(Message)
        .filter(Message.conversation_id == session_id)
        .order_by(Message.created_at.asc())
        .all()
    )
    last_reply = next((m.content for m in reversed(messages) if m.role == "assistant"), "")
    return ChatResponse(
        session_id=convo.id,
        reply=last_reply,
        messages=[MessageOut.model_validate(m) for m in messages],
    )


@router.delete("/{session_id}", status_code=204)
def delete_conversation(session_id: str, db: Session = Depends(get_db)):
    convo = db.query(Conversation).filter(Conversation.id == session_id).first()
    if not convo:
        raise HTTPException(404, "Session not found")
    db.query(Message).filter(Message.conversation_id == session_id).delete()
    db.delete(convo)
    db.commit()
    return None
