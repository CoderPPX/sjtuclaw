"""External service integrations for the agent.

Each subpackage wraps one external service as sjtuclaw ``Tool``s:
  - ``shuiyuan``: SJTU Discourse forum (search/read/reply/like/...)
  - ``canvas``:   Canvas LMS (courses/assignments/files/...)
  - ``mcp``:      MCP client (loads external MCP servers' tools)

These are connectors to outside services, kept separate from the core agent
machinery (runtime / context / tools / sessions / providers / ...) that lives
directly under ``agent/``.
"""
