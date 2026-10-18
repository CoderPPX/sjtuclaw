"""The ``/task`` command family - manage scheduled tasks by name.

Tasks are owner-scoped (session or chat); these commands operate on the active
owner from the dispatch context (``parsed.session_id`` + ``parsed.context_type``).
They execute directly in the Runtime (resolve calls SchedulerManager) and return
a ``CommandOutcome(kind="result")`` through ``/commands/dispatch``.

  /task add <name> --cron "<expr>" <prompt>   -> recurring cron task
  /task add <name> --at "<iso>" <prompt>      -> one-shot task
  /task list                                   -> list this owner's tasks (name + id)
  /task delete <name>                          -> delete by name (default)
  /task delete --id <id>                       -> delete by id instead
"""

from __future__ import annotations

from agent.UserMessages import LocalizedText, errorText

from app.runtime.commands.CommandModels import CommandOutcome, CommandParam
from app.runtime.commands.SlashCommand import SlashCommand


def buildTaskCommands(scheduler_manager) -> list[SlashCommand]:
    def _owner(parsed) -> tuple[str | None, str]:
        owner_id = parsed.session_id
        if not owner_id:
            return None, "session"
        return owner_id, parsed.context_type or "session"

    def _owned(tasks, owner_id: str, owner_type: str):
        return [t for t in tasks if t.sessionId == owner_id and t.ownerType == owner_type]

    def _schedule(t) -> str:
        return t.cronExpression or t.runAt or ""

    def _add(parsed) -> CommandOutcome:
        owner_id, owner_type = _owner(parsed)
        if not owner_id:
            return CommandOutcome(kind="error", message=LocalizedText('tasks.ownerRequired', "Start a session/chat first."))
        if len(parsed.positional) < 2:
            return CommandOutcome(
                kind="error",
                message=LocalizedText('command.usage', 'Usage: /task add <name> --cron "<expr>" <prompt>  (or --at "<iso>")', syntax='/task add <name> --cron <expr> / --at <iso> <prompt>'),
            )
        name = parsed.positional[0]
        prompt = " ".join(parsed.positional[1:]).strip()
        if not prompt:
            return CommandOutcome(kind="error", message=LocalizedText('command.promptRequired', "A prompt is required."))
        cron = (parsed.args.get("cron") or "").strip()
        run_at = (parsed.args.get("at") or "").strip()
        if not cron and not run_at:
            return CommandOutcome(kind="error", message=LocalizedText('command.scheduleRequired', 'Provide --cron "<expr>" or --at "<iso>".'))
        if cron and run_at:
            return CommandOutcome(kind="error", message=LocalizedText('command.scheduleExclusive', "Provide --cron OR --at, not both."))
        try:
            t = scheduler_manager.createTask(
                session_id=owner_id, name=name, prompt=prompt,
                cron_expression=cron or None, run_at=run_at or None,
                owner_type=owner_type,
            )
        except ValueError as e:
            return CommandOutcome(kind="error", message=errorText(e,"command.failed"))
        return CommandOutcome(
            kind="result",
            result={"title": LocalizedText('command.taskAdded', "Task added"), "lines": [f"{t.name}  {t.taskId}  {_schedule(t)}"]},
        )

    def _list(parsed) -> CommandOutcome:
        owner_id, owner_type = _owner(parsed)
        if not owner_id:
            return CommandOutcome(kind="error", message=LocalizedText('tasks.ownerRequired', "Start a session/chat first."))
        tasks = _owned(scheduler_manager.listTasks(), owner_id, owner_type)
        if not tasks:
            return CommandOutcome(kind="result", result={"title": LocalizedText('command.tasks', "Tasks (0)", count=0), "lines": [LocalizedText('command.noTasks', "(no tasks)")]})
        lines = [LocalizedText("command.taskRow",f"{t.name}  {t.taskId}  {_schedule(t)}  {t.status}",name=t.name,id=t.taskId,schedule=_schedule(t),status={"code":f"tasks.status.{t.status}","params":{}}) for t in tasks]
        return CommandOutcome(kind="result", result={"title": LocalizedText('command.tasks', f"Tasks ({len(tasks)})", count=len(tasks)), "lines": lines})

    def _delete(parsed) -> CommandOutcome:
        owner_id, owner_type = _owner(parsed)
        if not owner_id:
            return CommandOutcome(kind="error", message=LocalizedText('tasks.ownerRequired', "Start a session/chat first."))
        # --id overrides: delete by id. Otherwise the positional is a name.
        tid = (parsed.args.get("id") or "").strip()
        if tid:
            task = scheduler_manager.getTask(tid)
            if task is None:
                return CommandOutcome(kind="error", message=LocalizedText('command.taskIdMissing', f"No task with id: {tid}", id=tid))
            scheduler_manager.deleteTask(tid)
            return CommandOutcome(
                kind="result", result={"title": LocalizedText('command.taskDeleted', "Task deleted"), "lines": [task.name]},
            )
        if not parsed.positional:
            return CommandOutcome(
                kind="error", message=LocalizedText('command.usage', "Usage: /task delete <name>  (or /task delete --id <id>)", syntax='/task delete <name> / --id <id>'),
            )
        name = parsed.positional[0]
        matches = [t for t in _owned(scheduler_manager.listTasks(), owner_id, owner_type) if t.name == name]
        if not matches:
            return CommandOutcome(kind="error", message=LocalizedText('command.taskMissing', f"No task named: {name}", name=name))
        if len(matches) > 1:
            choices = "\n".join(f"{t.taskId}  {_schedule(t)}  {t.prompt}" for t in matches)
            return CommandOutcome(
                kind="error",
                message=LocalizedText('command.taskAmbiguous', f"Multiple tasks named '{name}'; use --id:\n{choices}", name=name, choices=choices),
            )
        t = matches[0]
        scheduler_manager.deleteTask(t.taskId)
        return CommandOutcome(
            kind="result", result={"title": LocalizedText('command.taskDeleted', "Task deleted"), "lines": [t.name]},
        )

    return [
        SlashCommand(
            "task add", LocalizedText('command.description.taskAdd', "Add a scheduled task (cron or one-shot)."),
            [
                CommandParam("name", flag="", description=LocalizedText('command.param.taskName', "Task name (first token).")),
                CommandParam("cron", flag="--cron", description=LocalizedText('command.param.cron', 'Cron expression, e.g. "*/5 * * * *".')),
                CommandParam("at", flag="--at", description=LocalizedText('command.param.at', 'One-shot ISO datetime, e.g. "2026-12-25T09:00:00+08:00".')),
                CommandParam("prompt", flag="", description=LocalizedText('command.param.prompt', "Prompt to run (rest of the line).")),
            ],
            _add,
        ),
        SlashCommand("task list", LocalizedText('command.description.taskList', "List this session/chat's tasks."), [], _list),
        SlashCommand(
            "task delete", LocalizedText('command.description.taskDelete', "Delete a task by name (or by id with --id)."),
            [
                CommandParam("name", flag="", description=LocalizedText('command.param.taskNameDefault', "Task name (default).")),
                CommandParam("id", flag="--id", description=LocalizedText('command.param.taskId', "Delete by task id instead of name.")),
            ],
            _delete,
        ),
    ]
