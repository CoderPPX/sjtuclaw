"""Feishu bot: long-connection event listener -> PydanticAI Chat runner.

Receives Feishu IM messages (text/image) over ``lark.ws.Client`` (no public IP
needed), maps each conversation to a workspace-free SJTUClaw Chat, feeds the
message to the shared runtime, and streams the reply as a patched card.
Image inputs are downloaded and registered as Chat attachments so the M1
multimodal path binds them to the user turn.
"""

from __future__ import annotations

import json
import asyncio
import threading
import time
from typing import Any

import lark_oapi as lark
from lark_oapi.api.im.v1 import P2ImMessageReceiveV1

from agent.attachments.Attachment import SOURCE_WEB_UPLOAD
from agent.runtime.StreamEvents import (
    AssistantDeltaEvent,
    AssistantDoneEvent,
    ImageEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from agent.chats.ChatManager import ChatManager
from app.feishu.FeishuConfig import FeishuConfig
from app.feishu.FeishuSender import FeishuSender
from app.feishu.FeishuChatStore import FeishuChatStore

_PATCH_INTERVAL = 0.8  # seconds between card patches (Feishu rate-limit friendly)


class FeishuBot:
    """Feishu IM entry point reusing the SJTUClaw runtime."""

    def __init__(
        self,
        config: FeishuConfig,
        chat_manager: ChatManager,
        attachment_index: Any,
        sender: FeishuSender | None = None,
        pydantic_runner=None,
        scheduler_manager=None,
        runtime=None,
    ) -> None:
        self._config: FeishuConfig = config
        self._chat_manager: ChatManager = chat_manager
        self._attachment_index = attachment_index
        self._sender: FeishuSender = sender or FeishuSender(config.app_id, config.app_secret)
        self._pydantic_runner = pydantic_runner
        self._scheduler_manager = scheduler_manager
        self._chats = FeishuChatStore()

    def run(self) -> None:
        """Start the long-connection client (blocks)."""
        handler = (
            lark.EventDispatcherHandler.builder("", "")
            .register_p2_im_message_receive_v1(self._onMessage)
            .build()
        )
        client = lark.ws.Client(
            self._config.app_id,
            self._config.app_secret,
            event_handler=handler,
            log_level=lark.LogLevel.INFO,
            auto_reconnect=True,
        )
        client.start()  # blocks

    # ── Event handling ─────────────────────────────────────────────────────

    def _onMessage(self, ctx: Any, conf: Any, event: P2ImMessageReceiveV1) -> None:
        # Handle in a worker so the lark dispatcher isn't blocked by a long run.
        threading.Thread(target=self._safeHandle, args=(event,), daemon=True).start()

    def _safeHandle(self, event: P2ImMessageReceiveV1) -> None:
        chat_id = getattr(event.event.message, "chat_id", "") or ""
        try:
            self._handleMessage(event)
        except Exception as e:  # surface errors to the user
            try:
                self._sender.sendText(chat_id, f"[出错] {e}")
            except Exception:
                pass

    def _handleMessage(self, event: P2ImMessageReceiveV1) -> None:
        msg = event.event.message
        feishu_chat_id = msg.chat_id
        content = json.loads(msg.content) if getattr(msg, "content", "") else {}
        chat_id = self._chats.getOrCreate(
            self._chat_manager,
            feishu_chat_id,
            title=f"飞书会话 {feishu_chat_id[:8]}",
        )
        text = self._extractInput(msg, content, chat_id)
        if not text:
            return
        state: dict[str, Any] = {
            "message_id": None,
            "buf": [],
            "last_patch": 0.0,
            "owner_id": chat_id,
            "chat_id": feishu_chat_id,
        }

        def on_event(ev: Any) -> None:
            self._onEvent(ev, state)

        if self._pydantic_runner is None:
            raise RuntimeError("PydanticAI runner is required")
        async def run() -> None:
            await self._pydantic_runner.runStream(
                "chat", chat_id, text, on_event, allow_interactions=False,
            )

        if self._scheduler_manager is not None:
            self._scheduler_manager.submitCoroutine(run()).result()
        else:
            asyncio.run(run())
        self._flush(state, final=True)  # safety net if no AssistantDone fired

    def _extractInput(self, msg: Any, content: dict[str, Any], chat_id: str) -> str:
        msg_type = msg.message_type
        if msg_type == "text":
            return content.get("text", "")
        if msg_type == "image":
            image_bytes = self._sender.downloadMessageImage(msg.message_id)
            if image_bytes:
                self._attachment_index.createAttachment(
                    session_id=chat_id, content=image_bytes,
                    filename=f"feishu_{msg.message_id}.png", mime_type="image/png",
                    source=SOURCE_WEB_UPLOAD,
                )
            return "请分析这张图片"
        return f"(暂不支持 {msg_type} 类型消息)"

    def _onEvent(self, ev: Any, state: dict[str, Any]) -> None:
        if isinstance(ev, AssistantDeltaEvent) and ev.text:
            state["buf"].append(ev.text)
            self._throttledPatch(state, streaming=True)
        elif isinstance(ev, AssistantDoneEvent):
            if ev.text:
                state["buf"] = [ev.text]  # authoritative full text
            self._flush(state, final=True)
        elif isinstance(ev, ToolCallEvent):
            state["buf"].append(f"\n\n🔧 调用 `{ev.tool_name}`…")
            self._throttledPatch(state, streaming=True)
        elif isinstance(ev, ToolResultEvent):
            # Keep the card concise; full observations stay in the Chat.
            pass
        elif isinstance(ev, ImageEvent):
            self._sendGeneratedImage(state, ev)

    # ── Card streaming ─────────────────────────────────────────────────────

    def _throttledPatch(self, state: dict[str, Any], streaming: bool) -> None:
        now = time.time()
        if now - state["last_patch"] < _PATCH_INTERVAL:
            return
        state["last_patch"] = now
        self._patch(state, streaming)

    def _patch(self, state: dict[str, Any], streaming: bool) -> None:
        text = "".join(state["buf"])
        if not text:
            return
        if state["message_id"] is None:
            mid = self._sender.sendCard(state["chat_id"], text, streaming=streaming)
            if mid:
                state["message_id"] = mid
        else:
            self._sender.patchCard(state["message_id"], text, streaming=streaming)

    def _flush(self, state: dict[str, Any], final: bool) -> None:
        text = "".join(state["buf"])
        if not text:
            return
        if state["message_id"] is None:
            # No card was created (e.g., all output came at once) -> send text.
            self._sender.sendText(state["chat_id"], text)
        else:
            self._sender.patchCard(state["message_id"], text, streaming=not final)

    def _sendGeneratedImage(self, state: dict[str, Any], ev: ImageEvent) -> None:
        content = self._attachment_index.loadContent(state["owner_id"], ev.attachment_id)
        if not content:
            return
        self._sender.sendImage(state["chat_id"], content)
