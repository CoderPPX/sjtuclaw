"""ComfyUI HTTP API client (self-hosted server, sync httpx).

Mirrors the official ``script_examples`` flow: upload reference images to
the input directory, submit an API-format graph to ``POST /prompt``, wait
for completion by polling ``GET /history/{prompt_id}`` (the WebSocket
channel only adds progress previews, not correctness), then fetch the
result bytes from ``GET /view``. All failures raise ``ComfyUIApiError``
with a model-readable summary; node validation errors from the server
(400 ``node_errors``) are passed through verbatim-ish so the agent can
correct its parameters and retry.

``trust_env=False`` keeps environment proxies from hijacking requests to
the (usually localhost) ComfyUI server, mirroring ShuiyuanClient.
"""

from __future__ import annotations

import json
import time
from typing import Any
from urllib.parse import urljoin

import httpx

from agent.integrations.comfyui.ComfyUIConfig import ComfyUIConfig


class ComfyUIApiError(Exception):
    """A ComfyUI request failed (transport, HTTP status, or node validation)."""


def _nodeErrorsSummary(error: Any, node_errors: Any) -> str:
    parts: list[str] = []
    if isinstance(error, dict):
        parts.append(str(error.get("message") or error.get("type") or json.dumps(error, ensure_ascii=False)))
    elif error:
        parts.append(str(error))
    if isinstance(node_errors, dict) and node_errors:
        for node_id, detail in node_errors.items():
            parts.append(f"node {node_id}: {json.dumps(detail, ensure_ascii=False)}")
    return "; ".join(parts) if parts else "invalid prompt"


class ComfyUIClient:
    """Thin sync client over the ComfyUI server's built-in HTTP API."""

    def __init__(self, config: ComfyUIConfig) -> None:
        self._config = config
        self._base_url = config.base_url.rstrip("/") + "/"

    @property
    def config(self) -> ComfyUIConfig:
        return self._config

    def _url(self, path: str) -> str:
        return urljoin(self._base_url, path.lstrip("/"))

    def _post(self, path: str, **kwargs: Any) -> httpx.Response:
        try:
            return httpx.post(self._url(path), timeout=self._config.timeout_seconds, trust_env=False, **kwargs)
        except httpx.HTTPError as error:
            raise ComfyUIApiError(f"ComfyUI request failed ({path}): {error}") from error

    def _get(self, path: str, **kwargs: Any) -> httpx.Response:
        try:
            return httpx.get(self._url(path), timeout=self._config.timeout_seconds, trust_env=False, **kwargs)
        except httpx.HTTPError as error:
            raise ComfyUIApiError(f"ComfyUI request failed ({path}): {error}") from error

    def uploadImage(self, content: bytes, filename: str, mime_type: str) -> str:
        """Upload bytes to the input directory; returns the LoadImage value."""
        response = self._post(
            "/upload/image",
            files={"image": (filename, content, mime_type)},
            data={"type": "input", "overwrite": "false"},
        )
        if response.status_code != 200:
            raise ComfyUIApiError(f"ComfyUI image upload failed: HTTP {response.status_code}")
        payload = response.json()
        name = payload.get("name")
        if not name:
            raise ComfyUIApiError("ComfyUI image upload response has no 'name'")
        subfolder = str(payload.get("subfolder") or "")
        return f"{subfolder}/{name}" if subfolder else str(name)

    def submit(self, graph: dict[str, Any], client_id: str, prompt_id: str) -> str:
        """Queue an API-format graph; returns the server-side prompt_id."""
        response = self._post(
            "/prompt",
            json={"prompt": graph, "client_id": client_id, "prompt_id": prompt_id},
        )
        if response.status_code == 400:
            try:
                payload = response.json()
            except ValueError:
                payload = {}
            raise ComfyUIApiError(
                "ComfyUI rejected the prompt: "
                + _nodeErrorsSummary(payload.get("error"), payload.get("node_errors"))
            )
        if response.status_code != 200:
            raise ComfyUIApiError(f"ComfyUI prompt submission failed: HTTP {response.status_code}")
        prompt_id_out = response.json().get("prompt_id")
        if not prompt_id_out:
            raise ComfyUIApiError("ComfyUI prompt response has no 'prompt_id'")
        return str(prompt_id_out)

    def fetchHistory(self, prompt_id: str) -> dict[str, Any] | None:
        """One history lookup; None while the prompt has not finished."""
        response = self._get(f"/history/{prompt_id}")
        if response.status_code != 200:
            raise ComfyUIApiError(f"ComfyUI history lookup failed: HTTP {response.status_code}")
        data = response.json()
        if not isinstance(data, dict):
            return None
        entry = data.get(prompt_id)
        return entry if isinstance(entry, dict) else None

    def waitCompletion(
        self,
        prompt_id: str,
        *,
        timeout_seconds: float | None = None,
        poll_interval_seconds: float | None = None,
        sleep: Any = time.sleep,
    ) -> dict[str, Any]:
        """Poll /history until the prompt finishes; returns the history entry.

        A failed execution is reported via the entry's ``status.status_str``
        ("error") with the server's execution messages. On timeout the job
        keeps running server-side - the prompt_id stays fetchable from
        /history, which the error text tells the model.
        """
        timeout = float(timeout_seconds or self._config.timeout_seconds)
        interval = float(poll_interval_seconds or self._config.poll_interval_seconds)
        deadline = time.monotonic() + timeout
        while True:
            entry = self.fetchHistory(prompt_id)
            if entry is not None:
                status = entry.get("status") or {}
                if status.get("status_str") == "error":
                    messages = [
                        json.dumps(m, ensure_ascii=False)
                        for m in (status.get("messages") or [])
                        if isinstance(m, list) and m and m[0] == "execution_error"
                    ]
                    detail = " | ".join(messages) if messages else json.dumps(status, ensure_ascii=False)
                    raise ComfyUIApiError(f"ComfyUI execution failed: {detail}")
                return entry
            if time.monotonic() >= deadline:
                raise ComfyUIApiError(
                    f"ComfyUI generation timed out after {timeout:.0f}s; the job is still "
                    f"running server-side and its prompt_id {prompt_id!r} can be fetched "
                    "from /history later"
                )
            sleep(interval)

    def downloadImage(self, filename: str, subfolder: str = "", type_: str = "output") -> bytes:
        """Fetch result bytes from /view."""
        response = self._get(
            "/view",
            params={"filename": filename, "subfolder": subfolder, "type": type_},
        )
        if response.status_code != 200:
            raise ComfyUIApiError(f"ComfyUI image download failed: HTTP {response.status_code}")
        return response.content

    @staticmethod
    def outputImages(history_entry: dict[str, Any], output_node: str) -> list[dict[str, Any]]:
        """The {filename, subfolder, type} triples produced by one node."""
        outputs = history_entry.get("outputs") or {}
        node_output = outputs.get(output_node) or {}
        images = node_output.get("images")
        return [img for img in images if isinstance(img, dict)] if isinstance(images, list) else []
