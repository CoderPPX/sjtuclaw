from agent.skills.skill import Skill
from agent.skills.skill_loader import SkillLoader, SkillLoadError


class SkillRegistry:
    """Registry of all available skills.

    Scans the skills/ directory and loads skill metadata.
    Does NOT load full skill content until explicitly requested.
    """

    def __init__(self, skill_loader: SkillLoader | None = None) -> None:
        self._loader: SkillLoader = skill_loader or SkillLoader()
        self._skills: dict[str, Skill] = {}
        self._loaded: dict[str, Skill] = {}
        self._scan()

    def _scan(self) -> None:
        """Scan skills/ directory and build lightweight index."""
        from agent.skills.skill_loader import SKILLS_ROOT
        if not SKILLS_ROOT.is_dir():
            return
        for d in sorted(SKILLS_ROOT.iterdir()):
            if d.is_dir() and (d / "SKILL.md").exists():
                try:
                    skill = self._loader.load(d.name)
                    self._skills[d.name] = skill
                except SkillLoadError:
                    pass

    def get(self, name: str) -> Skill | None:
        """Get a skill by name (loads full content)."""
        # Return cached full load if available
        if name in self._loaded:
            return self._loaded[name]

        # Load full content
        if name in self._skills:
            return self._skills[name]

        # Try loading fresh
        try:
            skill = self._loader.load(name)
            self._skills[name] = skill
            return skill
        except SkillLoadError:
            return None

    def listAll(self) -> list[Skill]:
        """List all skills (full content)."""
        return list(self._skills.values())

    def index(self) -> list[dict[str, str]]:
        """Return lightweight index: name + description only."""
        return [s.toIndexEntry() for s in self._skills.values()]
