"""Entry point for the standalone TJUclaw WebServer.

Usage:
    python -m app.webserver              # production mode, default port 8000
    python -m app.webserver --dev        # development mode (no static cache)
    python -m app.webserver --port 9000  # custom port
    python app/webserver/Main.py         # direct script invocation

Then open http://localhost:<port> in a browser.
"""

from __future__ import annotations

import argparse
import os
import sys

# When launched as `python app/webserver/Main.py` (script mode) the `app`
# package isn't on sys.path; add the project root so imports resolve the
# same way as `python -m app.webserver`.
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

import uvicorn

from app.runtime import buildRuntime, getRuntime, getSessionManager
from app.webserver.Server import createWebServerApp

DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8000


def parseArgs(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="app.webserver", description="TJUclaw WebServer")
    parser.add_argument("--host", default=os.environ.get("WEBSERVER_HOST", DEFAULT_HOST))
    parser.add_argument("--port", type=int, default=int(os.environ.get("WEBSERVER_PORT", DEFAULT_PORT)))
    parser.add_argument("--dev", action="store_true", default=os.environ.get("WEBSERVER_DEV", "") != "",
                        help="Development mode: disable static cache, reload on file change.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parseArgs(argv if argv is not None else sys.argv[1:])

    # Build the shared Runtime once (AgentRuntime + SessionManager + tools +
    # skills + scheduler). The WebServer shares this with the Gateway routers.
    buildRuntime()
    app = createWebServerApp(getSessionManager(), getRuntime(), dev=args.dev)

    log_level = "info" if args.dev else "warning"
    print(f"TJUclaw WebServer → http://localhost:{args.port}  (dev={args.dev})", file=sys.stderr)

    # Dev mode: no static cache + verbose logging. (True Python hot-reload is
    # not used because the Runtime is a singleton built once at startup; restart
    # the server to pick up backend changes. The WebGUI is re-fetched from disk
    # on each load in dev mode, so frontend edits show after a browser refresh.)
    uvicorn.run(app, host=args.host, port=args.port, log_level=log_level)


if __name__ == "__main__":
    main()
