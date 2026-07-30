import json
from datetime import datetime
from pathlib import Path

from agent.memory.Memory import Memory
from agent.persistence import atomicWriteJson, readJsonFile


MEMORY_DIR = Path("data/memory")


class MemoryStoreError(Exception):
    """Raised when memory persistence operations fail."""
    pass


class MemoryStore:
    """Persistent storage for cross-session Memories."""

    def __init__(self, root: Path | None = None) -> None:
        self._root = root
        (root or MEMORY_DIR).mkdir(parents=True, exist_ok=True)

    @property
    def _dir(self) -> Path:
        return self._root or MEMORY_DIR

    def add(self, name: str, content: str) -> Memory:
        """Create and persist a new memory with a name."""
        memory = Memory(content=content, name=name)
        self._saveSingle(memory)
        return memory

    def findByName(self, name: str) -> list[Memory]:
        """Return all memories whose name matches (may be more than one)."""
        return [m for m in self.list() if m.name == name]

    def delete(self, memory_id: str) -> None:
        """Delete a memory by ID."""
        path = self._dir / f"{memory_id}.json"
        if path.exists():
            try:
                path.unlink()
            except OSError as e:
                raise MemoryStoreError(f"Failed to delete memory: {e}")

    def list(self) -> list[Memory]:
        """Return all stored memories sorted by creation time."""
        d = self._dir
        if not d.exists():
            return []
        memories = []
        for p in sorted(d.iterdir()):
            if p.suffix != ".json":
                continue
            try:
                memory = self._loadSingle(p)
                if memory:
                    memories.append(memory)
            except MemoryStoreError:
                pass
        return sorted(memories, key=lambda m: m.created_at)

    def load(self, memory_id: str) -> Memory | None:
        """Load a single memory by ID."""
        path = self._dir / f"{memory_id}.json"
        if not path.exists():
            return None
        return self._loadSingle(path)

    def save(self, memory: Memory) -> None:
        """Persist an existing memory to disk."""
        self._saveSingle(memory)

    def _saveSingle(self, memory: Memory) -> None:
        data = {
            "memory_id": memory.memory_id,
            "name": memory.name,
            "content": memory.content,
            "created_at": memory.created_at.isoformat(),
        }
        path = self._dir / f"{memory.memory_id}.json"
        try:
            atomicWriteJson(path, data)
        except OSError as e:
            raise MemoryStoreError(f"Failed to save memory: {e}")

    def _loadSingle(self, path: Path) -> Memory | None:
        try:
            data = readJsonFile(path)
            created_at_val = data.get("created_at")
            created_at: datetime | None = None
            if created_at_val:
                try:
                    created_at = datetime.fromisoformat(created_at_val)
                except (ValueError, TypeError):
                    created_at = None
            return Memory(
                memory_id=data["memory_id"],
                content=data["content"],
                created_at=created_at,
                name=str(data.get("name", "")),
            )
        except (json.JSONDecodeError, KeyError, OSError) as e:
            raise MemoryStoreError(f"Invalid memory file {path.name}: {e}")
