
from agent.UserMessages import LocalizedText
from fastapi import HTTPException


def resolveOwnerId(
    session_id: str | None,
    chat_id: str | None,
) -> tuple[str, str]:
    """Resolve exactly one conversation owner from Gateway query params."""
    if bool(session_id) == bool(chat_id):
        raise HTTPException(
            status_code=422,
            detail=LocalizedText('errors.ownerRequired', "Provide exactly one of session_id or chat_id"),
        )
    if chat_id:
        return chat_id, "chat"
    return str(session_id), "session"
