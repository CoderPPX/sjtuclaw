"""SJTU authentication router - /auth/sjtu/*.

Drives the Settings->认证 UI entirely over plain HTTP (no Qt bridge):
  - GET  /auth/sjtu/status        per-site configured/valid (optional live probe)
  - POST /auth/sjtu/{site}/begin  login URL + capture domain for a browser site
  - POST /auth/sjtu/jcourse       validate + persist a pasted course.sjtu.plus key

Credential capture itself happens in the desktop embedded browser (Qt cookie
listener consumes the recipes); this router only serves data and persists
results.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from agent.integrations.sjtu.SjtuConfig import SjtuConfig, loadSjtuConfig, saveSjtuConfig
from agent.integrations.sjtu.CaptureRecipes import recipeForSite
from agent.integrations.sjtu.JCourseClient import JCourseClient, JCourseError
from agent.integrations.sjtu.IcourseClient import IcourseClient


class JCourseKeyPayload(BaseModel):
    api_key: str = ""


class AuthRouter:
    """Serves the SJTU authentication surface (stateless; reads config on demand)."""

    def __init__(self, sjtu_reloader: Any = None) -> None:
        self._sjtu_reloader = sjtu_reloader

    def createRouter(self) -> APIRouter:
        router = APIRouter(prefix="/auth/sjtu", tags=["sjtu-auth"])

        @router.get("/status")
        async def status(probe: bool = False) -> dict[str, Any]:
            config = loadSjtuConfig()
            result: dict[str, Any] = {
                "jcourse": {"configured": config.hasJCourse},
                "jwxt": {"configured": config.hasJwxt},
                "icourse": {"configured": config.hasIcourse},
                "my_sjtu": {"enabled": config.hasMysjtu},
            }
            if probe:
                # Live liveness checks where feasible (jwxt has no probe without
                # knowing the current term, so it stays configured-only).
                result["jcourse"]["valid"] = await self._probeJCourse(config)
                result["icourse"]["valid"] = await self._probeIcourse(config)
            return result

        @router.post("/{site}/begin")
        async def begin(site: str) -> dict[str, Any]:
            recipe = recipeForSite(site)
            if recipe is None:
                raise HTTPException(status_code=404, detail=f"未知站点: {site}")
            return {
                "site": recipe.site,
                "label": recipe.label,
                "login_url": recipe.login_url,
                "capture_domain": recipe.capture_domain_suffix,
            }

        @router.post("/jcourse")
        async def saveJCourse(payload: JCourseKeyPayload) -> dict[str, Any]:
            key = payload.api_key.strip()
            if not key or key.startswith("YOUR_"):
                raise HTTPException(status_code=400, detail="请粘贴有效的 jc_... API key")
            config = loadSjtuConfig()
            client = JCourseClient(key, config.jcourse.base_url)
            try:
                user = await asyncio.to_thread(client.getCurrentUser)
            except JCourseError as error:
                raise HTTPException(status_code=400, detail=error.message) from error
            finally:
                client.close()
            config.jcourse.api_key = key
            saveSjtuConfig(config)
            if self._sjtu_reloader is not None:
                # Hot-reload the runtime clients so the tools appear without a
                # process restart (Settings->认证 save must take effect now).
                try:
                    self._sjtu_reloader()
                except Exception:
                    pass
            return {"saved": True, "user": user}

        return router

    @staticmethod
    async def _probeJCourse(config: SjtuConfig) -> bool:
        if not config.hasJCourse:
            return False
        client = JCourseClient(config.jcourse.api_key, config.jcourse.base_url)
        try:
            await asyncio.to_thread(client.getCurrentUser)
            return True
        except JCourseError:
            return False
        finally:
            client.close()

    @staticmethod
    async def _probeIcourse(config: SjtuConfig) -> bool:
        if not config.hasIcourse:
            return False
        client = IcourseClient(config.icourse.cookies)
        try:
            await asyncio.to_thread(client.warmUp)
            return True
        except Exception:
            return False
        finally:
            client.close()
