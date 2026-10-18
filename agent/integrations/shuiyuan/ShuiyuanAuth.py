"""Process-local Discourse authorization, verification and credential persistence."""
from __future__ import annotations

from agent.UserMessages import LocalizedText, messageDescriptor

from collections.abc import Callable
from dataclasses import dataclass, replace
import secrets
import threading
import time
from typing import Any
from urllib.parse import urlsplit

from agent.integrations.shuiyuan.ApiKeyFlow import (
    ApiKeyFlowError, ApiKeyRequest, completeRequest, prepareRequest,
)
from agent.integrations.shuiyuan.ShuiyuanClient import ShuiyuanApiError, ShuiyuanClient
from agent.integrations.shuiyuan.ShuiyuanConfig import (
    ShuiyuanConfig, loadShuiyuanConfig, saveShuiyuanConfig,
)


class ShuiyuanAuthError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass
class PendingAuthorization:
    request: ApiKeyRequest
    site_url: str
    expires_at: float
    busy: bool = False
    expiry_timer: threading.Timer | None = None


class ShuiyuanAuth:
    """Never exposes private keys or decrypted credentials through HTTP results."""

    def __init__(self, on_saved: Callable[[], Any] | None = None) -> None:
        self._on_saved = on_saved
        self._lock = threading.RLock()
        self._pending: dict[str, PendingAuthorization] = {}
        self._verified: tuple[tuple[str, str, str], bool] | None = None

    @staticmethod
    def _fingerprint(config: ShuiyuanConfig) -> tuple[str, str, str]:
        return config.site_url, config.api_key, config.client_id

    @staticmethod
    def _verify(config: ShuiyuanConfig) -> None:
        try:
            username = ShuiyuanClient(config).getCurrentUsername()
        except (ValueError, TypeError, AttributeError):
            raise ShuiyuanAuthError(LocalizedText('errors.auth.verifyFailed', "Couldn't verify sign-in. Try again."), 503) from None
        if not username:
            raise ShuiyuanAuthError(LocalizedText('errors.auth.verifyFailed', "Couldn't verify the signed-in account."))

    def begin(self) -> dict[str, Any]:
        config = loadShuiyuanConfig()
        site = config.site_url.rstrip("/")
        try:
            url = urlsplit(site)
            valid = url.scheme == "https" and bool(url.hostname) and not url.username and not url.password and not url.query and not url.fragment
            url.port  # Reject malformed ports before creating a pending request.
        except ValueError:
            valid = False
        if not valid:
            raise ShuiyuanAuthError(LocalizedText('errors.auth.invalidSite', "Invalid Shuiyuan site URL."))
        request = prepareRequest("SJTUClaw", site, scopes=["read", "write"])
        with self._lock:
            now = time.monotonic()
            for key, value in list(self._pending.items()):
                if value.expires_at <= now:
                    self.cancel(key)
            if len(self._pending) >= 16:
                raise ShuiyuanAuthError(LocalizedText('errors.auth.tooMany', "Too many sign-in attempts. Try again later."), 429)
            request_id = secrets.token_urlsafe(32)
            timer = threading.Timer(600, self.cancel, args=(request_id,))
            timer.daemon = True
            self._pending[request_id] = PendingAuthorization(request, site, now + 600, expiry_timer=timer)
            timer.start()
        return {"site": "shuiyuan", "request_id": request_id, "auth_url": request.auth_url, "expires_in": 600}

    def _pendingRequest(self, request_id: str) -> PendingAuthorization:
        pending = self._pending.get(request_id)
        if pending is None or pending.expires_at <= time.monotonic():
            self.cancel(request_id)
            raise ShuiyuanAuthError(LocalizedText('errors.auth.expired', "Sign-in expired. Start again."), 410)
        return pending

    def cancel(self, request_id: str) -> dict[str, bool]:
        with self._lock:
            pending = self._pending.pop(request_id, None)
            if pending is not None and pending.expiry_timer is not None:
                pending.expiry_timer.cancel()
        return {"cancelled": True}

    def complete(self, request_id: str, encrypted_payload: str) -> dict[str, bool]:
        if not encrypted_payload.strip() or len(encrypted_payload) > 16384:
            raise ShuiyuanAuthError(LocalizedText('errors.auth.invalidResponse', "Paste a valid encrypted response."))
        with self._lock:
            pending = self._pendingRequest(request_id)
            if pending.busy:
                raise ShuiyuanAuthError(LocalizedText('errors.auth.busy', "Sign-in is already being verified."), 409)
            pending.busy = True
        try:
            try:
                result = completeRequest(pending.request, encrypted_payload)
            except ApiKeyFlowError:
                raise ShuiyuanAuthError(LocalizedText('errors.auth.invalidResponse', "Invalid encrypted response.")) from None
            if not isinstance(result.key, str) or not result.key.strip():
                raise ShuiyuanAuthError(LocalizedText('errors.auth.invalidResponse', "Invalid encrypted response."))
            candidate = replace(loadShuiyuanConfig(), site_url=pending.site_url,
                                api_key=result.key, client_id=result.client_id)
            try:
                self._verify(candidate)
            except ShuiyuanApiError as error:
                if error.status_code == 401:
                    raise ShuiyuanAuthError(LocalizedText('errors.auth.invalid', "Authorization is invalid. Start again.")) from None
                raise ShuiyuanAuthError(LocalizedText('errors.auth.verifyFailed', "Couldn't verify sign-in. Try again."), 503) from None
            with self._lock:
                if self._pendingRequest(request_id) is not pending:
                    raise ShuiyuanAuthError(LocalizedText('errors.auth.expired', "Sign-in expired. Start again."), 410)
                previous = loadShuiyuanConfig()
                # Preserve unrelated settings that may have changed during verification.
                candidate = replace(previous, site_url=pending.site_url,
                                    api_key=result.key, client_id=result.client_id)
                try:
                    saveShuiyuanConfig(candidate)
                    if self._on_saved is not None:
                        self._on_saved()
                except Exception:
                    try:
                        saveShuiyuanConfig(previous)
                    except OSError:
                        raise ShuiyuanAuthError(LocalizedText('errors.auth.restoreFailed', "Couldn't restore the previous sign-in."), 500) from None
                    raise ShuiyuanAuthError(LocalizedText('errors.auth.activateFailed', "Couldn't save or activate sign-in. Try again."), 503) from None
                self._verified = (self._fingerprint(candidate), True)
                self.cancel(request_id)
            return {"saved": True, "valid": True}
        finally:
            with self._lock:
                pending.busy = False

    def status(self, probe: bool = False) -> dict[str, Any]:
        config = loadShuiyuanConfig()
        result: dict[str, Any] = {"configured": config.hasApiKey}
        if not config.hasApiKey:
            return result
        fingerprint = self._fingerprint(config)
        with self._lock:
            if self._verified is not None and self._verified[0] == fingerprint:
                result["valid"] = self._verified[1]
        if probe:
            try:
                self._verify(config)
                result["valid"] = True
            except ShuiyuanApiError as error:
                if error.status_code == 401:
                    result["valid"] = False
                else:
                    result["error"] = LocalizedText('errors.auth.checkFailed', "Couldn't check sign-in. Try again.")
            except (ShuiyuanAuthError, ValueError):
                result["error"] = LocalizedText('errors.auth.checkFailed', "Couldn't check sign-in. Try again.")
            if "valid" in result and "error" not in result:
                with self._lock:
                    self._verified = (fingerprint, result["valid"])
        if result.get("error"):
            result["error_ui"] = messageDescriptor(result["error"])
        return result
