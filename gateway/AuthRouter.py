"""SJTU authentication router - /auth/sjtu/*.

Drives the Settings->认证 UI entirely over plain HTTP (no Qt bridge):
  - GET  /auth/sjtu/status        per-site configured/valid (optional live probe)
  - POST /auth/sjtu/{site}/begin  login URL + capture domain for a browser site
  - POST /auth/sjtu/jcourse       validate + persist a pasted course.sjtu.plus key

Cookie capture uses the desktop browser. Shuiyuan uses a process-local RSA
User API Key flow shared with the standalone app; credentials never enter
HTTP responses.
"""

from __future__ import annotations

from agent.UserMessages import LocalizedText, errorText

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from agent.integrations.sjtu.SjtuConfig import SjtuConfig, loadSjtuConfig, updateSjtuConfig
from agent.integrations.sjtu.CaptureRecipes import recipeForSite
from agent.integrations.sjtu.JCourseClient import JCourseClient, JCourseError
from agent.integrations.sjtu.IcourseClient import IcourseClient
from agent.integrations.sjtu.JwxtClient import probeJwxtSession
from agent.integrations.shuiyuan.ShuiyuanAuth import ShuiyuanAuth, ShuiyuanAuthError
from agent.integrations.shuiyuan.ShuiyuanConfig import ShuiyuanConfigError


class ShuiyuanCancelPayload(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)


class ShuiyuanCompletePayload(ShuiyuanCancelPayload):
    encrypted_payload: str = Field(min_length=1, max_length=16384)


class JCourseKeyPayload(BaseModel):
    api_key: str = ""


class AuthRouter:
    """Serves authentication with isolated, expiring Shuiyuan authorization requests."""

    def __init__(self, sjtu_reloader: Any = None, login_opener: Any = None, login_closer: Any = None,
                 shuiyuan_reloader: Any = None) -> None:
        self._shuiyuan_auth = ShuiyuanAuth(shuiyuan_reloader)
        self._sjtu_reloader = sjtu_reloader
        #: Optional zero-arg getter returning the desktop login-window opener
        #: (or None). Late-bound: the desktop shell registers after the router
        #: is built. The opener receives the site id and must marshal itself
        #: to the Qt main thread.
        self._login_opener = login_opener
        self._login_closer = login_closer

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
                "shuiyuan": await self._shuiyuanStatus(probe),
            }
            if probe:
                # Live liveness checks where feasible.
                result["jcourse"]["valid"] = await self._probeJCourse(config)
                result["jwxt"]["valid"] = await self._probeJwxt(config)
                result["icourse"]["valid"] = await self._probeIcourse(config)
            return result

        @router.post("/shuiyuan/complete")
        async def completeShuiyuan(payload: ShuiyuanCompletePayload) -> dict[str, bool]:
            try:
                return await asyncio.to_thread(self._shuiyuan_auth.complete, payload.request_id, payload.encrypted_payload)
            except (ShuiyuanAuthError, ShuiyuanConfigError) as error:
                raise HTTPException(status_code=getattr(error,"status_code",400), detail=errorText(error)) from error

        @router.post("/{site}/begin")
        async def begin(site: str) -> dict[str, Any]:
            if site == "shuiyuan":
                try:
                    return await asyncio.to_thread(self._shuiyuan_auth.begin)
                except (ShuiyuanAuthError, ShuiyuanConfigError) as error:
                    raise HTTPException(status_code=getattr(error,"status_code",400), detail=errorText(error)) from error
            recipe = recipeForSite(site)
            if recipe is None:
                raise HTTPException(status_code=404, detail=LocalizedText('errors.auth.unknownSite', f"未知站点: {site}"))
            payload = {
                "site": recipe.site,
                "label": recipe.label,
                "login_url": recipe.login_url,
                "capture_domain": recipe.capture_domain_suffix,
            }
            opener = self._login_opener() if callable(self._login_opener) else None
            if opener is not None:
                # Desktop mode: pop the embedded login window instead of the
                # in-page iframe (third-party cookies make iframe login
                # unreliable); the SPA skips the iframe when dialog=true.
                try:
                    opener(site)
                    payload["dialog"] = True
                except Exception as error:
                    raise HTTPException(status_code=503, detail=LocalizedText('errors.auth.openFailed', "Couldn't open the sign-in window.")) from error
            return payload

        @router.post("/{site}/cancel")
        async def cancel(site: str, payload: ShuiyuanCancelPayload | None = None) -> dict[str, bool]:
            if site == "shuiyuan":
                if payload is None:
                    raise HTTPException(status_code=422, detail=LocalizedText('errors.auth.missingRequest', "Missing sign-in request."))
                return self._shuiyuan_auth.cancel(payload.request_id)
            if recipeForSite(site) is None:
                raise HTTPException(status_code=404, detail=LocalizedText('errors.auth.unknownSite', f"未知站点: {site}"))
            closer = self._login_closer() if callable(self._login_closer) else None
            if closer is not None:
                try:
                    closer(site)
                except Exception as error:
                    raise HTTPException(status_code=503, detail=LocalizedText('errors.auth.closeFailed', "Couldn't close the sign-in window.")) from error
            return {"cancelled": True}

        @router.post("/jcourse")
        async def saveJCourse(payload: JCourseKeyPayload) -> dict[str, Any]:
            key = payload.api_key.strip()
            if not key or key.startswith("YOUR_"):
                raise HTTPException(status_code=400, detail=LocalizedText('errors.auth.keyRequired', "请粘贴有效的 jc_... API key"))
            config = loadSjtuConfig()
            client = JCourseClient(key, config.jcourse.base_url)
            try:
                user = await asyncio.to_thread(client.getCurrentUser)
            except JCourseError as error:
                raise HTTPException(status_code=400, detail=error.message) from error
            finally:
                client.close()
            def applyKey(latest: SjtuConfig) -> None:
                latest.jcourse.api_key = key
            await asyncio.to_thread(updateSjtuConfig, applyKey)
            if self._sjtu_reloader is not None:
                # Hot-reload the runtime clients so the tools appear without a
                # process restart (Settings->认证 save must take effect now).
                try:
                    await asyncio.to_thread(self._sjtu_reloader)
                except Exception:
                    pass
            return {"saved": True, "user": user}

        return router

    async def _shuiyuanStatus(self, probe: bool) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(self._shuiyuan_auth.status, probe)
        except ShuiyuanConfigError as error:
            raise HTTPException(status_code=400, detail=errorText(error)) from error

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
    async def _probeJwxt(config: SjtuConfig) -> bool:
        if not config.hasJwxt:
            return False
        return await asyncio.to_thread(probeJwxtSession, config.jwxt.cookies)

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
