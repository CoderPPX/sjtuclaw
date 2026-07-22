"""Feishu message sending (interactive card patch streaming, image, text).

Wraps a ``lark.Client`` (HTTP API) for outbound messages. The bot's
``lark.ws.Client`` (long-connection) is only for *receiving* events; sending
uses this regular client.
"""

from __future__ import annotations

import json
from io import BytesIO
from typing import Any

import lark_oapi as lark
from lark_oapi.api.im.v1 import (
    CreateImageRequest,
    CreateImageRequestBody,
    CreateMessageRequest,
    CreateMessageRequestBody,
    GetMessageResourceRequest,
    PatchMessageRequest,
    PatchMessageRequestBody,
)


class FeishuSender:
    """Send/patch Feishu IM messages via lark-oapi."""

    def __init__(self, app_id: str, app_secret: str) -> None:
        self._client: Any = (
            lark.Client.builder().app_id(app_id).app_secret(app_secret).build()
        )

    def sendCard(self, chat_id: str, markdown: str, streaming: bool = False) -> str | None:
        """Create an interactive card; return its message_id (or None)."""
        req = (
            CreateMessageRequest.builder()
            .receive_id_type("chat_id")
            .request_body(
                CreateMessageRequestBody.builder()
                .receive_id(chat_id)
                .msg_type("interactive")
                .content(json.dumps(self._cardJson(markdown, streaming), ensure_ascii=False))
                .build()
            )
            .build()
        )
        resp = self._client.im.v1.message.create(req)
        if not resp.success():
            return None
        return resp.data.message_id

    def patchCard(self, message_id: str, markdown: str, streaming: bool = False) -> bool:
        """Update an existing interactive card's content."""
        req = (
            PatchMessageRequest.builder()
            .message_id(message_id)
            .request_body(
                PatchMessageRequestBody.builder()
                .content(json.dumps(self._cardJson(markdown, streaming), ensure_ascii=False))
                .build()
            )
            .build()
        )
        return self._client.im.v1.message.patch(req).success()

    def sendText(self, chat_id: str, text: str) -> bool:
        req = (
            CreateMessageRequest.builder()
            .receive_id_type("chat_id")
            .request_body(
                CreateMessageRequestBody.builder()
                .receive_id(chat_id)
                .msg_type("text")
                .content(json.dumps({"text": text}, ensure_ascii=False))
                .build()
            )
            .build()
        )
        return self._client.im.v1.message.create(req).success()

    def sendImage(self, chat_id: str, image_bytes: bytes) -> bool:
        """Upload an image and send it to the chat."""
        up = (
            CreateImageRequest.builder()
            .request_body(
                CreateImageRequestBody.builder()
                .image_type("message")
                .image(BytesIO(image_bytes))
                .build()
            )
            .build()
        )
        up_resp = self._client.im.v1.image.create(up)
        if not up_resp.success():
            return False
        image_key = up_resp.data.image_key
        req = (
            CreateMessageRequest.builder()
            .receive_id_type("chat_id")
            .request_body(
                CreateMessageRequestBody.builder()
                .receive_id(chat_id)
                .msg_type("image")
                .content(json.dumps({"image_key": image_key}, ensure_ascii=False))
                .build()
            )
            .build()
        )
        return self._client.im.v1.message.create(req).success()

    def downloadMessageImage(self, message_id: str) -> bytes | None:
        """Download an image attached to a message; return bytes (or None)."""
        req = (
            GetMessageResourceRequest.builder()
            .message_id(message_id)
            .file_type("image")
            .build()
        )
        resp = self._client.im.v1.message_resource.get(req)
        if not resp.success():
            return None
        f = getattr(resp, "file", None)
        try:
            return f.read() if f is not None else None
        except Exception:
            return None

    @staticmethod
    def _cardJson(markdown: str, streaming: bool) -> dict[str, Any]:
        content = markdown + (" ▌" if streaming else "")
        return {
            "config": {"wide_screen_mode": True},
            "header": {
                "title": {"tag": "plain_text", "content": "SJTUClaw"},
                "template": "blue",
            },
            "elements": [{"tag": "markdown", "content": content}],
        }
