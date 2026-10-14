from __future__ import annotations

from dataclasses import dataclass
import asyncio
from typing import Any
import uuid


class InteractionBrokerError(RuntimeError):
    pass


class InteractionNotFoundError(InteractionBrokerError):
    pass


@dataclass
class PendingInteraction:
    interaction_id: str
    run_id: str
    kind: str
    owner_type: str
    owner_id: str
    tool_call_id: str
    payload: dict[str, Any]
    future: asyncio.Future[Any]


class InteractionBroker:
    """In-process async approval/ask broker for one backend worker."""

    def __init__(self) -> None:
        self._pending: dict[str, PendingInteraction] = {}
        self._lock = asyncio.Lock()

    async def create(
        self,
        run_id: str,
        kind: str,
        tool_call_id: str,
        payload: dict[str, Any],
        *, owner_type: str, owner_id: str,
    ) -> PendingInteraction:
        if kind not in {"approval", "ask_user"}:
            raise ValueError(f"Unsupported interaction kind: {kind}")
        loop = asyncio.get_running_loop()
        interaction = PendingInteraction(
            interaction_id=str(uuid.uuid4()),
            run_id=run_id,
            kind=kind,
            owner_type=owner_type,
            owner_id=owner_id,
            tool_call_id=tool_call_id,
            payload=dict(payload),
            future=loop.create_future(),
        )
        async with self._lock:
            self._pending[interaction.interaction_id] = interaction
        return interaction

    async def wait(self, interaction_id: str) -> Any:
        interaction = await self._get(interaction_id)
        try:
            return await interaction.future
        finally:
            async with self._lock:
                self._pending.pop(interaction_id, None)

    async def resolve(self, interaction_id: str, value: Any) -> bool:
        interaction = await self._get(interaction_id, required=False)
        if interaction is None:
            return False
        if not interaction.future.done():
            interaction.future.set_result(value)
            return True
        return False

    async def reject(self, interaction_id: str, error: BaseException) -> bool:
        interaction = await self._get(interaction_id, required=False)
        if interaction is None:
            return False
        if not interaction.future.done():
            interaction.future.set_exception(error)
            return True
        return False

    async def cancelRun(self, run_id: str) -> int:
        async with self._lock:
            matches = [
                item for item in self._pending.values() if item.run_id == run_id
            ]
            for item in matches:
                if not item.future.done():
                    item.future.cancel()
                self._pending.pop(item.interaction_id, None)
            return len(matches)

    async def pending(self, run_id: str | None = None) -> list[PendingInteraction]:
        async with self._lock:
            values = list(self._pending.values())
        if run_id is None:
            return values
        return [item for item in values if item.run_id == run_id]

    async def get(self, interaction_id: str, kind: str) -> PendingInteraction | None:
        interaction = await self._get(interaction_id, required=False)
        if interaction is None or interaction.kind != kind or interaction.future.done():
            return None
        return interaction

    async def _get(
        self,
        interaction_id: str,
        *,
        required: bool = True,
    ) -> PendingInteraction | None:
        async with self._lock:
            interaction = self._pending.get(interaction_id)
        if interaction is None and required:
            raise InteractionNotFoundError(
                f"Interaction not found: {interaction_id}"
            )
        return interaction
