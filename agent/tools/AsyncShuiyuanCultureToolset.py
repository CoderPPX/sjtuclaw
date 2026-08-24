"""Read-only Shuiyuan culture lookup for the PydanticAI Chat harness."""

from __future__ import annotations

from pathlib import Path

from pydantic_ai import ToolFailed
from pydantic_ai.toolsets import FunctionToolset


CULTURE_GUIDE_PATH = Path("skills/shuiyuan/references/culture-guide.md")
_MAX_TERM_LENGTH = 200
_DEFAULT_MAX_CHARS = 4000
_MAX_CHARS = 12000


def _sections(markdown: str) -> list[str]:
    sections: list[str] = []
    current: list[str] = []
    for line in markdown.splitlines():
        if line.startswith("## ") and current:
            sections.append("\n".join(current).strip())
            current = []
        current.append(line)
    if current:
        sections.append("\n".join(current).strip())
    return [section for section in sections if section]


def readShuiyuanCulture(term: str, max_chars: int = _DEFAULT_MAX_CHARS) -> str:
    """Return bounded culture-guide excerpts matching a Shuiyuan term."""
    normalized = str(term).strip()
    if not normalized:
        raise ToolFailed("term is required")
    if len(normalized) > _MAX_TERM_LENGTH:
        raise ToolFailed(f"term must be at most {_MAX_TERM_LENGTH} characters")
    try:
        markdown = CULTURE_GUIDE_PATH.read_text(encoding="utf-8")
    except OSError as error:
        raise ToolFailed(f"Shuiyuan culture guide is unavailable: {error}") from error

    matches = [
        section for section in _sections(markdown)
        if normalized.casefold() in section.casefold()
    ]
    limit = max(256, min(int(max_chars), _MAX_CHARS))
    if not matches:
        return f"No Shuiyuan culture-guide entry matched {normalized!r}."
    result = "\n\n".join(matches)
    if len(result) > limit:
        result = result[:limit].rstrip() + "\n…[culture guide excerpt truncated]"
    return result


def buildAsyncShuiyuanCultureToolset() -> FunctionToolset:
    toolset = FunctionToolset(id="shuiyuan-culture-async")

    @toolset.tool_plain
    def read_shuiyuan_culture(
        term: str,
        max_chars: int = _DEFAULT_MAX_CHARS,
    ) -> str:
        """Explain an unfamiliar Shuiyuan slang term, meme, emoji, or context."""
        return readShuiyuanCulture(term, max_chars)

    return toolset
