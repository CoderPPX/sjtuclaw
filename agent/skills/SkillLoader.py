from typing import Any
from pathlib import Path
import yaml

from agent.skills.Skill import Skill


class SkillLoadError(Exception):
    """Raised when skill loading fails."""
    pass


SKILLS_ROOT = Path("skills")


class SkillLoader:
    """Loads full skill content from skills/ directory.

    Each skill is a subdirectory containing a SKILL.md file with
    YAML frontmatter for name/description and markdown body for instructions.
    """

    def load(self, skill_name: str) -> Skill:
        """Load a single skill by name."""
        skill_dir = SKILLS_ROOT / skill_name
        if not skill_dir.is_dir():
            raise SkillLoadError(f"Skill not found: {skill_name}")

        skill_md = skill_dir / "SKILL.md"
        if not skill_md.exists():
            raise SkillLoadError(f"SKILL.md not found in {skill_name}")

        content = skill_md.read_text(encoding="utf-8")

        # Parse YAML frontmatter
        meta, body = self._parseFrontmatter(content)

        name = meta.get("name", skill_name)
        description = meta.get("description", "")

        # Load additional resources
        resources: list[str] = []
        templates: list[str] = []
        checklists: list[str] = []

        for f in sorted(skill_dir.iterdir()):
            if f.name == "SKILL.md":
                continue
            if f.is_file():
                if "template" in f.name.lower():
                    templates.append(f.read_text(encoding="utf-8"))
                elif "checklist" in f.name.lower():
                    checklists.append(f.read_text(encoding="utf-8"))
                else:
                    resources.append(f.read_text(encoding="utf-8"))

        return Skill(
            name=name,
            description=description,
            instructions=body,
            resources=[f.name for f in skill_dir.iterdir() if f.name != "SKILL.md"],
            templates=templates,
            checklists=checklists,
        )

    def _parseFrontmatter(self, content: str) -> tuple[dict[str, Any], str]:
        """Parse YAML frontmatter from markdown content."""
        lines = content.split("\n")
        if lines and lines[0].strip() == "---":
            end_idx = -1
            for i in range(1, len(lines)):
                if lines[i].strip() == "---":
                    end_idx = i
                    break
            if end_idx > 0:
                try:
                    meta = yaml.safe_load("\n".join(lines[1:end_idx]))
                    body = "\n".join(lines[end_idx + 1:]).strip()
                    return (meta or {}), body
                except yaml.YAMLError:
                    pass
        return {}, content
