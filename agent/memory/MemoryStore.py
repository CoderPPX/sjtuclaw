import json
from datetime import datetime
from pathlib import Path

from agent.memory.Memory import Memory


MEMORY_DIR = Path("data/memory")


class MemoryStoreError(Exception):
    """Raised when memory persistence operations fail."""
    pass


class MemoryStore:
    """Persistent storage for cross-session Memories."""

    def __init__(self) -> None:
        MEMORY_DIR.mkdir(parents=True, exist_ok=True)

    def add(self, content: str) -> Memory:
        """Create and persist a new memory."""
        memory = Memory(content=content)
        self._saveSingle(memory)
        return memory

    def delete(self, memory_id: str) -> None:
        """Delete a memory by ID."""
        path = MEMORY_DIR / f"{memory_id}.json"
        if path.exists():
            try:
                path.unlink()
            except OSError as e:
                raise MemoryStoreError(f"Failed to delete memory: {e}")

    def list(self) -> list[Memory]:
        """Return all stored memories sorted by creation time."""
        if not MEMORY_DIR.exists():
            return []
        memories = []
        for p in sorted(MEMORY_DIR.iterdir()):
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
        path = MEMORY_DIR / f"{memory_id}.json"
        if not path.exists():
            return None
        return self._loadSingle(path)

    def save(self, memory: Memory) -> None:
        """Persist an existing memory to disk."""
        self._saveSingle(memory)

    def _saveSingle(self, memory: Memory) -> None:
        data = {
            "memory_id": memory.memory_id,
            "content": memory.content,
            "created_at": memory.created_at.isoformat(),
        }
        path = MEMORY_DIR / f"{memory.memory_id}.json"
        try:
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False))
        except OSError as e:
            raise MemoryStoreError(f"Failed to save memory: {e}")

    def _loadSingle(self, path: Path) -> Memory | None:
        try:
            data = json.loads(path.read_text())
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
            )
        except (json.JSONDecodeError, KeyError, OSError) as e:
            raise MemoryStoreError(f"Invalid memory file {path.name}: {e}")
