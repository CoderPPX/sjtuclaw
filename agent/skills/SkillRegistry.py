from __future__ import annotations

from pathlib import Path

from agent.skills.Skill import Skill
from agent.skills.SkillLoader import SkillLoader, SkillLoadError


class SkillRegistry:
    """Keep a lightweight skill index and load full content on selection."""

    def __init__(self, skill_loader: SkillLoader | None = None) -> None:
        self._loader: SkillLoader = skill_loader or SkillLoader()
        self._skills: dict[str, Skill] = {}
        self._loaded: dict[str, Skill] = {}
        self._scan()

    def _scan(self) -> None:
        for name in self._loader.skillNames():
            try:
                self._skills[name] = self._loader.loadMetadata(name)
            except SkillLoadError:
                continue

    def get(self, name: str) -> Skill | None:
        loaded = self._loaded.get(name)
        if loaded is not None:
            return loaded
        if name not in self._skills:
            return None
        try:
            loaded = self._loader.load(name)
        except SkillLoadError:
            return None
        self._loaded[name] = loaded
        return loaded

    def listAll(self) -> list[Skill]:
        return [skill for name in self._skills if (skill := self.get(name)) is not None]

    def index(self) -> list[dict[str, object]]:
        return [skill.toIndexEntry() for skill in self._skills.values()]

    def resolveResource(
        self,
        skill_name: str,
        resource_path: str,
        kind: str | None = None,
    ) -> Path:
        if skill_name not in self._skills:
            raise SkillLoadError(f"Skill not found: {skill_name}")
        return self._loader.resolveResource(skill_name, resource_path, kind)

    def skillDirectory(self, skill_name: str) -> Path:
        if skill_name not in self._skills:
            raise SkillLoadError(f"Skill not found: {skill_name}")
        return self._loader.skillDirectory(skill_name)
