import sys

from agent.providers.model_loader import loadModel, ModelLoadError
from agent.providers.llm_client import LLMClient, LLMError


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

    messages = [
        {"role": "user", "content": "你好，请介绍一下自己。"},
    ]

    try:
        reply = client.chat(messages)
        print(f"Assistant: {reply}")
    except LLMError as e:
        print(f"LLM request failed: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
