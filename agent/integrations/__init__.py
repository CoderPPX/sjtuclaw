"""External service integrations for the agent.

Each subpackage wraps one external service as TJUclaw ``Tool``s:
  - ``tongji``:    Tongji public course-planning sources
  - ``canvas``:   Canvas LMS (courses/assignments/files/...)
  - ``web``:      public web search and HTML page reading
  - ``mcp``:      MCP client (loads external MCP servers' tools)

These are connectors to outside services, kept separate from the core agent
machinery (runtime / context / tools / sessions / providers / ...) that lives
directly under ``agent/``.
"""
