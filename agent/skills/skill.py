from dataclasses import dataclass, field


@dataclass
class Skill:
    """A reusable work method that enhances the agent loop context."""

    name: str
    description: str
    instructions: str = ""
    resources: list[str] = field(default_factory=list)  # Extra file paths
    templates: list[str] = field(default_factory=list)
    checklists: list[str] = field(default_factory=list)

    def toIndexEntry(self) -> dict[str, str]:
        """Return a lightweight index entry (name + description only)."""
        return {"name": self.name, "description": self.description}

    def toContextBlock(self) -> str:
        """Format the full skill as a context block for LLM."""
        parts = [
            f"## Skill: {self.name}",
            f"Description: {self.description}",
            "",
            "### Instructions",
            self.instructions,
        ]
        if self.resources:
            parts.append("\n### Resources")
            for r in self.resources:
                parts.append(f"- {r}")
        if self.checklists:
            parts.append("\n### Checklist")
            for c in self.checklists:
                parts.append(f"- {c}")
        return "\n".join(parts)
