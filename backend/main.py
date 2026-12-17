import base64
import hashlib
import json
import os
import secrets
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

from orchestrator import (  # noqa: E402
    confirm_and_place_order,
    get_live_order_tracking,
    handle_tracking_voice_query,
    handle_user_turn,
    reset_user_session,
)
from swiggy_mcp import SwiggyAuthError, SwiggyMCPError  # noqa: E402

# ----------------------------------------------------------------------
# App & Config
# ----------------------------------------------------------------------

app = FastAPI(title="Aura Dine Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

SWIGGY_OAUTH_BASE = "https://mcp.swiggy.com"
# http://localhost/callback is on Swiggy MCP's built-in redirect allowlist
SWIGGY_REDIRECT_URI = os.getenv("SWIGGY_REDIRECT_URI", "http://localhost/callback")

SESSIONS_FILE = BASE_DIR / "swiggy_sessions.json"
OAUTH_CLIENT_FILE = BASE_DIR / "swiggy_oauth_client.json"

# Pending PKCE flows: { state: { user_id, code_verifier, client_id, redirect_uri, created_at } }
PENDING_OAUTH_STATES: Dict[str, Dict[str, Any]] = {}


# ----------------------------------------------------------------------
# Request Schemas
# ----------------------------------------------------------------------

class TextTurnRequest(BaseModel):
    user_id: str
    text: str


class UserSessionRequest(BaseModel):
    user_id: str


# ----------------------------------------------------------------------
# Session Storage & OAuth 2.1 + PKCE Helpers
# ----------------------------------------------------------------------

def _load_sessions() -> Dict[str, Any]:
    if not SESSIONS_FILE.exists():
        return {}
    try:
        data = json.loads(SESSIONS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_sessions(data: Dict[str, Any]) -> None:
    SESSIONS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _make_pkce_pair() -> Tuple[str, str]:
    verifier = (
        base64.urlsafe_b64encode(secrets.token_bytes(32))
        .rstrip(b"=")
        .decode("ascii")
    )
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


async def _get_or_register_client_id(redirect_uri: str) -> str:
    """Reuse cached DCR client_id or dynamically register with Swiggy MCP."""
    if OAUTH_CLIENT_FILE.exists():
        try:
            cached = json.loads(OAUTH_CLIENT_FILE.read_text(encoding="utf-8"))
            if cached.get("redirect_uri") == redirect_uri and cached.get("client_id"):
                return str(cached["client_id"])
        except Exception:
            pass

    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(
            f"{SWIGGY_OAUTH_BASE}/auth/register",
            json={
                "client_name": "Aura Dine",
                "redirect_uris": [redirect_uri],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            },
        )
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=502,
                detail=f"Swiggy OAuth client registration failed ({resp.status_code}): {resp.text}",
            )
        reg_data = resp.json()
        client_id = reg_data.get("client_id")
        if not client_id:
            raise HTTPException(
                status_code=502,
                detail=f"Swiggy DCR response missing client_id: {reg_data}",
            )

    OAUTH_CLIENT_FILE.write_text(
        json.dumps({"client_id": client_id, "redirect_uri": redirect_uri}, indent=2),
        encoding="utf-8",
    )
    return str(client_id)


async def _refresh_swiggy_token(user_id: str, entry: Dict[str, Any]) -> Optional[str]:
    """Refresh an expired Swiggy access token using the stored refresh_token."""
    refresh_token = entry.get("refresh_token") or (entry.get("tokens") or {}).get(
        "refresh_token"
    )
    if not refresh_token:
        return None

    payload: Dict[str, Any] = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
    }
    if entry.get("client_id"):
        payload["client_id"] = entry["client_id"]

    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(
            f"{SWIGGY_OAUTH_BASE}/auth/token",
            json=payload,
            headers={"Content-Type": "application/json"},
        )
        if resp.status_code >= 400:
            return None
        token_data = resp.json()

    new_access = token_data.get("access_token")
    if not new_access:
        return None

    expires_in = int(token_data.get("expires_in", 2592000))
    sessions = _load_sessions()
    sessions[user_id] = {
        "access_token": new_access,
        "refresh_token": token_data.get("refresh_token", refresh_token),
        "token_type": token_data.get("token_type", "Bearer"),
        "expires_at": int(time.time()) + expires_in,
        "client_id": entry.get("client_id"),
    }
    _save_sessions(sessions)
    return str(new_access)


