import json
from pathlib import Path

from agent.approval.ApprovalRequest import ApprovalRequest
from agent.persistence import atomicWriteJson, readJsonFile


APPROVALS_DIR = Path("data/approvals")


class ApprovalStoreError(Exception):
    pass


class ApprovalStore:
    """Persistent storage for approval requests."""

    def __init__(self, root: Path | None = None) -> None:
        self._root = root
        (root or APPROVALS_DIR).mkdir(parents=True, exist_ok=True)

    @property
    def _dir(self) -> Path:
        return self._root or APPROVALS_DIR

    def save(self, approval: ApprovalRequest) -> None:
        path = self._dir / f"{approval.approval_id}.json"
        try:
            atomicWriteJson(path, approval.toDict())
        except OSError as e:
            raise ApprovalStoreError(f"Failed to save approval: {e}")

    def load(self, approval_id: str) -> ApprovalRequest | None:
        path = self._dir / f"{approval_id}.json"
        if not path.exists():
            return None
        try:
            data = readJsonFile(path)
            return ApprovalRequest.fromDict(data)
        except (json.JSONDecodeError, KeyError) as e:
            raise ApprovalStoreError(f"Invalid approval file: {e}")

    def delete(self, approval_id: str) -> None:
        path = self._dir / f"{approval_id}.json"
        if path.exists():
            try:
                path.unlink()
            except OSError:
                pass

    def listPending(self) -> list[ApprovalRequest]:
        return [a for a in self.listAll() if a.status == "pending"]

    def listAll(self) -> list[ApprovalRequest]:
        """Return all stored approvals, oldest first."""
        d = self._dir
        if not d.exists():
            return []
        results: list[ApprovalRequest] = []
        for p in d.iterdir():
            if p.suffix == ".json":
                try:
                    ar = self.load(p.stem)
                    if ar is not None:
                        results.append(ar)
                except ApprovalStoreError:
                    pass
        return sorted(results, key=lambda a: a.created_at)

    def deleteForSession(self, session_id: str) -> None:
        """Delete all approvals belonging to a session (cascade on session delete)."""
        for ar in self.listAll():
            if ar.session_id == session_id:
                self.delete(ar.approval_id)
