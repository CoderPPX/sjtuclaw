"""CommandRouter - HTTP RPC exposing the Runtime CommandRegistry.

All slash-command operations from any frontend go through these endpoints
(README §6.2: the frontend must send via the Gateway). The router only
delegates to the Runtime CommandRegistry - it contains no command logic.

  GET  /commands/search?q=        -> list of CommandInfo (fuzzy; empty q = all)
  GET  /commands/complete?input=  -> CompletionResult (command/flag/value)
  POST /commands/dispatch         -> CommandOutcome (usually an Intent)
"""

from __future__ import annotations
import asyncio
from typing import TYPE_CHECKING

from fastapi import APIRouter, Query
from pydantic import BaseModel

if TYPE_CHECKING:
    from app.runtime.commands.CommandRegistry import CommandRegistry


class CommandDispatchRequest(BaseModel):
    input: str
    # Current session id, for session-scoped commands (/compact, /skill usage,
    # /skill <task>). Optional; ignored by session-agnostic commands. For chat
    # context, send the chat_id here with context_type="chat".
    session_id: str | None = None
    # Whether the active context is a "session" or "chat" - needed so
    # set_permission_mode persists the approval mode to the right owner.
    context_type: str = "session"


def createCommandRouter(command_registry: CommandRegistry, intent_executor=None) -> APIRouter:
    router = APIRouter(prefix="/commands", tags=["commands"])

    @router.get("/search")
    async def searchCommands(q: str = Query("", description="Fuzzy query")) -> list[dict]:
        return [ci.toDict() for ci in command_registry.search(q) if not ci.hidden]

    @router.get("/complete")
    async def completeCommand(
        input: str = Query("", description="Partial command input (starts with /)"),
        cursor: int | None = Query(None, description="Cursor position; defaults to end"),
    ) -> dict:
        return command_registry.complete(input, cursor, skip_hidden=True).toDict()

    @router.post("/dispatch")
    async def dispatchCommand(req: CommandDispatchRequest) -> dict:
        # Command handlers are synchronous by contract, and /compact depends on
        # that: it hands a coroutine to the backend loop and blocks waiting for
        # the result, which would deadlock from the loop thread itself.
        outcome = await asyncio.to_thread(
            command_registry.dispatch,
            req.input,
            req.session_id,
            req.context_type,
        )
        # Fulfill stateless intents server-side so every frontend shares one
        # execution path (no per-frontend Intent->action reimplementation).
        # UI-specific intents (create_session dialog, skill_run stream) stay as
        # intents for the frontend.
        if (outcome.kind == "intent" and outcome.intent is not None
                and intent_executor is not None
                and intent_executor.canFulfill(outcome.intent.kind)):
            outcome = await asyncio.to_thread(
                intent_executor.fulfill,
                outcome.intent,
                owner_id=req.session_id,
                owner_type=req.context_type,
            )
        return outcome.toDict()

    return router
