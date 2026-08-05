from datetime import datetime
from typing import Optional, Literal

from pydantic import BaseModel, Field


class GenerateRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=1000, description="Text description of the image to generate")
    size: Literal["256x256", "512x512", "1024x1024"] = "1024x1024"
    n: int = Field(1, ge=1, le=4, description="Number of images to generate")


class ImageOut(BaseModel):
    id: str
    filename: str
    prompt: Optional[str]
    source: str
    width: Optional[int]
    height: Optional[int]
    created_at: datetime
    url: str  # relative URL to fetch the actual image file

    class Config:
        from_attributes = True


class ImageListOut(BaseModel):
    total: int
    items: list[ImageOut]


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=8000)
    session_id: Optional[str] = Field(None, description="Omit to start a new conversation")


class MessageOut(BaseModel):
    role: str
    content: str
    created_at: datetime

    class Config:
        from_attributes = True


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    messages: list[MessageOut]


class AskRequest(BaseModel):
    """Mirrors the Jarvis frontend's askJarvis() POST body exactly (see Jarvis_6.html,
    ASK_JARVIS_ENDPOINT). `content` is a list of Anthropic-style content blocks
    (text / image / document) forwarded straight through to the Messages API, so it's
    left as loosely-typed dicts rather than a strict sub-schema. `webSearch` keeps the
    frontend's camelCase spelling instead of snake_case since this schema exists only
    to match that one JSON contract."""

    content: list[dict] = Field(..., min_length=1, description="Anthropic-style content blocks")
    model: Literal["fast", "balanced", "smart", "deep"] = "balanced"
    webSearch: bool = False

