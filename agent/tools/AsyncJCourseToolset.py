"""Typed asynchronous course.sjtu.plus (选课社区) tools - read-only."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from pydantic_ai import RunContext, ToolFailed
from pydantic_ai.toolsets import FunctionToolset

from agent.integrations.sjtu.JCourseClient import JCourseError
from agent.runtime.RunDeps import PydanticRunDeps


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def _client(ctx: RunContext[PydanticRunDeps]) -> Any:
    client = ctx.deps.jcourse_client
    if client is None:
        raise ToolFailed("course.sjtu.plus 未配置;请打开 设置→认证 粘贴 API key 完成认证")
    return client


def buildAsyncJCourseToolset() -> FunctionToolset:
    """Read-only course.sjtu.plus tools (course search/detail/reviews/teachers)."""
    toolset = FunctionToolset(id="jcourse-async")

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def jcourse_whoami(ctx: RunContext[PydanticRunDeps]) -> str:
        """Verify which account the course.sjtu.plus (选课社区) API key belongs to."""
        try:
            return _json(await asyncio.to_thread(_client(ctx).getCurrentUser))
        except JCourseError as error:
            raise ToolFailed(error.message) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def jcourse_search_courses(
        ctx: RunContext[PydanticRunDeps],
        query: str,
        page_size: int = 20,
        page: int = 1,
    ) -> str:
        """Search courses on course.sjtu.plus (选课社区) by name/code/keyword. 搜索选课社区的课程(课程名/课程号/关键词)."""
        try:
            client = _client(ctx)
            return _json(await asyncio.to_thread(
                client.searchCourses, query, max(1, min(int(page_size), 20)), max(1, int(page))
            ))
        except (JCourseError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def jcourse_get_course_detail(
        ctx: RunContext[PydanticRunDeps], course_id: int
    ) -> str:
        """Get detailed course info from course.sjtu.plus (选课社区): rating, teachers, offered terms. 查某门课的教师、评分与开课学期."""
        try:
            client = _client(ctx)
            return _json(await asyncio.to_thread(client.getCourseDetail, int(course_id)))
        except (JCourseError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def jcourse_list_reviews(
        ctx: RunContext[PydanticRunDeps],
        course_id: int,
        order_by: str = "updated_at",
        page_size: int = 10,
        page: int = 1,
    ) -> str:
        """List student reviews of a course on course.sjtu.plus (选课社区). 查看某门课的学生评价/口碑."""
        try:
            client = _client(ctx)
            return _json(await asyncio.to_thread(
                client.listReviews, int(course_id), order_by,
                max(1, min(int(page_size), 20)), max(1, int(page)),
            ))
        except (JCourseError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def jcourse_search_facets(ctx: RunContext[PydanticRunDeps], query: str) -> str:
        """Get course.sjtu.plus (选课社区) search facet aggregation (credits/departments)."""
        try:
            client = _client(ctx)
            return _json(await asyncio.to_thread(client.searchCourseFacets, query))
        except (JCourseError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def jcourse_list_hot_courses(
        ctx: RunContext[PydanticRunDeps], page_size: int = 10
    ) -> str:
        """List weekly hot courses on course.sjtu.plus (选课社区)."""
        try:
            client = _client(ctx)
            return _json(await asyncio.to_thread(
                client.listHotCourses, max(1, min(int(page_size), 20))
            ))
        except (JCourseError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def jcourse_search_teachers(ctx: RunContext[PydanticRunDeps], query: str) -> str:
        """Search teachers on course.sjtu.plus (选课社区) by name, e.g. what courses a teacher offers. 按教师名搜索(如查某老师开设的课程)."""
        try:
            client = _client(ctx)
            return _json(await asyncio.to_thread(client.searchTeachers, query))
        except (JCourseError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error

    return toolset
