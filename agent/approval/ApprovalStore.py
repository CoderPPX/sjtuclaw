import json
from pathlib import Path

from agent.approval.ApprovalRequest import ApprovalRequest


APPROVALS_DIR = Path("data/approvals")


class ApprovalStoreError(Exception):
    pass


class ApprovalStore:
    """Persistent storage for approval requests."""

    def __init__(self) -> None:
        APPROVALS_DIR.mkdir(parents=True, exist_ok=True)

    def save(self, approval: ApprovalRequest) -> None:
        path = APPROVALS_DIR / f"{approval.approval_id}.json"
        try:
            path.write_text(json.dumps(approval.toDict(), indent=2, ensure_ascii=False))
        except OSError as e:
            raise ApprovalStoreError(f"Failed to save approval: {e}")

    def load(self, approval_id: str) -> ApprovalRequest | None:
        path = APPROVALS_DIR / f"{approval_id}.json"
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text())
            return ApprovalRequest.fromDict(data)
        except (json.JSONDecodeError, KeyError) as e:
            raise ApprovalStoreError(f"Invalid approval file: {e}")

    def delete(self, approval_id: str) -> None:
        path = APPROVALS_DIR / f"{approval_id}.json"
        if path.exists():
            try:
                path.unlink()
            except OSError:
                pass

    def listPending(self) -> list[ApprovalRequest]:
        return [a for a in self.listAll() if a.status == "pending"]

    def listAll(self) -> list[ApprovalRequest]:
        """Return all stored approvals, oldest first."""
        if not APPROVALS_DIR.exists():
            return []
        results: list[ApprovalRequest] = []
        for p in APPROVALS_DIR.iterdir():
            if p.suffix == ".json":
                try:
                    ar = self.load(p.stem)
                    if ar is not None:
                        results.append(ar)
                except ApprovalStoreError:
                    pass
        return sorted(results, key=lambda a: a.created_at)
