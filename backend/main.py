from fastapi import FastAPI
import inspect
import json
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel


from orchestrator import (
    confirm_and_place_order,
    get_live_order_tracking,
    handle_tracking_voice_query,
    handle_user_turn,
    reset_user_session,
)
from swiggy_mcp import SwiggyAuthError, SwiggyMCPError
app = FastAPI()

@app.get("/health")
def health():
    return {"status": "ok", "app": "Aura Dine"}
# ----------------------------------------------------------------------
# Request Models & Token Helper
# ----------------------------------------------------------------------

class TextTurnRequest(BaseModel):
    user_id: str
    text: str


class UserSessionRequest(BaseModel):
    user_id: str


async def _get_swiggy_token(user_id: str) -> str:
    """Resolve a user's Swiggy access token from auth_and_mcp or swiggy_sessions.json."""
    for fn_name in ("get_valid_access_token", "get_access_token", "get_user_token"):
        fn = getattr(auth_and_mcp, fn_name, None)
        if callable(fn):
            token = fn(user_id)
            if inspect.isawaitable(token):
                token = await token
            if isinstance(token, dict):
                token = token.get("access_token")
            if token:
                return str(token)

    session_file = Path(__file__).resolve().parent / "swiggy_sessions.json"
    if session_file.exists():
        data = json.loads(session_file.read_text(encoding="utf-8"))
        entry = data.get(user_id) if isinstance(data, dict) else None
        if isinstance(entry, dict):
            token = entry.get("access_token") or (entry.get("tokens") or {}).get(
                "access_token"
            )
            if token:
                return str(token)

    raise HTTPException(
        status_code=401,
        detail=f"No active Swiggy session for '{user_id}'. Please log in first.",
    )

async def _get_swiggy_token(user_id: str) -> str:
    """Read the user's Swiggy access token directly from swiggy_sessions.json."""
    session_file = Path(__file__).resolve().parent / "swiggy_sessions.json"
    if session_file.exists():
        data = json.loads(session_file.read_text(encoding="utf-8"))
        entry = data.get(user_id) if isinstance(data, dict) else None
        if isinstance(entry, dict):
            token = entry.get("access_token") or (entry.get("tokens") or {}).get(
                "access_token"
            )
            if token:
                return str(token)

    raise HTTPException(
        status_code=401,
        detail=f"No active Swiggy session for '{user_id}'. Please log in first.",
    )

def _raise_http_for_error(exc: Exception) -> None:
    if isinstance(exc, HTTPException):
        raise exc
    if isinstance(exc, SwiggyAuthError):
        raise HTTPException(status_code=401, detail=str(exc))
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, SwiggyMCPError):
        raise HTTPException(status_code=502, detail=str(exc))
    raise HTTPException(status_code=500, detail=f"Server error: {exc}")


# ----------------------------------------------------------------------
# Voice, Text, Checkout & Order Tracking Endpoints
# ----------------------------------------------------------------------

@app.post("/voice-turn")
async def voice_turn(
    user_id: str = Form(...),
    audio: UploadFile = File(...),
) -> Dict[str, Any]:
    try:
        token = await _get_swiggy_token(user_id)
        audio_bytes = await audio.read()
        if not audio_bytes:
            raise ValueError("Empty audio file received.")

        return await handle_user_turn(
            user_id=user_id,
            access_token=token,
            audio_bytes=audio_bytes,
            audio_mime_type=audio.content_type or "audio/mp4",
        )
    except Exception as exc:
        _raise_http_for_error(exc)


@app.post("/text-turn")
async def text_turn(payload: TextTurnRequest) -> Dict[str, Any]:
    try:
        token = await _get_swiggy_token(payload.user_id)
        return await handle_user_turn(
            user_id=payload.user_id,
            access_token=token,
            text=payload.text,
        )
    except Exception as exc:
        _raise_http_for_error(exc)


@app.post("/confirm-order")
async def confirm_order(payload: UserSessionRequest) -> Dict[str, Any]:
    try:
        token = await _get_swiggy_token(payload.user_id)
        return await confirm_and_place_order(
            user_id=payload.user_id,
            access_token=token,
        )
    except Exception as exc:
        _raise_http_for_error(exc)


@app.post("/reset-session")
async def reset_session(payload: UserSessionRequest) -> Dict[str, bool]:
    reset_user_session(payload.user_id)
    return {"ok": True}


@app.get("/order/track")
async def order_track(
    user_id: str,
    order_id: Optional[str] = None,
) -> Dict[str, Any]:
    try:
        token = await _get_swiggy_token(user_id)
        return await get_live_order_tracking(
            user_id=user_id,
            access_token=token,
            order_id=order_id,
        )
    except Exception as exc:
        _raise_http_for_error(exc)


@app.post("/order/track-voice")
async def order_track_voice(request: Request) -> Dict[str, Any]:
    """Handles both voice audio uploads (multipart) and quick-ask pills (JSON)."""
    try:
        content_type = request.headers.get("content-type", "")

        if "application/json" in content_type:
            body = await request.json()
            user_id = str(body.get("user_id", "")).strip()
            order_id = body.get("order_id")
            text = str(body.get("text", "")).strip()
            if not user_id or not text:
                raise ValueError("user_id and text are required.")

            token = await _get_swiggy_token(user_id)
            return await handle_tracking_voice_query(
                user_id=user_id,
                access_token=token,
                text=text,
                order_id=order_id,
            )

        form = await request.form()
        user_id = str(form.get("user_id", "")).strip()
        order_id_raw = form.get("order_id")
        order_id = str(order_id_raw) if order_id_raw else None
        audio_file = form.get("audio")

        if not user_id or audio_file is None:
            raise ValueError("user_id and audio are required.")

        audio_bytes = await audio_file.read()
        if not audio_bytes:
            raise ValueError("Empty audio recording received.")

        token = await _get_swiggy_token(user_id)
        return await handle_tracking_voice_query(
            user_id=user_id,
            access_token=token,
            audio_bytes=audio_bytes,
            audio_mime_type=getattr(audio_file, "content_type", None) or "audio/mp4",
            order_id=order_id,
        )
    except Exception as exc:
        _raise_http_for_error(exc)