"""The ``/skill`` command family (README §9.6).

  /skill list                  -> list available skills           (result)
  /skill show <name>           -> show a skill's details          (result)
  /skill usage                 -> skill usage for current session (result)
  /skill <name> <task>         -> run a task with an explicit skill (SkillRunIntent)

list/show/usage execute directly in the Runtime and return a result.
``/skill <name> <task>`` emits a SkillRunIntent; the frontend fulfills it via
the existing ``/chat/stream`` flow with the ``skill`` field set. Explicit-skill
usage is recorded by the runner/session policy.
"""

from __future__ import annotations

from agent.UserMessages import LocalizedText, joinMessages

from app.runtime.commands.CommandModels import CommandOutcome, CommandParam, SkillRunIntent
from app.runtime.commands.SlashCommand import SlashCommand


def buildSkillCommands(skill_registry, repository) -> list[SlashCommand]:
    def _list(parsed) -> CommandOutcome:
        idx = skill_registry.index()
        if not idx:
            return CommandOutcome(kind="result", result={"title": LocalizedText('command.skills', "Skills (0)", count=0), "lines": [LocalizedText('command.noSkills', "(no skills)")]})
        lines = [
            f"{s['name']} - {s['display_name'] or s['name']}: {s['short_description'] or s['description']}"
            for s in idx
        ]
        return CommandOutcome(kind="result", result={"title": LocalizedText('command.skills', f"Skills ({len(idx)})", count=len(idx)), "lines": lines})

    def _show(parsed) -> CommandOutcome:
        if not parsed.positional:
            return CommandOutcome(kind="error", message=LocalizedText('command.usage', "Usage: /skill show <skill-name>", syntax='/skill show <skill-name>'))
        name = parsed.positional[0]
        skill = skill_registry.get(name)
        if skill is None:
            return CommandOutcome(kind="error", message=LocalizedText('command.skillUnknown', f"Unknown skill: {name}", name=name))
        lines = [
            skill.display_name or skill.name,
            skill.short_description or skill.description,
        ]
        if skill.instructions:
            ins = skill.instructions if len(skill.instructions) <= 300 else skill.instructions[:300] + "..."
            lines.append(ins)
        counts = [LocalizedText(f"command.{field}",f"{label}: {len(getattr(skill, field))}",count=len(getattr(skill,field))) for field, label in (
            ("resources", "Resources"), ("scripts", "Scripts"), ("references", "References"),
            ("assets", "Assets"), ("checklists", "Checklists"),
        ) if getattr(skill, field)]
        if counts:
            lines.append(joinMessages(counts))
        return CommandOutcome(kind="result", result={"title": LocalizedText('command.skill', f"Skill: {name}", name=name), "lines": lines})

    def _usage(parsed) -> CommandOutcome:
        sid = parsed.session_id
        if not sid:
            return CommandOutcome(kind="error", message=LocalizedText('command.sessionRequired', "No active session."))
        record = repository.getSync("session", sid)
        recs = record.skill_usage if record else []
        if not recs:
            return CommandOutcome(kind="result", result={"title": LocalizedText('command.skillUsage', "Skill usage (0)", count=0), "lines": [LocalizedText('command.noSkillUsage', "(no skill usage recorded this session)")]})
        lines = [LocalizedText("command.skillUsageRow",
            f"{r.get('skill_name', '?')}  [{r.get('source', '?')}]  {r.get('user_task', '')}",
            name=r.get("skill_name", "?"), task=r.get("user_task", ""),
            source={"code":f"command.source.{r['source']}","params":{}} if r.get("source") in {"explicit","autonomous"} else r.get("source","?")) for r in recs]
        return CommandOutcome(kind="result", result={"title": LocalizedText('command.skillUsage', f"Skill usage ({len(recs)})", count=len(recs)), "lines": lines})

    def _run(parsed) -> CommandOutcome:
        if len(parsed.positional) < 2:
            return CommandOutcome(kind="error", message=LocalizedText('command.usage', "Usage: /skill <skill-name> <task>", syntax='/skill <skill-name> <task>'))
        name = parsed.positional[0]
        task = " ".join(parsed.positional[1:]).strip()
        if not task:
            return CommandOutcome(kind="error", message=LocalizedText('command.usage', "Usage: /skill <skill-name> <task>", syntax='/skill <skill-name> <task>'))
        if skill_registry.get(name) is None:
            return CommandOutcome(kind="error", message=LocalizedText('command.skillUnknown', f"Unknown skill: {name}", name=name))
        return CommandOutcome(kind="intent", intent=SkillRunIntent(skill_name=name, task=task))

    return [
        SlashCommand("skill list", LocalizedText('command.description.skillList', "List available skills."), [], _list),
        SlashCommand(
            "skill show", LocalizedText('command.description.skillShow', "Show a skill's details."),
            [CommandParam("skill-name", flag="", description=LocalizedText('command.param.skillName', "Skill name."))],
            _show,
        ),
        SlashCommand("skill usage", LocalizedText('command.description.skillUsage', "Show skill usage for the current session."), [], _usage),
        SlashCommand(
            "skill", LocalizedText('command.description.skillRun', "Run a task with an explicit skill: /skill <name> <task>."),
            [
                CommandParam("skill-name", flag="", description=LocalizedText('command.param.skillName', "Skill name.")),
                CommandParam("task", flag="", description=LocalizedText('command.param.skillTask', "The task (quote if it has spaces).")),
            ],
            _run,
        ),
    ]
