"""Typed asynchronous i.sjtu.edu.cn (教务系统) tools - read-only."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from pydantic_ai import RunContext, ToolFailed
from pydantic_ai.toolsets import FunctionToolset

from agent.integrations.sjtu.JwxtClient import JwxtError, SEMESTER_CODES
from agent.runtime.RunDeps import PydanticRunDeps


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def _client(ctx: RunContext[PydanticRunDeps]) -> Any:
    client = ctx.deps.jwxt_client
    if client is None:
        raise ToolFailed("教务系统未配置;请打开 设置→认证 完成 jAccount 登录")
    return client


def _normalizeTerm(xnm: int, xqm: Any) -> tuple[int, int]:
    """Resolve the xqm input (1/2/summer or raw code 3/12/16) to a raw code."""
    semester = SEMESTER_CODES.get(str(xqm))
    if semester is None:
        semester = int(xqm)
    return int(xnm), semester


def buildAsyncJwxtToolset() -> FunctionToolset:
    """Read-only 教务系统 tools (timetable / grades)."""
    toolset = FunctionToolset(id="jwxt-async")

    @toolset.tool
    async def jwxt_get_timetable(
        ctx: RunContext[PydanticRunDeps], xnm: int, xqm: Any
    ) -> str:
        """Get the weekly timetable for an academic term from 教务系统 (i.sjtu.edu.cn 教学信息服务网,选课/课表).

        xnm = academic-year start (e.g. 2025); xqm = semester: 1, 2, or
        "summer" (or the raw code 3/12/16).
        """
        try:
            client = _client(ctx)
            year, code = _normalizeTerm(xnm, xqm)
            return _json(await asyncio.to_thread(client.getTimetable, year, code))
        except (JwxtError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error

    @toolset.tool
    async def jwxt_get_grades(
        ctx: RunContext[PydanticRunDeps], xnm: int, xqm: Any
    ) -> str:
        """Get grades for an academic term from 教务系统 (i.sjtu.edu.cn 教学信息服务网).

        xnm = academic-year start (e.g. 2025); xqm = semester: 1, 2, or
        "summer" (or the raw code 3/12/16).
        """
        try:
            client = _client(ctx)
            year, code = _normalizeTerm(xnm, xqm)
            return _json(await asyncio.to_thread(client.getGrades, year, code))
        except (JwxtError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error

    return toolset
