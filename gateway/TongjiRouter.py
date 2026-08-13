"""TJUclaw workbench endpoints for course planning, Canvas, and web research."""

from __future__ import annotations

from typing import Any, Callable
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from agent.integrations.canvas import CanvasClient, CanvasError
from agent.integrations.canvas.CanvasConfig import (
    CanvasConfig, CanvasConfigError, loadCanvasConfig, saveCanvasConfig,
)
from agent.integrations.tongji import TongjiCourseService
from agent.integrations.tongji.TongjiCourseService import TongjiCourseError
from agent.integrations.web import PublicWebClient, WebResearchError


class CoursePlanRequest(BaseModel):
    major: str = Field(min_length=1, max_length=80)
    year: int = Field(ge=1900, le=2100)
    limit: int = Field(default=12, ge=1, le=30)


class CanvasConfigRequest(BaseModel):
    base_url: str = Field(default="https://canvas.tongji.edu.cn", min_length=8, max_length=300)
    token: str = Field(min_length=1, max_length=2000)


class WebSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=300)
    limit: int = Field(default=6, ge=1, le=10)


class WebReadRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2000)
    max_chars: int = Field(default=12000, ge=1000, le=20000)


def _canvasPublicConfig() -> dict[str, Any]:
    try:
        config = loadCanvasConfig()
    except CanvasConfigError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {
        "base_url": config.base_url,
        "configured": config.hasToken,
        "tutorial": {
            "steps": [
                "登录同济 Canvas，进入 Account（账户）→ Settings（设置）。",
                "在 Approved Integrations（已批准的集成）中选择 + New Access Token。",
                "复制生成的 token 到 TJUclaw；token 仅保存在本机 config/canvas.json。",
                "保存后点击“连接并读取概览”；若要让聊天 Agent 调用 Canvas 工具，请重启应用。",
            ],
            "api_base_hint": "通常为 https://canvas.tongji.edu.cn；如学校页面显示其他 Canvas 域名，请以该地址为准。",
        },
    }


def _validCanvasUrl(value: str) -> str:
    clean = value.strip().rstrip("/")
    parsed = urlparse(clean)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("Canvas 地址必须是完整的 https URL")
    return clean


def createTongjiRouter(
    course_service: TongjiCourseService | None = None,
    web_client: PublicWebClient | None = None,
    canvas_factory: Callable[[str, str], CanvasClient] = CanvasClient,
) -> APIRouter:
    """Create the UI API without exposing any stored Canvas secret."""
    router = APIRouter(prefix="/tongji", tags=["tongji"])
    courses = course_service or TongjiCourseService()
    web = web_client or PublicWebClient()

    @router.get("/course/sources")
    async def courseSources() -> dict[str, str]:
        return {
            "directory_url": courses.DIRECTORY_URL,
            "community_url": courses.COMMUNITY_URL,
            "notice": "公开社区用于选课信息参考；最终选课须在同济官方系统确认。",
        }

    @router.post("/course/plan")
    async def coursePlan(payload: CoursePlanRequest) -> dict[str, Any]:
        try:
            return courses.search(payload.major, payload.year, payload.limit)
        except TongjiCourseError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/canvas/config")
    async def canvasConfig() -> dict[str, Any]:
        return _canvasPublicConfig()

    @router.put("/canvas/config")
    async def updateCanvasConfig(payload: CanvasConfigRequest) -> dict[str, Any]:
        try:
            base_url = _validCanvasUrl(payload.base_url)
            saveCanvasConfig(CanvasConfig(base_url=base_url, token=payload.token.strip()))
        except (CanvasConfigError, OSError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, **_canvasPublicConfig()}

    @router.get("/canvas/dashboard")
    async def canvasDashboard() -> dict[str, Any]:
        try:
            config = loadCanvasConfig()
            if not config.hasToken:
                raise HTTPException(status_code=400, detail="请先保存 Canvas API token")
            client = canvas_factory(config.base_url, config.token)
            try:
                return {"courses": client.listCourses(), "todo": client.getTodo()}
            finally:
                client.close()
        except CanvasConfigError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        except CanvasError as exc:
            raise HTTPException(status_code=502, detail=exc.message) from exc

    def _canvasClient() -> CanvasClient:
        """Open the locally configured Canvas connection for one UI request."""
        try:
            config = loadCanvasConfig()
        except CanvasConfigError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        if not config.hasToken:
            raise HTTPException(status_code=400, detail="请先保存 Canvas API token")
        return canvas_factory(config.base_url, config.token)

    @router.get("/canvas/courses")
    async def canvasCourses() -> dict[str, Any]:
        """List courses for the Canvas terminal without disclosing its token."""
        client = _canvasClient()
        try:
            return {"courses": client.listCourses()}
        except CanvasError as exc:
            raise HTTPException(status_code=502, detail=exc.message) from exc
        finally:
            client.close()

    @router.get("/canvas/courses/{course_id}/assignments")
    async def canvasAssignments(course_id: int) -> dict[str, Any]:
        client = _canvasClient()
        try:
            return {"assignments": client.listAssignments(course_id)}
        except CanvasError as exc:
            raise HTTPException(status_code=502, detail=exc.message) from exc
        finally:
            client.close()

    @router.get("/canvas/courses/{course_id}/assignments/{assignment_id}")
    async def canvasAssignmentDetail(course_id: int, assignment_id: int) -> dict[str, Any]:
        client = _canvasClient()
        try:
            return {"assignment": client.getAssignmentDetail(course_id, assignment_id)}
        except CanvasError as exc:
            raise HTTPException(status_code=502, detail=exc.message) from exc
        finally:
            client.close()

    @router.post("/web/search")
    async def webSearch(payload: WebSearchRequest) -> dict[str, Any]:
        try:
            return {"results": web.search(payload.query, payload.limit)}
        except WebResearchError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @router.post("/web/read")
    async def webRead(payload: WebReadRequest) -> dict[str, str]:
        try:
            return web.readPage(payload.url, payload.max_chars)
        except WebResearchError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return router
