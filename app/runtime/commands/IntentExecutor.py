"""Owner-scoped permission intents for the browser command dispatcher."""

from agent.UserMessages import LocalizedText
from typing import Literal
from app.runtime.commands.CommandModels import CommandIntent, CommandOutcome
from agent.conversations.ConversationService import ConversationService
from agent.approval.PermissionRules import PermissionRules
from agent.approval.PermissionsConfig import VALID_MODES

class IntentExecutor:
    def __init__(self, session_service: ConversationService, chat_service: ConversationService, permission_rules: PermissionRules) -> None:
        self._services = {"session": session_service, "chat": chat_service}
        self._rules = permission_rules

    def canFulfill(self, intent_kind: str) -> bool:
        return intent_kind == "set_permission_mode"

    def fulfill(self, intent: CommandIntent, owner_id: str | None = None, owner_type: Literal["session", "chat"] = "session") -> CommandOutcome:
        if intent.kind != "set_permission_mode" or intent.mode not in VALID_MODES:
            return CommandOutcome(kind="error", message=LocalizedText('errors.permissionInvalid', "Invalid permission intent"))
        if owner_id:
            if not self._services[owner_type].setApprovalMode(owner_id, intent.mode):
                return CommandOutcome(kind="error", message=LocalizedText('errors.conversationNotFound', "Conversation no longer exists"))
        else:
            self._rules.setPermissionMode(intent.mode)
        return CommandOutcome(kind="result", result={"intent_kind": intent.kind,
            "title": LocalizedText('command.permission', f"Permission mode: {intent.mode}", mode={"code":f"permissions.{intent.mode}","params":{}}), "lines": []})
