import json
from pathlib import Path

from agent.ask.AskRequest import AskRequest
from agent.persistence import atomicWriteJson, readJsonFile


ASKS_DIR = Path("data/asks")


class AskStoreError(Exception):
    pass


class AskStore:
    """Persistent storage for agent->user questions (one JSON file per ask)."""

    def __init__(self, root: Path | None = None) -> None:
        self._root = root
        (root or ASKS_DIR).mkdir(parents=True, exist_ok=True)

    @property
    def _dir(self) -> Path:
        return self._root or ASKS_DIR

    def save(self, ask: AskRequest) -> None:
        path = self._dir / f"{ask.askId}.json"
        try:
            atomicWriteJson(path, ask.toDict())
        except OSError as e:
            raise AskStoreError(f"Failed to save ask: {e}")

    def load(self, ask_id: str) -> AskRequest | None:
        path = self._dir / f"{ask_id}.json"
        if not path.exists():
            return None
        try:
            return AskRequest.fromDict(readJsonFile(path))
        except (json.JSONDecodeError, KeyError) as e:
            raise AskStoreError(f"Invalid ask file: {e}")

    def delete(self, ask_id: str) -> None:
        path = self._dir / f"{ask_id}.json"
        if path.exists():
            try:
                path.unlink()
            except OSError:
                pass

    def listPending(self) -> list[AskRequest]:
        return [a for a in self.listAll() if a.status == "pending"]

    def listAll(self) -> list[AskRequest]:
        """Return all stored asks, oldest first."""
        d = self._dir
        if not d.exists():
            return []
        results: list[AskRequest] = []
        for p in d.iterdir():
            if p.suffix == ".json":
                try:
                    ask = self.load(p.stem)
                    if ask is not None:
                        results.append(ask)
                except AskStoreError:
                    pass
        return sorted(results, key=lambda a: a.createdAt)

    def deleteForSession(self, session_id: str) -> None:
        """Delete all asks belonging to a session (cascade on session delete)."""
        for ask in self.listAll():
            if ask.sessionId == session_id:
                self.delete(ask.askId)
