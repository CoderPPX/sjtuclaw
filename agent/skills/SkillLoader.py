from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from agent.skills.Skill import Skill


class SkillLoadError(Exception):
    """Raised when skill loading or resource resolution fails."""


SKILLS_ROOT = Path("skills")
_RESOURCE_DIRS = ("scripts", "references", "assets")


class SkillLoader:
    """Load Anthropic-style skills with lazily accessed bundled resources."""

    def __init__(self, skills_root: Path | None = None) -> None:
        self._skills_root = skills_root if skills_root is not None else SKILLS_ROOT

    def skillsRoot(self) -> Path:
        return self._skills_root

    def skillNames(self) -> list[str]:
        names: set[str] = set()
        if self._skills_root.is_dir():
            for path in self._skills_root.iterdir():
                if path.is_dir() and (path / "SKILL.md").is_file():
                    names.add(path.name)
        return sorted(names)

    def loadMetadata(self, skill_name: str) -> Skill:
        """Load only the frontmatter used by the always-on skill index."""
        skill_dir, content = self._readSkillFile(skill_name)
        meta, _ = self._parseFrontmatter(content, skill_dir / "SKILL.md")
        return self._buildSkill(
            skill_name, meta, interface=self._readInterface(skill_dir),
        )

    def load(self, skill_name: str) -> Skill:
        """Load instructions and relative resource paths for one skill."""
        skill_dir, content = self._readSkillFile(skill_name)
        meta, body = self._parseFrontmatter(content, skill_dir / "SKILL.md")
        resources, scripts, references, assets = self._scanResources(skill_dir)
        templates: list[str] = []
        checklists: list[str] = []
        for path in sorted(skill_dir.iterdir()):
            if not path.is_file() or path.name == "SKILL.md":
                continue
            if "template" in path.name.lower():
                templates.append(self._readLegacyText(path))
            elif "checklist" in path.name.lower():
                checklists.append(self._readLegacyText(path))
            resources.append(path.name)

        skill = self._buildSkill(
            skill_name, meta, body, self._readInterface(skill_dir),
        )
        skill.resources = sorted(set(resources))
        skill.scripts = scripts
        skill.references = references
        skill.assets = assets
        skill.templates = templates
        skill.checklists = checklists
        return skill

    def skillDirectory(self, skill_name: str) -> Path:
        normalized = PurePosixPath(skill_name.replace("\\", "/"))
        if normalized.is_absolute() or len(normalized.parts) != 1 or normalized.name != skill_name:
            raise SkillLoadError(f"Invalid skill name: {skill_name}")
        for root in (self._skills_root,):
            skill_dir = root / skill_name
            if skill_dir.is_dir() and (skill_dir / "SKILL.md").is_file():
                return skill_dir
        raise SkillLoadError(f"Skill not found: {skill_name}")

    def resolveResource(
        self,
        skill_name: str,
        resource_path: str,
        kind: str | None = None,
    ) -> Path:
        """Resolve an existing resource listed by the selected skill."""
        normalized = PurePosixPath(resource_path.replace("\\", "/"))
        if normalized.is_absolute() or not normalized.parts or ".." in normalized.parts:
            raise SkillLoadError(f"Invalid skill resource path: {resource_path}")
        relative = normalized.as_posix()
        skill = self.load(skill_name)
        allowed = skill.resources
        if kind is not None:
            if kind not in _RESOURCE_DIRS:
                raise SkillLoadError(f"Unknown skill resource kind: {kind}")
            allowed = getattr(skill, kind)
        if relative not in allowed:
            raise SkillLoadError(
                f"Resource not found in skill {skill_name}: {resource_path}"
            )
        path = self.skillDirectory(skill_name) / Path(*normalized.parts)
        if not path.is_file():
            raise SkillLoadError(
                f"Resource not found in skill {skill_name}: {resource_path}"
            )
        return path

    def _readSkillFile(self, skill_name: str) -> tuple[Path, str]:
        skill_dir = self.skillDirectory(skill_name)
        skill_md = skill_dir / "SKILL.md"
        try:
            return skill_dir, skill_md.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as e:
            raise SkillLoadError(f"Failed to read {skill_md}: {e}") from e

    def _buildSkill(
        self,
        directory_name: str,
        meta: dict[str, Any],
        instructions: str = "",
        interface: dict[str, str] | None = None,
    ) -> Skill:
        name = meta.get("name")
        description = meta.get("description")
        compatibility = meta.get("compatibility", "")
        if not isinstance(name, str) or not name.strip():
            raise SkillLoadError(f"Skill {directory_name} is missing frontmatter name")
        if name != directory_name:
            raise SkillLoadError(
                f"Skill directory {directory_name!r} does not match frontmatter name {name!r}"
            )
        if not isinstance(description, str) or not description.strip():
            raise SkillLoadError(f"Skill {directory_name} is missing frontmatter description")
        if not isinstance(compatibility, str):
            raise SkillLoadError(f"Skill {directory_name} compatibility must be a string")
        requires_integrations = self._stringList(meta.get("requires_integrations", []), "requires_integrations", directory_name)
        requires_capabilities = self._stringList(meta.get("requires_capabilities", []), "requires_capabilities", directory_name)
        optional_resources = self._stringList(meta.get("optional_resources", []), "optional_resources", directory_name)
        workflow_id = meta.get("workflow", "")
        if not isinstance(workflow_id, str):
            raise SkillLoadError(f"Skill {directory_name} workflow must be a string")
        ui = interface or {}
        return Skill(
            name=name,
            description=description.strip(),
            instructions=instructions,
            compatibility=compatibility.strip(),
            display_name=ui.get("display_name", "").strip(),
            short_description=ui.get("short_description", "").strip(),
            default_prompt=ui.get("default_prompt", "").strip(),
            requires_integrations=requires_integrations,
            requires_capabilities=requires_capabilities,
            optional_resources=optional_resources,
            workflow_id=workflow_id.strip(),
        )

    @staticmethod
    def _stringList(value: Any, field_name: str, skill_name: str) -> list[str]:
        """Normalize a YAML string or list of strings to a clean list."""
        if isinstance(value, str):
            value = [value]
        if value is None:
            return []
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise SkillLoadError(f"Skill {skill_name} {field_name} must be a string or list of strings")
        return [item.strip() for item in value if item.strip()]

    def _readInterface(self, skill_dir: Path) -> dict[str, str]:
        """Read optional agents/openai.yaml UI metadata."""
        path = skill_dir / "agents" / "openai.yaml"
        if not path.is_file():
            return {}
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, yaml.YAMLError) as e:
            raise SkillLoadError(f"Invalid UI metadata in {path}: {e}") from e
        if raw is None:
            return {}
        if not isinstance(raw, dict):
            raise SkillLoadError(f"UI metadata in {path} must be an object")
        interface = raw.get("interface", {})
        if not isinstance(interface, dict):
            raise SkillLoadError(f"interface in {path} must be an object")
        result: dict[str, str] = {}
        for key in ("display_name", "short_description", "default_prompt"):
            value = interface.get(key, "")
            if not isinstance(value, str):
                raise SkillLoadError(f"interface.{key} in {path} must be a string")
            result[key] = value
        return result

    def _scanResources(
        self,
        skill_dir: Path,
    ) -> tuple[list[str], list[str], list[str], list[str]]:
        by_kind: dict[str, list[str]] = {kind: [] for kind in _RESOURCE_DIRS}
        for kind in _RESOURCE_DIRS:
            resource_dir = skill_dir / kind
            if not resource_dir.is_dir():
                continue
            for path in sorted(resource_dir.rglob("*")):
                if path.is_file():
                    by_kind[kind].append(path.relative_to(skill_dir).as_posix())
        resources = [path for kind in _RESOURCE_DIRS for path in by_kind[kind]]
        return resources, by_kind["scripts"], by_kind["references"], by_kind["assets"]

    def _readLegacyText(self, path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as e:
            raise SkillLoadError(f"Failed to read legacy skill resource {path}: {e}") from e

    def _parseFrontmatter(
        self,
        content: str,
        path: Path,
    ) -> tuple[dict[str, Any], str]:
        lines = content.split("\n")
        if not lines or lines[0].strip() != "---":
            raise SkillLoadError(f"{path} is missing YAML frontmatter")
        end_idx = next(
            (index for index in range(1, len(lines)) if lines[index].strip() == "---"),
            -1,
        )
        if end_idx < 0:
            raise SkillLoadError(f"{path} has unterminated YAML frontmatter")
        try:
            raw_meta = yaml.safe_load("\n".join(lines[1:end_idx]))
        except yaml.YAMLError as e:
            raise SkillLoadError(f"Invalid YAML frontmatter in {path}: {e}") from e
        if not isinstance(raw_meta, dict):
            raise SkillLoadError(f"YAML frontmatter in {path} must be an object")
        body = "\n".join(lines[end_idx + 1:]).strip()
        return raw_meta, body
