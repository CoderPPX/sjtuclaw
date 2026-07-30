"""Canvas LMS integration.

See ``CanvasConfig`` for configuration, ``CanvasClient`` for the REST client,
and ``CanvasTools`` for the sjtuclaw ``Tool`` set.
"""

from agent.integrations.canvas.CanvasConfig import CanvasConfig, CanvasConfigError, loadCanvasConfig
from agent.integrations.canvas.CanvasClient import CanvasClient, CanvasError
from agent.integrations.canvas.CanvasTools import (
    DownloadFileTool,
    ExtractAssignmentLinksTool,
    GetAssignmentDetailTool,
    GetCourseUpdatesTool,
    GetTodoTool,
    ListAnnouncementsTool,
    ListAssignmentsTool,
    ListCoursesTool,
    ListFilesTool,
    ListQuizzesTool,
    SubmitAssignmentTool,
    UploadSubmissionFileTool,
)

__all__ = [
    "CanvasConfig",
    "CanvasConfigError",
    "loadCanvasConfig",
    "CanvasClient",
    "CanvasError",
    "ListCoursesTool",
    "ListAssignmentsTool",
    "GetAssignmentDetailTool",
    "ListAnnouncementsTool",
    "ListQuizzesTool",
    "GetTodoTool",
    "ListFilesTool",
    "GetCourseUpdatesTool",
    "DownloadFileTool",
    "ExtractAssignmentLinksTool",
    "UploadSubmissionFileTool",
    "SubmitAssignmentTool",
]
