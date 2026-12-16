import asyncio
import json
import os
import socket
from pathlib import Path
from typing import Literal, Optional

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel

# Always load backend/.env regardless of which folder you run Python from
load_dotenv(Path(__file__).resolve().parent / ".env")

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
# Force IPv4 for Gemini API to avoid silent IPv6 hangs on Windows / Wi-Fi / Tailscale
_GEMINI_HOST = "generativelanguage.googleapis.com"
_ORIG_GETADDRINFO = socket.getaddrinfo


def _ipv4_for_gemini(host, port, family=0, type=0, proto=0, flags=0):
    if (
        isinstance(host, str)
        and host.rstrip(".").lower() == _GEMINI_HOST
        and family in (0, socket.AF_UNSPEC)
    ):
        family = socket.AF_INET
    return _ORIG_GETADDRINFO(host, port, family, type, proto, flags)


socket.getaddrinfo = _ipv4_for_gemini


class ExtractedIntent(BaseModel):
    transcript: str
    language: str
    intent: Literal[
        "search_food",
        "confirm_yes",
        "reject_no",
        "pick_option",
        "remove_item",
        "track_order",
        "clear_cart",
        "small_talk",
    ]
    food_keyword: str
    restaurant_keyword: str
    quantity: int
    option_index: int
    sort_preference: Literal["default", "top_rated", "famous", "fastest"]
    veg_only: bool


EXTRACTION_SYSTEM_PROMPT = """You are a fast multilingual keyword and intent extractor for Aura Dine, a voice food-ordering app in India.

Rules:
1. Transcribe the user's audio accurately into `transcript` (or echo the typed text).
2. Detect the user's language in `language` (e.g., "Tamil", "Tanglish", "English", "Malayalam", "Hindi").
3. Classify `intent` using the current app stage provided:
   - "confirm_yes": user says yes, ok, sure, sari, aama, add it, proceed, open it, confirm.
   - "reject_no": user says no, venda, cancel, next, show another, skip, different one.
   - "pick_option": user selects by number ("first one", "2nd", "rendavathu", "option 3") -> set `option_index` to 1, 2, or 3.
   - "track_order": user asks where their food/order is, delivery status, ETA, or rider location.
   - "remove_item": user asks to remove a dish from the cart.
   - "clear_cart": user asks to empty/clear/reset the cart.
   - "search_food": user asks for any food, dish, restaurant, top rated, famous, or fastest delivery.
   - "small_talk": greeting or unrelated chatter.
4. Always translate `food_keyword` and `restaurant_keyword` into clean, simple English keywords that work well in Swiggy search (e.g., "மசாலா தோசை" -> "masala dosa", "சரவண பவன்" -> "Saravana Bhavan"). Use "" if not mentioned.
5. Set `quantity` to the requested item count (default 1 if not specified). Set `option_index` to 0 unless the user picked a numbered option.
6. Set `sort_preference` to "top_rated", "famous", "fastest", or "default".
7. Set `veg_only` to true only if the user explicitly asks for vegetarian/veg food.
"""

VOICE_REPLY_SYSTEM_PROMPT = """You are Aura Dine's friendly voice narrator for elderly and everyday users.
Convert the given factual update into a warm, natural, spoken response in the requested target language.

Rules:
- Keep it short: 1 to 2 clear sentences max so it sounds great on text-to-speech.
- Do NOT use markdown, bullet points, asterisks, or emojis.
- Keep restaurant names, dish names, and rupee amounts accurate.
- For Tamil or Tanglish, use warm, polite everyday spoken Tamil (avoid overly formal literary Tamil).
"""

def _get_client() -> genai.Client:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is missing in backend/.env")
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=90_000),
    )

def _normalize_audio_mime(mime_type: Optional[str]) -> str:
    if not mime_type or mime_type in ("audio/m4a", "audio/x-m4a"):
        return "audio/mp4"
    return mime_type


def _extract_intent_sync(
    stage: str,
    context_hint: str,
    text: Optional[str] = None,
    audio_bytes: Optional[bytes] = None,
    audio_mime_type: Optional[str] = None,
) -> ExtractedIntent:
    client = _get_client()
    parts = [
        types.Part.from_text(
            text=f"Current app stage: {stage}\nContext: {context_hint}"
        )
    ]

    if audio_bytes is not None:
        parts.append(
            types.Part.from_bytes(
                data=audio_bytes,
                mime_type=_normalize_audio_mime(audio_mime_type),
            )
        )
        parts.append(
            types.Part.from_text(
                text="Extract the transcript, language, intent, and Swiggy search keywords from this audio."
            )
        )
    elif text:
        parts.append(types.Part.from_text(text=f"User text: {text}"))
    else:
        raise ValueError("Either text or audio_bytes is required.")

    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=[types.Content(role="user", parts=parts)],
        config=types.GenerateContentConfig(
            system_instruction=EXTRACTION_SYSTEM_PROMPT,
            response_mime_type="application/json",
            response_schema=ExtractedIntent,
            temperature=0.1,
            max_output_tokens=300,
        ),
    )

    if isinstance(response.parsed, ExtractedIntent):
        return response.parsed

    raw = (response.text or "{}").strip()
    return ExtractedIntent.model_validate(json.loads(raw))


async def extract_intent(
    stage: str,
    context_hint: str,
    text: Optional[str] = None,
    audio_bytes: Optional[bytes] = None,
    audio_mime_type: Optional[str] = None,
) -> ExtractedIntent:
    """Async wrapper around Gemini structured keyword extraction (no tool calling)."""
    return await asyncio.to_thread(
        _extract_intent_sync,
        stage,
        context_hint,
        text,
        audio_bytes,
        audio_mime_type,
    )


def _format_voice_reply_sync(english_facts: str, language: str) -> str:
    clean_lang = (language or "English").strip()
    if clean_lang.lower() == "english":
        return english_facts

    client = _get_client()
    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=f"Target language: {clean_lang}\nFactual update: {english_facts}",
        config=types.GenerateContentConfig(
            system_instruction=VOICE_REPLY_SYSTEM_PROMPT,
            temperature=0.3,
        ),
    )
    reply = (response.text or "").strip()
    return reply or english_facts


async def format_voice_reply(english_facts: str, language: str) -> str:
    """Translate/polish factual Swiggy updates into the user's spoken language."""
    try:
        return await asyncio.to_thread(
            _format_voice_reply_sync, english_facts, language
        )
    except Exception:
        return english_facts