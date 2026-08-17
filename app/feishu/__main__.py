"""SJTUClaw Feishu bot entry point. Run with ``python -m app.feishu``.

Builds the shared Runtime, loads config/feishu.json, puts approval in
unattended auto-approve mode (v1; the bot cannot render approval popups), and
starts the Feishu long-connection bot. No public IP / tunnel is needed.
"""

from __future__ import annotations

import argparse
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from app.runtime import (  # noqa: E402
    buildRuntime, getApprovalManager, getAttachmentIndex,
    getChatManager,
    getPydanticRunner, getSchedulerManager,
)
from app.feishu.FeishuBot import FeishuBot  # noqa: E402
from app.feishu.FeishuConfig import loadFeishuConfig  # noqa: E402


def parseArgs(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="app.feishu", description="SJTUClaw Feishu bot")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    parseArgs(argv if argv is not None else sys.argv[1:])

    buildRuntime(interactive=False)
    scheduler_manager = getSchedulerManager()
    scheduler_manager.startStandaloneLoop()

    # Chat still filters workspace/file/shell/skill tools. Full mode applies to
    # allowed write tools such as Shuiyuan actions.
    am = getApprovalManager()
    am.interactive = False
    am.setPermissionMode("full")

    config = loadFeishuConfig()
    bot = FeishuBot(
        config,
        getChatManager(),
        getAttachmentIndex(),
        pydantic_runner=getPydanticRunner(),
        scheduler_manager=scheduler_manager,
    )
    print(
        "SJTUClaw Feishu bot starting (long-connection; no public IP needed). "
        "Context: Chat (no workspace/file/shell tools). "
        "Approvals: auto (full mode). Ctrl+C to stop.",
        file=sys.stderr,
    )
    bot.run()


if __name__ == "__main__":
    main()
