"""Discourse User API Key acquisition - no Playwright, no browser automation.

Uses the user's existing browser (via ``webbrowser.open``) and RSA encryption
to securely obtain a Discourse User API Key. The flow:

1. Generate RSA key pair, build auth URL.
2. ``webbrowser.open`` the URL (user authorizes in their browser).
3. User copies the encrypted response payload.
4. Decrypt with the private key -> API key.

This module provides the logic; the GUI (``app/shuiyuan/ApiKeyDialog.py``)
provides the paste interface.
"""

from __future__ import annotations

import base64
import json
import secrets
import urllib.parse
import uuid
import webbrowser
from dataclasses import dataclass
from typing import Iterable

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

ALL_SCOPES = [
    "read", "write", "message_bus", "push", "one_time_password",
    "notifications", "session_info", "bookmarks_calendar", "user_status",
]
DEFAULT_SCOPES = ["read"]


@dataclass
class ApiKeyRequest:
    """A pending API key request (after step 1-2, before user pastes response)."""
    auth_url: str
    client_id: str
    private_key: rsa.RSAPrivateKey
    nonce: str


@dataclass
class ApiKeyResult:
    key: str
    client_id: str


class ApiKeyFlowError(Exception):
    """Raised when the API key flow fails."""


def prepareRequest(
    application_name: str,
    site_url: str,
    scopes: Iterable[str] | None = None,
    client_id: str | None = None,
) -> ApiKeyRequest:
    """Generate RSA key pair and build the Discourse auth URL.

    Call ``webbrowser.open(request.auth_url)`` to open the user's browser.
    Then collect the encrypted response payload and call ``completeRequest``.
    """
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=4096)
    public_key_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")

    client_id_to_use = str(uuid.uuid4()) if client_id is None else client_id
    nonce = secrets.token_urlsafe(32)
    scopes_list = DEFAULT_SCOPES if scopes is None else list(scopes)
    if not set(scopes_list) <= set(ALL_SCOPES):
        raise ApiKeyFlowError(f"Invalid scopes: {scopes_list}")

    params = {
        "application_name": application_name,
        "client_id": client_id_to_use,
        "scopes": ",".join(scopes_list),
        "public_key": public_key_pem,
        "nonce": nonce,
    }
    query = "&".join(f"{k}={urllib.parse.quote(v)}" for k, v in params.items())
    auth_url = f"{site_url}/user-api-key/new?{query}"

    return ApiKeyRequest(
        auth_url=auth_url,
        client_id=client_id_to_use,
        private_key=private_key,
        nonce=nonce,
    )


def openInBrowser(request: ApiKeyRequest) -> None:
    """Open the auth URL in the user's default browser."""
    webbrowser.open(request.auth_url)


def completeRequest(request: ApiKeyRequest, encrypted_payload: str) -> ApiKeyResult:
    """Decrypt the user-pasted response and return the API key.

    Raises ApiKeyFlowError on decryption failure or nonce mismatch.
    """
    try:
        decrypted = request.private_key.decrypt(
            base64.b64decode("".join(encrypted_payload.split()), validate=True),
            padding.PKCS1v15(),
        )
        payload = json.loads(decrypted)
    except Exception as e:
        raise ApiKeyFlowError(f"Failed to decrypt payload: {e}") from e

    if not isinstance(payload, dict):
        raise ApiKeyFlowError("Invalid response object")

    if payload.get("nonce") != request.nonce:
        raise ApiKeyFlowError("Nonce mismatch - possible replay attack")

    key = payload.get("key")
    if not isinstance(key, str) or not key.strip():
        raise ApiKeyFlowError("No 'key' in decrypted payload")
    return ApiKeyResult(key=key, client_id=request.client_id)
