"""Google OAuth for one person on one machine (LIVING-002B, ADR-072).

    UI "Connect" ─► begin() ─► Google consent ─► 127.0.0.1 callback ─► complete()
                                                                        │
                                              refresh token ─► .env.local only

A Desktop-app OAuth client the Owner creates in their own Google Cloud
project. Authorization code + PKCE (S256) + a one-time `state`; the redirect
is loopback, so nothing is exposed beyond this machine.

Scope is `drive.file` only: Sai can open exactly the files the person picks in
Google Picker, nothing else in their Drive.

Only the refresh token is persisted, in `.env.local` beside the model keys.
The access token lives in memory. Neither is ever logged or returned, except
the short-lived access token the Picker itself needs (see `picker_session`).
"""

from __future__ import annotations

import base64
import hashlib
import secrets as pysecrets
import threading
import time
from typing import Any, Callable, Optional
from urllib.parse import urlencode

import httpx

from sai.models.secrets import get_api_key, redact, remove_env_local, upsert_env_local

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
SCOPE = "https://www.googleapis.com/auth/drive.file"

CLIENT_ID_ENV = "GOOGLE_DRIVE_CLIENT_ID"
CLIENT_SECRET_ENV = "GOOGLE_DRIVE_CLIENT_SECRET"
REFRESH_TOKEN_ENV = "GOOGLE_DRIVE_REFRESH_TOKEN"
# Google Picker needs a browser API key and the Cloud project number.
API_KEY_ENV = "GOOGLE_DRIVE_API_KEY"
APP_ID_ENV = "GOOGLE_DRIVE_APP_ID"

STATE_TTL_S = 600
# Refresh a minute early so a token never expires mid-request.
_EXPIRY_MARGIN_S = 60


class DriveError(RuntimeError):
    """Every Drive connector failure: a stable `code` and a hint a person can act on."""

    def __init__(self, code: str, message: str, *, hint: str = "", status: int = 400) -> None:
        super().__init__(redact(message))
        self.code = code
        self.hint = hint
        self.status = status

    def to_dict(self) -> dict[str, Any]:
        return {"ok": False, "error": self.code, "message": str(self), "hint": self.hint}


def _pkce_pair() -> tuple[str, str]:
    verifier = pysecrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


