from dataclasses import dataclass
from pydantic_ai.messages import ModelMessage, ModelRequest, UserPromptPart, SystemPromptPart
from agent.conversations.HistoryCodec import userPromptTextAndIds

@dataclass(frozen=True)
class TurnSpan:
    start: int
    end: int


def conversationTurnSpans(messages: list[ModelMessage]) -> list[TurnSpan]:
    """User-led native turns; tool results and binary relays never start a turn."""
    starts = []
    for index, message in enumerate(messages):
        if not isinstance(message, ModelRequest):
            continue
        if not any(isinstance(part, UserPromptPart) and any(userPromptTextAndIds(part.content)) for part in message.parts):
            continue
        start = index
        lower = starts[-1] + 1 if starts else 0
        while start > lower and all(isinstance(p, SystemPromptPart) and p.content.startswith("[Attachment id=") for p in messages[start-1].parts):
            start -= 1
        starts.append(start if starts else 0)
    if not starts:
        return [TurnSpan(0, len(messages))] if messages else []
    return [TurnSpan(start, starts[i+1] if i+1<len(starts) else len(messages)) for i,start in enumerate(starts)]