async def _get_swiggy_token(user_id: str, force_refresh: bool = False) -> str:
    """Resolve a user's Swiggy access token, refreshing proactively near expiry."""
    sessions = _load_sessions()
    entry = sessions.get(user_id)
    if not isinstance(entry, dict):
        raise HTTPException(
            status_code=401,
            detail=f"No active Swiggy session for '{user_id}'. Please log in first.",
        )

    token = entry.get("access_token") or (entry.get("tokens") or {}).get("access_token")
    expires_at = entry.get("expires_at")
    expiring_soon = isinstance(expires_at, (int, float)) and (
        expires_at - time.time() <= 60
    )

    if force_refresh or expiring_soon or not token:
        refreshed = await _refresh_swiggy_token(user_id, entry)
        if refreshed:
            return refreshed
        if force_refresh or not token:
            raise HTTPException(
                status_code=401,
                detail=f"Swiggy session expired for '{user_id}'. Please log in again.",
            )

    return str(token)


async def _call_with_refresh_retry(
    user_id: str, fn: Callable[[str], Awaitable[Dict[str, Any]]]
) -> Dict[str, Any]:
    """Run a safe Swiggy action; on 401 try one token refresh before failing."""
    token = await _get_swiggy_token(user_id)
    try:
        return await fn(token)
    except SwiggyAuthError:
        refreshed_token = await _get_swiggy_token(user_id, force_refresh=True)
        return await fn(refreshed_token)


async def _exchange_auth_code(
    code: str,
    state: Optional[str] = None,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    pending = PENDING_OAUTH_STATES.pop(state, None) if state else None

    # Fallback: match latest pending flow for this user_id if state wasn't passed back
    if not pending and user_id:
        for st_key, info in list(PENDING_OAUTH_STATES.items()):
            if info.get("user_id") == user_id:
                pending = PENDING_OAUTH_STATES.pop(st_key)
                break

    if not pending:
        raise HTTPException(
            status_code=400,
            detail="OAuth login state expired or not found. Please start login again.",
        )

    payload = {
        "grant_type": "authorization_code",
        "code": code,
        "code_verifier": pending["code_verifier"],
        "redirect_uri": pending["redirect_uri"],
        "client_id": pending["client_id"],
    }

    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(
            f"{SWIGGY_OAUTH_BASE}/auth/token",
            json=payload,
            headers={"Content-Type": "application/json"},
        )
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=502,
                detail=f"Swiggy token exchange failed ({resp.status_code}): {resp.text}",
            )
        token_data = resp.json()

    access_token = token_data.get("access_token")
    if not access_token:
        raise HTTPException(
            status_code=502,
            detail=f"Swiggy token response missing access_token: {token_data}",
        )

    expires_in = int(token_data.get("expires_in", 432000))
    resolved_user = str(user_id or pending["user_id"])

    sessions = _load_sessions()
    sessions[resolved_user] = {
        "access_token": access_token,
        "refresh_token": token_data.get("refresh_token"),
        "token_type": token_data.get("token_type", "Bearer"),
        "expires_at": int(time.time()) + expires_in,
        "client_id": pending["client_id"],
    }
    _save_sessions(sessions)

    return {"authenticated": True, "ok": True, "user_id": resolved_user}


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
# Health & Swiggy OAuth Endpoints
# ----------------------------------------------------------------------

@app.get("/health")
async def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/auth/status")
async def auth_status(user_id: str) -> Dict[str, Any]:
    sessions = _load_sessions()
    entry = sessions.get(user_id)
    has_token = isinstance(entry, dict) and bool(
        entry.get("access_token") or (entry.get("tokens") or {}).get("access_token")
    )
    return {"authenticated": has_token, "user_id": user_id}


