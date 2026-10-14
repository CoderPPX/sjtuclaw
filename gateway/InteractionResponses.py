from typing import Any

def interactionResponse(item: dict[str, Any]) -> dict[str, Any]:
    key = "approval_id" if item["kind"] == "approval" else "ask_id"
    return {key: item["interaction_id"], "run_id": item["run_id"],
            "context_type": item["owner_type"], "owner_id": item["owner_id"],
            ("chat_id" if item["owner_type"] == "chat" else "session_id"): item["owner_id"],
            "tool_call_id": item["tool_call_id"], "status": item["status"],
            "created_at": item["created_at"], **item["payload"], **(item["resolution"] or {})}
