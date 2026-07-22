"""Skills API: exposes the skill index (with UI metadata) to frontends."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from agent.skills.SkillRegistry import SkillRegistry


def createSkillRouter(skill_registry: SkillRegistry) -> APIRouter:
    router = APIRouter(prefix="/skills", tags=["skills"])

    @router.get("")
    async def listSkills() -> list[dict[str, Any]]:
        """Return the lightweight skill index (name/display_name/short_description/default_prompt)."""
        return skill_registry.index()

    return router