class DriveOAuth:
    """Connect, keep an access token fresh, disconnect. Thread-safe: the
    runtime serves each request on its own thread."""

    def __init__(
        self,
        *,
        transport: Optional[httpx.BaseTransport] = None,
        clock: Callable[[], float] = time.time,
        timeout: float = 20.0,
    ) -> None:
        self._transport = transport
        self._clock = clock
        self._timeout = timeout
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[str, str, float]] = {}  # state -> (verifier, redirect_uri, expires)
        self._access: Optional[tuple[str, float]] = None

    # -- status -------------------------------------------------------------

    def configured(self) -> bool:
        return bool(get_api_key(CLIENT_ID_ENV) and get_api_key(CLIENT_SECRET_ENV))

    def connected(self) -> bool:
        return get_api_key(REFRESH_TOKEN_ENV) is not None

    def picker_configured(self) -> bool:
        return bool(get_api_key(API_KEY_ENV) and get_api_key(APP_ID_ENV))

    def status(self) -> dict[str, Any]:
        """Booleans only — never a value."""
        return {
            "configured": self.configured(),
            "picker_configured": self.picker_configured(),
            "connected": self.connected(),
            "scope": SCOPE,
        }

    # -- connect ------------------------------------------------------------

    def begin(self, redirect_uri: str) -> str:
        if not self.configured():
            raise DriveError(
                "not_configured",
                "no Google OAuth client is set",
                hint=f"create a Desktop OAuth client, then set {CLIENT_ID_ENV} and {CLIENT_SECRET_ENV} in .env.local",
            )
        verifier, challenge = _pkce_pair()
        state = pysecrets.token_urlsafe(24)
        now = self._clock()
        with self._lock:
            self._pending = {s: v for s, v in self._pending.items() if v[2] > now}
            self._pending[state] = (verifier, redirect_uri, now + STATE_TTL_S)
        return AUTH_URL + "?" + urlencode(
            {
                "client_id": get_api_key(CLIENT_ID_ENV),
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": SCOPE,
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                # offline + consent: Google returns a refresh token every time.
                "access_type": "offline",
                "prompt": "consent",
            }
        )

    def complete(self, state: str, code: str) -> None:
        with self._lock:
            pending = self._pending.pop(state or "", None)
        if pending is None or pending[2] <= self._clock():
            raise DriveError("bad_state", "this sign-in link is unknown or expired", hint="press Connect again")
        verifier, redirect_uri, _ = pending
        data = self._token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": verifier,
                "redirect_uri": redirect_uri,
            }
        )
        refresh = str(data.get("refresh_token") or "")
        if not refresh:
            raise DriveError("no_refresh_token", "Google returned no refresh token", hint="press Connect again")
        granted = str(data.get("scope") or "").split()
        if granted and SCOPE not in granted:
            raise DriveError("scope_denied", "Google did not grant drive.file", hint="allow file access on the consent screen")
        upsert_env_local(REFRESH_TOKEN_ENV, refresh)
        self._remember(data)

    # -- use ----------------------------------------------------------------

    def access_token(self) -> str:
        with self._lock:
            if self._access and self._access[1] > self._clock():
                return self._access[0]
        refresh = get_api_key(REFRESH_TOKEN_ENV)
        if not refresh:
            raise DriveError("not_connected", "Google Drive is not connected", hint="connect it in Settings", status=409)
        try:
            data = self._token({"grant_type": "refresh_token", "refresh_token": refresh})
        except DriveError as exc:
            if exc.code == "invalid_grant":
                # Revoked at Google's side: the local token is dead, so stop claiming "connected".
                remove_env_local(REFRESH_TOKEN_ENV)
                raise DriveError("not_connected", "Google revoked this connection", hint="connect it again in Settings", status=409) from exc
            raise
        return self._remember(data)

    def picker_session(self) -> dict[str, str]:
        """What the browser-side Google Picker needs. The access token is
        short-lived and drive.file-scoped; the refresh token never leaves."""
        if not self.picker_configured():
            raise DriveError(
                "picker_not_configured",
                "Google Picker is not set up",
                hint=f"set {API_KEY_ENV} and {APP_ID_ENV} (the project number) in .env.local",
            )
        return {
            "oauth_token": self.access_token(),
            "developer_key": str(get_api_key(API_KEY_ENV)),
            "app_id": str(get_api_key(APP_ID_ENV)),
        }

    def disconnect(self) -> dict[str, Any]:
        """Revoke at Google, then forget locally — the local delete happens even
        when the revoke call fails, and the answer says which happened."""
        refresh = get_api_key(REFRESH_TOKEN_ENV)
        revoked = False
        if refresh:
            try:
                with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                    revoked = client.post(REVOKE_URL, data={"token": refresh}).status_code == 200
            except httpx.HTTPError:
                revoked = False
            remove_env_local(REFRESH_TOKEN_ENV)
        with self._lock:
            self._access = None
        return {
            "revoked": revoked,
            "removed_locally": bool(refresh),
            "hint": "" if revoked or not refresh else "also remove Sai at https://myaccount.google.com/permissions",
        }

    # -- internals ----------------------------------------------------------

    def _token(self, form: dict[str, str]) -> dict[str, Any]:
        body = {
            **form,
            "client_id": str(get_api_key(CLIENT_ID_ENV) or ""),
            "client_secret": str(get_api_key(CLIENT_SECRET_ENV) or ""),
        }
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                response = client.post(TOKEN_URL, data=body)
        except httpx.HTTPError as exc:
            raise DriveError("transport", f"Google token request failed: {exc}", hint="check the network", status=502) from exc
        try:
            data = response.json()
        except ValueError:
            data = {}
        if response.status_code != 200 or not isinstance(data, dict) or not data.get("access_token"):
            code = str(data.get("error") or "token_failed") if isinstance(data, dict) else "token_failed"
            raise DriveError(code, f"Google refused the token request ({response.status_code}: {code})", status=502)
        return data

    def _remember(self, data: dict[str, Any]) -> str:
        token = str(data["access_token"])
        ttl = float(data.get("expires_in") or 3600)
        with self._lock:
            self._access = (token, self._clock() + max(0.0, ttl - _EXPIRY_MARGIN_S))
        return token
