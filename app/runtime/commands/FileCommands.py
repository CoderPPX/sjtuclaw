"""The ``/file`` command - attach a local file to the session.

Session-scoped (reads ``parsed.session_id``). Executes directly in the Runtime:
reads the file via the injected ``FileReader`` (Gateway LocalFileReader - the
sole local-FS read), then registers a uniform ``Attachment`` via
``AttachmentService.createAttachment`` with ``source=file_command`` and
``original_path`` preserved. Returns a result.

Attachments are user-initiated uploads: they bypass approval and do NOT touch
the workspace (no copy_attachment_to_workspace / no PathResolver). Path
completion is provided by a files-inclusive PathCompleter (dirs_only=False).
"""

from __future__ import annotations

from agent.UserMessages import LocalizedText

from agent.attachments.Attachment import SOURCE_FILE_COMMAND
from app.runtime.commands.CommandModels import CommandOutcome, CommandParam
from app.runtime.commands.SlashCommand import SlashCommand


def _basename(path: str) -> str:
    """Cross-platform basename without importing os (keep the core FS-free)."""
    return path.replace("\\", "/").rstrip("/").split("/")[-1] or "file"


def buildFileCommands(file_reader, attachment_service, file_completer) -> list[SlashCommand]:
    def _file(parsed) -> CommandOutcome:
        sid = parsed.session_id
        if not sid:
            return CommandOutcome(kind="error", message=LocalizedText('command.sessionRequired', "No active session."))
        if not parsed.positional:
            return CommandOutcome(kind="error", message=LocalizedText('command.usage', "Usage: /file <path>", syntax='/file <path>'))
        path = parsed.positional[0]
        try:
            content = file_reader.read(path)
        except Exception as e:  # FileReadError or similar
            return CommandOutcome(kind="error", message=LocalizedText("errors.fileNotFound",f"Couldn't read file: {e}"))
        mime = file_reader.detectMime(path)
        att = attachment_service.createAttachment(
            session_id=sid,
            content=content,
            filename=_basename(path),
            mime_type=mime,
            source=SOURCE_FILE_COMMAND,
            original_path=path,
        )
        return CommandOutcome(kind="result", result={
            "title": LocalizedText('command.fileAttached', "File attached"),
            "lines": [
                att.filename,
            ],
        })

    return [
        SlashCommand(
            "file",
            LocalizedText('command.description.file', "Attach a local file to the session: /file <path>."),
            [CommandParam("path", flag="", type="path",
                          description=LocalizedText('command.param.path', "Local file path (absolute or ~)."),
                          completer=file_completer)],
            _file,
        ),
    ]
