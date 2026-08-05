"""
Adapter endpoint for the Jarvis frontend (Jarvis_6.html).

Jarvis's askJarvis() posts here with:
    { "content": [...Anthropic-style content blocks...],
      "model": "fast" | "balanced" | "smart" | "deep",
      "webSearch": bool }

and reads the response as a *plain text* stream (not JSON, not SSE) — the answer
text, optionally followed by:
    "\n---CITATIONS---\n" + JSON array of [{"title": ..., "url": ...}, ...]

That contract (and CITATION_MARKER) is defined client-side in Jarvis_6.html; this
route exists to produce exactly that shape, now backed by Google's Gemini API
instead of Claude, so it can run on Gemini's free tier.

Two details fall out of reading Jarvis_6.html closely:
  1. It never sends conversation history or a session id — each request is a single
     standalone turn (Jarvis keeps the visible thread client-side). So this endpoint
     is intentionally stateless and doesn't touch the database, unlike /api/chat.
  2. Its fetch() call never checks response.ok/status before reading the body, so an
     HTTP error status here would just render as a raw JSON blob in a chat bubble.
     To avoid that, this route always returns 200 and reports failures as part of
     the streamed text instead of raising HTTPException.

Why Gemini, and which models:
  Gemini's free tier (https://ai.google.dev/gemini-api/docs/pricing) gives genuinely
  free text input/output on Flash, Flash-Lite, Pro, and the 3.x Flash models — no
  credit card required. The one catch: free *Google Search grounding* (needed for
  Jarvis's webSearch toggle) is only available at $0 on the 2.5 Flash / Flash-Lite
  family; grounding on 2.5 Pro and the 3.x models costs money even though the base
  model itself is free. So when webSearch is on, this route pins the call to
  gemini-2.5-flash regardless of the requested tier, to guarantee the whole thing
  stays free. Get a free key (no card) at https://aistudio.google.com/apikey.
"""

import json
from typing import AsyncIterator

import httpx
from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from .. import config
from ..persona import SYSTEM_PROMPT
from ..schemas import AskRequest

router = APIRouter()

CITATION_MARKER = "\n---CITATIONS---\n"
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"

# Jarvis's 4 model-tier picker -> real Gemini models.
# https://ai.google.dev/gemini-api/docs/pricing
#
# All four are free of charge for text input/output on Gemini's free tier as of
# Aug 2026. "smart" and "deep" use stronger/newer models for better quality, at
# the cost of not getting free Search grounding (see FREE_GROUNDING_MODEL below).
MODEL_TIERS = {
    "fast":     {"model": "gemini-2.5-flash-lite", "max_tokens": 1024},
    "balanced": {"model": "gemini-2.5-flash",       "max_tokens": 2048},
    "smart":    {"model": "gemini-2.5-pro",         "max_tokens": 4096},
    "deep":     {"model": "gemini-3.6-flash",       "max_tokens": 8192},
}

# The only model(s) where Google Search grounding is actually included free on the
# free tier (shared 500 requests/day). Forcing this model when webSearch is on
# keeps the whole pipeline at $0 rather than silently incurring grounding charges.
FREE_GROUNDING_MODEL = "gemini-2.5-flash"

WEB_SEARCH_TOOL = {"google_search": {}}


def _content_blocks_to_gemini_parts(blocks: list[dict]) -> list[dict]:
    """Convert Jarvis's Anthropic-style content blocks (text/image/document) into
    Gemini's `parts` format."""
    parts = []
    for block in blocks:
        btype = block.get("type")
        if btype == "text":
            text = block.get("text", "")
            if text:
                parts.append({"text": text})
        elif btype == "image":
            source = block.get("source", {})
            if source.get("type") == "base64" and source.get("data"):
                parts.append({
                    "inline_data": {
                        "mime_type": source.get("media_type", "image/png"),
                        "data": source["data"],
                    }
                })
        elif btype == "document":
            source = block.get("source", {})
            if source.get("type") == "base64" and source.get("data"):
                # Gemini accepts PDFs directly as inline_data, same as images.
                parts.append({
                    "inline_data": {
                        "mime_type": source.get("media_type", "application/pdf"),
                        "data": source["data"],
                    }
                })
            elif source.get("type") == "text":
                # Plain-text attachment (e.g. a .txt file) — just inline it as text.
                parts.append({"text": source.get("data", "")})
    return parts


@router.post("")
async def ask(payload: AskRequest):
    tier = MODEL_TIERS.get(payload.model, MODEL_TIERS["balanced"])
    model_name = tier["model"]

    # Force the free-grounding model when web search is requested, regardless of
    # the tier the user picked, so this endpoint never incurs a paid grounding call.
    if payload.webSearch:
        model_name = FREE_GROUNDING_MODEL

    parts = _content_blocks_to_gemini_parts(payload.content)

    request_body = {
        "contents": [{"role": "user", "parts": parts}],
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "generationConfig": {"maxOutputTokens": tier["max_tokens"]},
    }
    if payload.webSearch:
        request_body["tools"] = [WEB_SEARCH_TOOL]

    url = f"{GEMINI_BASE_URL}/{model_name}:streamGenerateContent"

    async def stream() -> AsyncIterator[bytes]:
        if not config.GEMINI_API_KEY:
            yield (
                b"The backend is missing its GEMINI_API_KEY. Get a free key (no "
                b"credit card needed) at https://aistudio.google.com/apikey, then "
                b"set it in photo-gen-api/.env and restart the server."
            )
            return

        citations: list[dict] = []
        seen_urls: set[str] = set()

        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=10.0)) as client:
                async with client.stream(
                    "POST",
                    url,
                    params={"key": config.GEMINI_API_KEY, "alt": "sse"},
                    headers={"content-type": "application/json"},
                    json=request_body,
                ) as resp:
                    if resp.status_code != 200:
                        error_bytes = await resp.aread()
                        snippet = error_bytes.decode(errors="replace")[:300]
                        yield f"Sorry, the AI backend returned an error ({resp.status_code}): {snippet}".encode()
                        return

                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        raw = line[len("data:"):].strip()
                        if not raw:
                            continue
                        try:
                            event = json.loads(raw)
                        except json.JSONDecodeError:
                            continue

                        candidates = event.get("candidates") or []
                        if not candidates:
                            continue
                        candidate = candidates[0]

                        for part in candidate.get("content", {}).get("parts", []):
                            text = part.get("text", "")
                            if text:
                                yield text.encode("utf-8")

                        grounding = candidate.get("groundingMetadata") or {}
                        for chunk in grounding.get("groundingChunks", []):
                            web = chunk.get("web") or {}
                            url_ = web.get("uri")
                            if url_ and url_ not in seen_urls:
                                seen_urls.add(url_)
                                citations.append({"title": web.get("title") or url_, "url": url_})
        except httpx.RequestError as exc:
            yield f"Sorry, couldn't reach the AI backend ({exc}).".encode()
            return

        if citations:
            yield CITATION_MARKER.encode("utf-8")
            yield json.dumps(citations).encode("utf-8")

    return StreamingResponse(stream(), media_type="text/plain; charset=utf-8")
