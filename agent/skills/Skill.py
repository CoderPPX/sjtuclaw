from dataclasses import dataclass, field


@dataclass
class Skill:
    """A reusable work method that enhances the agent loop context."""

    name: str
    description: str
    instructions: str = ""
    compatibility: str = ""
    display_name: str = ""
    short_description: str = ""
    default_prompt: str = ""
    resources: list[str] = field(default_factory=list)
    scripts: list[str] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    assets: list[str] = field(default_factory=list)
    templates: list[str] = field(default_factory=list)
    checklists: list[str] = field(default_factory=list)

    def toIndexEntry(self) -> dict[str, str]:
        """Return lightweight routing and UI metadata."""
        return {
            "name": self.name,
            "description": self.description,
            "display_name": self.display_name or self.name,
            "short_description": self.short_description or self.description,
            "default_prompt": self.default_prompt,
        }

    def toContextBlock(self) -> str:
        """Format the full skill as a context block for LLM."""
        parts = [
            f"## Skill: {self.name}",
            f"Description: {self.description}",
        ]
        if self.compatibility:
            parts.append(f"Compatibility: {self.compatibility}")
        parts.extend(["", "### Instructions", self.instructions])
        if self.resources:
            parts.append("\n### Bundled resources (load on demand)")
            parts.extend(f"- {resource}" for resource in self.resources)
            parts.append(
                "Use read_skill_resource for references/assets and "
                "run_skill_script for scripts when the instructions require them."
            )
        if self.templates:
            parts.append("\n### Legacy templates")
            parts.extend(self.templates)
        if self.checklists:
            parts.append("\n### Legacy checklists")
            parts.extend(self.checklists)
        return "\n".join(parts)
