"""CommandRouter - HTTP RPC exposing the Runtime CommandRegistry.

All slash-command operations from any frontend go through these endpoints
(README §6.2: the frontend must send via the Gateway). The router only
delegates to the Runtime CommandRegistry - it contains no command logic.

  GET  /commands/search?q=        -> list of CommandInfo (fuzzy; empty q = all)
  GET  /commands/complete?input=  -> CompletionResult (command/flag/value)
  POST /commands/dispatch         -> CommandOutcome (usually an Intent)
"""

from __future__ import annotations

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.runtime.commands.CommandRegistry import CommandRegistry


class CommandDispatchRequest(BaseModel):
    input: str
    # Current session id, for session-scoped commands (/compact, /skill usage,
    # /skill <task>). Optional; ignored by session-agnostic commands.
    session_id: str | None = None


def createCommandRouter(command_registry: CommandRegistry) -> APIRouter:
    router = APIRouter(prefix="/commands", tags=["commands"])

    @router.get("/search")
    async def searchCommands(q: str = Query("", description="Fuzzy query")) -> list[dict]:
        return [ci.toDict() for ci in command_registry.search(q)]

    @router.get("/complete")
    async def completeCommand(
        input: str = Query("", description="Partial command input (starts with /)"),
        cursor: int | None = Query(None, description="Cursor position; defaults to end"),
    ) -> dict:
        return command_registry.complete(input, cursor).toDict()

    @router.post("/dispatch")
    async def dispatchCommand(req: CommandDispatchRequest) -> dict:
        return command_registry.dispatch(req.input, req.session_id).toDict()

    return router
