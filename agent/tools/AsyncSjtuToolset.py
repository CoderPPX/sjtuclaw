"""Umbrella factory for the SJTU read-only toolsets.

Returns one FunctionToolset per configured site so each site lazy-loads
independently. The runner wires this single factory for both Chat (eager)
and Session (deferred); the Chat allow-list in GatewayServer gates which
tool names survive there.
"""

from __future__ import annotations

from typing import Any

from pydantic_ai.toolsets import FunctionToolset

from agent.tools.AsyncJCourseToolset import buildAsyncJCourseToolset
from agent.tools.AsyncJwxtToolset import buildAsyncJwxtToolset
from agent.tools.AsyncIcourseToolset import buildAsyncIcourseToolset
from agent.tools.AsyncMysjtuToolset import buildAsyncMysjtuToolset


def buildAsyncSjtuToolsets(
    *,
    jcourse_client: Any = None,
    jwxt_client: Any = None,
    icourse_client: Any = None,
    mysjtu_browser: Any = None,
) -> list[FunctionToolset]:
    """Return the enabled per-site SJTU toolsets (empty when nothing configured).

    A client that is not None means the site's credentials are configured;
    the corresponding toolset is assembled. All SJTU tools are read-only.
    """
    toolsets: list[FunctionToolset] = []
    if jcourse_client is not None:
        toolsets.append(buildAsyncJCourseToolset())
    if jwxt_client is not None:
        toolsets.append(buildAsyncJwxtToolset())
    if icourse_client is not None:
        toolsets.append(buildAsyncIcourseToolset())
    if mysjtu_browser is not None:
        toolsets.append(buildAsyncMysjtuToolset())
    return toolsets
