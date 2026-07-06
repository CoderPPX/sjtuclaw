import sys

from agent.providers.model_loader import loadModel, ModelLoadError
from agent.providers.llm_client import LLMClient, LLMError
from agent.runtime.conversation import Conversation
from agent.runtime.chat_service import ChatService


def main() -> None:
    try:
        config = loadModel()
    except ModelLoadError as e:
        print(f"Configuration error: {e}", file=sys.stderr)
        sys.exit(1)

    try:
        client = LLMClient(config)
    except LLMError as e:
        print(f"Failed to initialize LLM client: {e}", file=sys.stderr)
        sys.exit(1)

    conversation = Conversation()
    chat_service = ChatService(conversation, client)

    while True:
        try:
            user_input = input("User> ")
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if user_input.strip() == "/exit":
            print("bye.")
            break

        if not user_input.strip():
            continue

        try:
            reply = chat_service.send(user_input)
            print(f"Assistant> {reply}")
        except LLMError as e:
            print(f"LLM request failed: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
