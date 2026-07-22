"""The ``/skill`` command family (README §9.6).

  /skill list                  -> list available skills           (result)
  /skill show <name>           -> show a skill's details          (result)
  /skill usage                 -> skill usage for current session (result)
  /skill <name> <task>         -> run a task with an explicit skill (SkillRunIntent)

list/show/usage execute directly in the Runtime and return a result.
``/skill <name> <task>`` emits a SkillRunIntent; the frontend fulfills it via
the existing ``/chat/stream`` flow with the ``skill`` field set (AgentRuntime
already supports an explicit skill_name). Explicit-skill usage is recorded by
AgentRuntime (source="explicit").
"""

from __future__ import annotations

from app.runtime.commands.CommandModels import CommandOutcome, CommandParam, SkillRunIntent
from app.runtime.commands.SlashCommand import SlashCommand


def buildSkillCommands(skill_registry, usage_tracker) -> list[SlashCommand]:
    def _list(parsed) -> CommandOutcome:
        idx = skill_registry.index()
        if not idx:
            return CommandOutcome(kind="result", result={"title": "Skills (0)", "lines": ["(no skills)"]})
        lines = [
            f"{s['name']} - {s['display_name'] or s['name']}: {s['short_description'] or s['description']}"
            for s in idx
        ]
        return CommandOutcome(kind="result", result={"title": f"Skills ({len(idx)})", "lines": lines})

    def _show(parsed) -> CommandOutcome:
        if not parsed.positional:
            return CommandOutcome(kind="error", message="Usage: /skill show <skill-name>")
        name = parsed.positional[0]
        skill = skill_registry.get(name)
        if skill is None:
            return CommandOutcome(kind="error", message=f"Unknown skill: {name}")
        lines = [
            f"name: {skill.display_name or skill.name}",
            f"id: {skill.name}",
            f"description: {skill.short_description or skill.description}",
        ]
        if skill.instructions:
            ins = skill.instructions if len(skill.instructions) <= 300 else skill.instructions[:300] + "..."
            lines.append("instructions: " + ins)
        if skill.resources:
            lines.append(f"resources: {len(skill.resources)}")
        if skill.scripts:
            lines.append(f"scripts: {len(skill.scripts)}")
        if skill.references:
            lines.append(f"references: {len(skill.references)}")
        if skill.assets:
            lines.append(f"assets: {len(skill.assets)}")
        if skill.checklists:
            lines.append(f"checklists: {len(skill.checklists)}")
        return CommandOutcome(kind="result", result={"title": f"Skill: {name}", "lines": lines})

    def _usage(parsed) -> CommandOutcome:
        sid = parsed.session_id
        if not sid:
            return CommandOutcome(kind="error", message="No active session - open a session first.")
        recs = usage_tracker.listForSession(sid)
        if not recs:
            return CommandOutcome(kind="result", result={"title": "Skill usage (0)", "lines": ["(no skill usage recorded this session)"]})
        lines = [f"{r.get('skill_name', '?')}  [{r.get('source', '?')}]  {r.get('user_task', '')}" for r in recs]
        return CommandOutcome(kind="result", result={"title": f"Skill usage ({len(recs)})", "lines": lines})

    def _run(parsed) -> CommandOutcome:
        if len(parsed.positional) < 2:
            return CommandOutcome(kind="error", message="Usage: /skill <skill-name> <task>")
        name = parsed.positional[0]
        task = " ".join(parsed.positional[1:]).strip()
        if not task:
            return CommandOutcome(kind="error", message="Usage: /skill <skill-name> <task>")
        if skill_registry.get(name) is None:
            return CommandOutcome(kind="error", message=f"Unknown skill: {name}")
        return CommandOutcome(kind="intent", intent=SkillRunIntent(skill_name=name, task=task))

    return [
        SlashCommand("skill list", "List available skills.", [], _list),
        SlashCommand(
            "skill show", "Show a skill's details.",
            [CommandParam("skill-name", flag="", description="Skill name.")],
            _show,
        ),
        SlashCommand("skill usage", "Show skill usage for the current session.", [], _usage),
        SlashCommand(
            "skill", "Run a task with an explicit skill: /skill <name> <task>.",
            [
                CommandParam("skill-name", flag="", description="Skill name."),
                CommandParam("task", flag="", description="The task (quote if it has spaces)."),
            ],
            _run,
        ),
    ]
