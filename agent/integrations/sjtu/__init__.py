"""SJTU website integrations (read-only).

Umbrella package for the SJTU campus sites documented in
``prompts/sjtu/websites.md``: course.sjtu.plus (Bearer API key),
i.sjtu.edu.cn 教务 (SSO cookie session), icourse163 MOOC (cookie session),
and my.sjtu.edu.cn portal (stub - no public API).

PydanticAI tool functions live in ``agent.tools.Async*Toolset`` modules.
"""

from agent.integrations.sjtu.SjtuConfig import (
    IcourseCredential,
    JCourseCredential,
    JwxtCredential,
    MySjtuSetting,
    SjtuConfig,
    SjtuConfigError,
    loadSjtuConfig,
    saveSjtuConfig,
    updateSjtuConfig,
)
from agent.integrations.sjtu.JCourseClient import JCourseClient, JCourseError
from agent.integrations.sjtu.JwxtClient import JwxtClient, JwxtError
from agent.integrations.sjtu.IcourseClient import IcourseClient, IcourseError
from agent.integrations.sjtu.MysjtuBridge import MysjtuBridge, MysjtuBridgeError

__all__ = [
    "IcourseClient",
    "IcourseCredential",
    "IcourseError",
    "JCourseClient",
    "JCourseCredential",
    "JCourseError",
    "JwxtClient",
    "JwxtCredential",
    "JwxtError",
    "MysjtuBridge",
    "MysjtuBridgeError",
    "MySjtuSetting",
    "SjtuConfig",
    "SjtuConfigError",
    "loadSjtuConfig",
    "saveSjtuConfig",
    "updateSjtuConfig",
]
