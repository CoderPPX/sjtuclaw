"""The ``/task`` command family - manage scheduled tasks by name.

Tasks are owner-scoped (session or chat); these commands operate on the active
owner from the dispatch context (``parsed.session_id`` + ``parsed.context_type``).
They execute directly in the Runtime (resolve calls SchedulerManager) and return
a ``CommandOutcome(kind="result")``, shared by the web UI slash popup and the
CLI via ``/commands/dispatch`` - no new router needed.

  /task add <name> --cron "<expr>" <prompt>   -> recurring cron task
  /task add <name> --at "<iso>" <prompt>      -> one-shot task
  /task list                                   -> list this owner's tasks (name + id)
  /task delete <name>                          -> delete by name (default)
  /task delete --id <id>                       -> delete by id instead
"""

from __future__ import annotations

from app.runtime.commands.CommandModels import CommandOutcome, CommandParam
from app.runtime.commands.SlashCommand import SlashCommand


def buildTaskCommands(scheduler_manager) -> list[SlashCommand]:
    def _owner(parsed) -> tuple[str | None, str]:
        owner_id = parsed.session_id
        if not owner_id:
            return None, "session"
        return owner_id, parsed.context_type or "session"

    def _owned(tasks, owner_id: str, owner_type: str):
        return [t for t in tasks if t.session_id == owner_id and t.owner_type == owner_type]

    def _schedule(t) -> str:
        return t.cron_expression or t.run_at or ""

    def _add(parsed) -> CommandOutcome:
        owner_id, owner_type = _owner(parsed)
        if not owner_id:
            return CommandOutcome(kind="error", message="Start a session/chat first; tasks are scoped to one.")
        if len(parsed.positional) < 2:
            return CommandOutcome(
                kind="error",
                message='Usage: /task add <name> --cron "<expr>" <prompt>  (or --at "<iso>")',
            )
        name = parsed.positional[0]
        prompt = " ".join(parsed.positional[1:]).strip()
        if not prompt:
            return CommandOutcome(kind="error", message="A prompt is required.")
        cron = (parsed.args.get("cron") or "").strip()
        run_at = (parsed.args.get("at") or "").strip()
        if not cron and not run_at:
            return CommandOutcome(kind="error", message='Provide --cron "<expr>" or --at "<iso>".')
        if cron and run_at:
            return CommandOutcome(kind="error", message="Provide --cron OR --at, not both.")
        try:
            t = scheduler_manager.createTask(
                session_id=owner_id, name=name, prompt=prompt,
                cron_expression=cron or None, run_at=run_at or None,
                owner_type=owner_type,
            )
        except ValueError as e:
            return CommandOutcome(kind="error", message=str(e))
        return CommandOutcome(
            kind="result",
            result={"title": "Task added", "lines": [f"{t.name}  {t.task_id}  {_schedule(t)}"]},
        )

    def _list(parsed) -> CommandOutcome:
        owner_id, owner_type = _owner(parsed)
        if not owner_id:
            return CommandOutcome(kind="error", message="Start a session/chat first.")
        tasks = _owned(scheduler_manager.listTasks(), owner_id, owner_type)
        if not tasks:
            return CommandOutcome(kind="result", result={"title": "Tasks (0)", "lines": ["(no tasks)"]})
        lines = [f"{t.name}  {t.task_id}  {_schedule(t)}  {t.status}" for t in tasks]
        return CommandOutcome(kind="result", result={"title": f"Tasks ({len(tasks)})", "lines": lines})

    def _delete(parsed) -> CommandOutcome:
        owner_id, owner_type = _owner(parsed)
        if not owner_id:
            return CommandOutcome(kind="error", message="Start a session/chat first.")
        # --id overrides: delete by id. Otherwise the positional is a name.
        tid = (parsed.args.get("id") or "").strip()
        if tid:
            if scheduler_manager.getTask(tid) is None:
                return CommandOutcome(kind="error", message=f"No task with id: {tid}")
            scheduler_manager.deleteTask(tid)
            return CommandOutcome(
                kind="result", result={"title": "Task deleted", "lines": [f"{tid}  (by id)"]},
            )
        if not parsed.positional:
            return CommandOutcome(
                kind="error", message="Usage: /task delete <name>  (or /task delete --id <id>)",
            )
        name = parsed.positional[0]
        matches = [t for t in _owned(scheduler_manager.listTasks(), owner_id, owner_type) if t.name == name]
        if not matches:
            return CommandOutcome(kind="error", message=f"No task named: {name}")
        if len(matches) > 1:
            ids = ", ".join(t.task_id for t in matches)
            return CommandOutcome(
                kind="error",
                message=f"Multiple tasks named '{name}'; use --id to disambiguate: {ids}",
            )
        t = matches[0]
        scheduler_manager.deleteTask(t.task_id)
        return CommandOutcome(
            kind="result", result={"title": "Task deleted", "lines": [f"{t.name}  {t.task_id}"]},
        )

    return [
        SlashCommand(
            "task add", "Add a scheduled task (cron or one-shot).",
            [
                CommandParam("name", flag="", description="Task name (first token)."),
                CommandParam("cron", flag="--cron", description='Cron expression, e.g. "*/5 * * * *".'),
                CommandParam("at", flag="--at", description='One-shot ISO datetime, e.g. "2026-12-25T09:00:00+08:00".'),
                CommandParam("prompt", flag="", description="Prompt to run (rest of the line)."),
            ],
            _add,
        ),
        SlashCommand("task list", "List this session/chat's tasks.", [], _list),
        SlashCommand(
            "task delete", "Delete a task by name (or by id with --id).",
            [
                CommandParam("name", flag="", description="Task name (default)."),
                CommandParam("id", flag="--id", description="Delete by task id instead of name."),
            ],
            _delete,
        ),
    ]
