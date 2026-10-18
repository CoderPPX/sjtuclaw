"""Typed asynchronous my.sjtu.edu.cn (交我办门户) tools - read-only stub.

The portal has no public API; browsing it requires the desktop embedded
browser bridge (Phase 2). Phase 1 tools report that clearly instead of
failing silently.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic_ai import RunContext, ToolFailed
from pydantic_ai.toolsets import FunctionToolset

from agent.integrations.sjtu.MysjtuBridge import MysjtuBridgeError
from agent.runtime.RunDeps import PydanticRunDeps


def _bridge(ctx: RunContext[PydanticRunDeps]) -> Any:
    bridge = ctx.deps.mysjtu_browser
    if bridge is None:
        raise ToolFailed("my.sjtu 门户未启用;在 config/sjtu.json 中设置 my_sjtu.enabled")
    return bridge


def buildAsyncMysjtuToolset() -> FunctionToolset:
    """my.sjtu portal tools (Phase 1 stub - desktop browser bridge pending)."""
    toolset = FunctionToolset(id="mysjtu-async")

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def mysjtu_browse(ctx: RunContext[PydanticRunDeps], url: str) -> str:
        """Browse a my.sjtu.edu.cn portal page and return its main text.

        Phase 1: returns a clear explanation that portal browsing needs the
        desktop embedded-browser bridge (not yet available).
        """
        try:
            return await _bridge(ctx).browse(url)
        except MysjtuBridgeError as error:
            raise ToolFailed(str(error)) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def mysjtu_status(ctx: RunContext[PydanticRunDeps]) -> str:
        """Explain the my.sjtu portal integration status (no API; bridge pending)."""
        bridge = _bridge(ctx)
        return json.dumps({
            "available": False,
            "portal": "my.sjtu.edu.cn",
            "reason": "门户无公开 API,内容为 Vue SPA 渲染",
            "requirement": "需要 SJTUClaw 桌面应用嵌入浏览器桥(后续版本提供)",
            "valid_urls": ["*.sjtu.edu.cn"],
            "bridge": bridge.__class__.__name__,
        }, ensure_ascii=False, indent=2)

    return toolset
