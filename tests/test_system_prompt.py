"""The system prompt ships with the code (agent/context/system_prompt.md).

It used to be config/system_prompt.md, editable from Settings. That cost the
project twice: a Settings save rewrote both files, so a failed GET followed by
one click emptied the prompt with nothing complaining; and the copy under
config/ silently lost the attachment and math sections that the template still
had. These tests keep the prompt whole and keep it out of the config surface.
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agent.context.ContextBuilder import SYSTEM_PROMPT_PATH, ContextBuilder  # noqa: E402
from agent.context.RuntimeConfig import RuntimeConfig  # noqa: E402

#: Backticked snake_case identifiers: tool names and their parameters.
_TOOLISH = re.compile(r"`([a-z][a-z0-9_]{2,})`")


def promptText() -> str:
    return SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")


def implementationCorpus() -> str:
    sources = list((PROJECT_ROOT / "agent" / "tools").rglob("*.py"))
    sources += list((PROJECT_ROOT / "gateway").rglob("*.py"))
    return "".join(path.read_text(encoding="utf-8", errors="ignore") for path in sources)


def test_the_prompt_ships_inside_the_package() -> None:
    assert SYSTEM_PROMPT_PATH.parent == (PROJECT_ROOT / "agent" / "context")
    assert not str(SYSTEM_PROMPT_PATH).startswith(str(PROJECT_ROOT / "config"))


def test_the_prompt_keeps_every_contract_that_once_dropped_out() -> None:
    text = promptText()
    # Each of these was missing from the live config copy at some point.
    assert "read_attachment" in text, "attachment guidance went missing"
    assert "$$...$$" in text, "the Web UI's math contract went missing"
    assert "approval mode 是 full" in text, "the homework boundary went missing"


def test_the_prompt_only_names_what_still_exists() -> None:
    corpus = implementationCorpus()
    missing = {
        name for name in _TOOLISH.findall(promptText()) if name not in corpus
    }
    assert missing == set(), "the prompt instructs about a tool that is gone"




def test_the_gateway_no_longer_exposes_the_prompt() -> None:
    from gateway.ConfigRouter import PersonalizeConfig

    assert set(PersonalizeConfig.model_fields) == {"soul"}
