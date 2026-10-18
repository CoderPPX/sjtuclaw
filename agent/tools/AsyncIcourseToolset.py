"""Typed asynchronous icourse163 (中国大学MOOC) tools - read-only."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from pydantic_ai import RunContext, ToolFailed
from pydantic_ai.toolsets import FunctionToolset

from agent.integrations.sjtu.IcourseClient import IcourseError, extractDeadlines
from agent.runtime.RunDeps import PydanticRunDeps


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def _client(ctx: RunContext[PydanticRunDeps]) -> Any:
    client = ctx.deps.icourse_client
    if client is None:
        raise ToolFailed("中国大学MOOC 未配置;请打开 设置→认证 完成登录")
    return client


def buildAsyncIcourseToolset() -> FunctionToolset:
    """Read-only 中国大学MOOC tools (my courses / quiz deadlines)."""
    toolset = FunctionToolset(id="icourse-async")

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def icourse_list_courses(
        ctx: RunContext[PydanticRunDeps],
        course_type: int = 1,
        page: int = 1,
    ) -> str:
        """List my learned courses on 中国大学MOOC (icourse163.org) (course_type 1=MOOC, 2=SPOC). 列出我的MOOC课程."""
        try:
            client = _client(ctx)
            return _json(await asyncio.to_thread(
                client.listCourses, int(course_type), max(1, int(page))
            ))
        except (IcourseError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def icourse_get_quiz_deadlines(
        ctx: RunContext[PydanticRunDeps],
        course_id: int,
        term_id: int,
        school_short_name: str,
    ) -> str:
        """Get pending quiz/test deadlines for one 中国大学MOOC (icourse163.org) course term. 查某门MOOC课的测验/考试DDL."""
        try:
            client = _client(ctx)
            detail = await asyncio.to_thread(
                client.getCourseTermDetail, int(course_id), int(term_id), school_short_name
            )
            deadlines = extractDeadlines(
                detail["course_id"], detail["term_id"], detail["chapters"]
            )
            return _json({"course_id": detail["course_id"], "deadlines": deadlines})
        except (IcourseError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def icourse_aggregate_deadlines(
        ctx: RunContext[PydanticRunDeps],
        course_types: str = "[1,2]",
    ) -> str:
        """Aggregate pending quiz/test deadlines across all 中国大学MOOC (icourse163.org) courses
        (course_types is a JSON list like \"[1,2]\"). 汇总所有MOOC课的测验/考试DDL."""
        try:
            client = _client(ctx)
            try:
                types = json.loads(course_types)
                if not isinstance(types, list):
                    raise ValueError
                types = [int(t) for t in types]
            except (ValueError, TypeError):
                raise ToolFailed("course_types 必须是 JSON 数字列表,如 [1,2]")
            all_deadlines: list[dict[str, Any]] = []
            errors: list[str] = []
            for course_type in types:
                for page in range(1, 10):
                    listing = await asyncio.to_thread(
                        client.listCourses, course_type, page
                    )
                    for item in listing["items"]:
                        course_id = item.get("course_id")
                        term_id = item.get("term_id")
                        school = item.get("school_short_name")
                        if not (course_id and term_id and school):
                            continue
                        try:
                            detail = await asyncio.to_thread(
                                client.getCourseTermDetail, course_id, term_id, school
                            )
                            all_deadlines.extend(extractDeadlines(
                                detail["course_id"], detail["term_id"], detail["chapters"]
                            ))
                        except IcourseError as error:
                            errors.append(str(error.message))
                    if len(listing["items"]) < 20:
                        break
            return _json({"deadlines": all_deadlines, "errors": errors})
        except IcourseError as error:
            raise ToolFailed(error.message) from error

    return toolset