@app.post("/auth/start")
async def auth_start(request: Request) -> Dict[str, Any]:
    body: Dict[str, Any] = {}
    try:
        body = await request.json()
    except Exception:
        body = {}

    user_id = str(
        body.get("user_id") or request.query_params.get("user_id") or "madhuravel"
    ).strip()
    redirect_uri = str(body.get("redirect_uri") or SWIGGY_REDIRECT_URI).strip()

    client_id = await _get_or_register_client_id(redirect_uri)
    code_verifier, code_challenge = _make_pkce_pair()
    state = secrets.token_urlsafe(24)

    # Prune stale pending flows older than 10 minutes
    now = time.time()
    for old_state in [
        k for k, v in PENDING_OAUTH_STATES.items() if now - v.get("created_at", 0) > 600
    ]:
        PENDING_OAUTH_STATES.pop(old_state, None)

    PENDING_OAUTH_STATES[state] = {
        "user_id": user_id,
        "code_verifier": code_verifier,
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "created_at": now,
    }

    params = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "state": state,
            "scope": "mcp:tools",
        }
    )
    auth_url = f"{SWIGGY_OAUTH_BASE}/auth/authorize?{params}"

    return {
        "auth_url": auth_url,
        "authorize_url": auth_url,
        "url": auth_url,
        "state": state,
        "redirect_uri": redirect_uri,
        "user_id": user_id,
    }


async def _handle_callback_post(request: Request) -> Dict[str, Any]:
    body: Dict[str, Any] = {}
    try:
        body = await request.json()
    except Exception:
        body = {}

    user_id = body.get("user_id") or request.query_params.get("user_id")
    code = body.get("code") or request.query_params.get("code")
    state = body.get("state") or request.query_params.get("state")

    raw_url = body.get("callback_url") or body.get("url")
    if raw_url and not code:
        parsed_qs = parse_qs(urlparse(str(raw_url)).query)
        code = (parsed_qs.get("code") or [None])[0]
        state = state or (parsed_qs.get("state") or [None])[0]

    if not code:
        raise HTTPException(status_code=400, detail="Missing authorization code.")

    return await _exchange_auth_code(
        code=str(code),
        state=str(state) if state else None,
        user_id=str(user_id) if user_id else None,
    )


@app.post("/auth/callback")
@app.post("/auth/complete")
@app.post("/auth/exchange")
async def auth_callback_post(request: Request) -> Dict[str, Any]:
    return await _handle_callback_post(request)


@app.get("/callback")
async def auth_callback_get(
    code: str,
    state: Optional[str] = None,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    return await _exchange_auth_code(code=code, state=state, user_id=user_id)


@app.post("/auth/logout")
async def auth_logout(payload: UserSessionRequest) -> Dict[str, bool]:
    sessions = _load_sessions()
    sessions.pop(payload.user_id, None)
    _save_sessions(sessions)
    reset_user_session(payload.user_id)
    return {"ok": True}


# ----------------------------------------------------------------------
# Voice, Text, Checkout & Order Tracking Endpoints
# ----------------------------------------------------------------------

@app.post("/voice-turn")
async def voice_turn(
    user_id: str = Form(...),
    audio: UploadFile = File(...),
) -> Dict[str, Any]:
    try:
        audio_bytes = await audio.read()
        if not audio_bytes:
            raise ValueError("Empty audio file received.")

        mime_type = audio.content_type or "audio/mp4"
        return await _call_with_refresh_retry(
            user_id,
            lambda token: handle_user_turn(
                user_id=user_id,
                access_token=token,
                audio_bytes=audio_bytes,
                audio_mime_type=mime_type,
            ),
        )
    except Exception as exc:
        _raise_http_for_error(exc)


@app.post("/text-turn")
async def text_turn(payload: TextTurnRequest) -> Dict[str, Any]:
    try:
        return await _call_with_refresh_retry(
            payload.user_id,
            lambda token: handle_user_turn(
                user_id=payload.user_id,
                access_token=token,
                text=payload.text,
            ),
        )
    except Exception as exc:
        _raise_http_for_error(exc)


@app.post("/confirm-order")
async def confirm_order(payload: UserSessionRequest) -> Dict[str, Any]:
    """Explicit human-tap COD checkout. Never auto-retried."""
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
        return await _call_with_refresh_retry(
            user_id,
            lambda token: get_live_order_tracking(
                user_id=user_id,
                access_token=token,
                order_id=order_id,
            ),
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

            return await _call_with_refresh_retry(
                user_id,
                lambda token: handle_tracking_voice_query(
                    user_id=user_id,
                    access_token=token,
                    text=text,
                    order_id=order_id,
                ),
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

        mime_type = getattr(audio_file, "content_type", None) or "audio/mp4"
        return await _call_with_refresh_retry(
            user_id,
            lambda token: handle_tracking_voice_query(
                user_id=user_id,
                access_token=token,
                audio_bytes=audio_bytes,
                audio_mime_type=mime_type,
                order_id=order_id,
            ),
        )
    except Exception as exc:
        _raise_http_for_error(exc)