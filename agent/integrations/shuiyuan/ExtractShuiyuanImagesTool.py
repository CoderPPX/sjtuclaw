"""Extract images from Shuiyuan topic posts and save them as session attachments.

The forum's post data carries images inside the ``cooked`` HTML (and the raw
markdown), not as a separate field. This tool reads a topic, pulls the image
URLs out of each post, downloads them (anonymously for external hosts), and
registers them via the AttachmentService so the existing OCR / vision /
preview pipeline can consume them.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from agent.attachments.Attachment import SOURCE_FORUM_IMAGE
from agent.integrations.shuiyuan.ShuiyuanClient import ShuiyuanClient
from agent.tools.Tool import Tool
from agent.tools.ToolCall import ToolCall
from agent.tools.ToolDefinition import SAFETY_READ_ONLY, ToolDefinition
from agent.tools.ToolResult import ToolResult


_IMG_TAG_RE = re.compile(r'<img[^>]+src=["\']([^"\']+)["\']', re.IGNORECASE)
_MD_IMG_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)")


_NOISE_SEGMENTS = ("/images/emoji/", "/user_avatar/")


def _isContentImage(url: str) -> bool:
    """Discourse cooked HTML also inlines emoji and avatars; keep only the
    post's actual uploaded images (uploads / secure-uploads / CDN originals)."""
    return not any(segment in url for segment in _NOISE_SEGMENTS)


def _extractImageUrls(post: dict[str, Any]) -> list[str]:
    """Pull content image URLs from a post's cooked HTML and raw markdown,
    skipping inline emoji and avatar noise (deduped)."""
    urls: list[str] = []
    cooked = str(post.get("cooked") or "")
    raw = str(post.get("raw") or "")
    for match in _IMG_TAG_RE.finditer(cooked):
        url = match.group(1).strip()
        if url and _isContentImage(url) and url not in urls:
            urls.append(url)
    for match in _MD_IMG_RE.finditer(raw):
        url = match.group(1).strip()
        if url and _isContentImage(url) and url not in urls:
            urls.append(url)
    return urls


def _sniffMime(content: bytes) -> str:
    """Best-effort MIME from magic bytes; the download URL wins if it says so."""
    if content[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if content[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if content[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    if content.lstrip()[:4].lower() == b"<svg":
        return "image/svg+xml"
    return "application/octet-stream"


def _imageFilename(topic_id: int, post_number: Any, index: int, url: str) -> str:
    stem = Path(url.split("?")[0]).name
    if not stem or len(stem) > 120:
        stem = f"image_{index + 1}"
    return f"shuiyuan_{topic_id}_p{post_number}_{stem}"


class ExtractShuiyuanImagesTool(Tool):
    """Read a topic's posts, download their images, and save them as attachments."""

    def __init__(self, client: ShuiyuanClient, attachment_service) -> None:
        self._client = client
        self._attachments = attachment_service

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="extract_shuiyuan_images",
            description=(
                "Extract images from a Shuiyuan topic's posts and save them as "
                "attachments, so they can be OCR'd, viewed, or described. Use when "
                "a post's images matter (screenshots, charts, photos)."
            ),
            safety_level=SAFETY_READ_ONLY,
            capabilities={"shuiyuan.read"},
            contexts={"session", "chat"},
            adds_images=True,
            parameters={
                "type": "object",
                "properties": {
                    "topic_id": {"type": "integer", "description": "Topic id to read."},
                    "post_number": {
                        "type": "integer",
                        "description": "Optional: only this post (1-based); default: all read posts.",
                    },
                    "max_images": {
                        "type": "integer",
                        "description": "Cap on how many images to save (default 5).",
                    },
                },
                "required": ["topic_id"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        arguments = tool_call.arguments or {}
        try:
            topic_id = int(arguments.get("topic_id") or 0)
        except (TypeError, ValueError):
            return ToolResult(
                tool_call_id=tool_call.toolCallId, tool_name="extract_shuiyuan_images",
                result="topic_id must be an integer", is_error=True,
            )
        if topic_id <= 0:
            return ToolResult(
                tool_call_id=tool_call.toolCallId, tool_name="extract_shuiyuan_images",
                result="topic_id must be positive", is_error=True,
            )
        try:
            post_number = int(arguments.get("post_number")) if arguments.get("post_number") else 0
        except (TypeError, ValueError):
            post_number = 0
        try:
            max_images = int(arguments.get("max_images") or 5)
        except (TypeError, ValueError):
            max_images = 5
        if max_images < 1:
            max_images = 5

        try:
            data = self._client.readTopic(topic_id, post_number=post_number)
        except Exception as exc:
            return ToolResult(
                tool_call_id=tool_call.toolCallId, tool_name="extract_shuiyuan_images",
                result=f"Failed to read topic: {exc}", is_error=True,
            )

        posts = (data.get("post_stream") or {}).get("posts") if isinstance(data, dict) else None
        if posts is None:
            posts = data.get("posts", []) if isinstance(data, dict) else []
        if not isinstance(posts, list):
            posts = []

        session_id = tool_call.sessionId or ""
        extracted: list[dict[str, Any]] = []
        for post in posts:
            if not isinstance(post, dict):
                continue
            post_number_value = post.get("post_number", "")
            for url in _extractImageUrls(post):
                if len(extracted) >= max_images:
                    break
                try:
                    content = self._client.download(url)
                except Exception:
                    continue
                mime_type = _sniffMime(content)
                filename = _imageFilename(topic_id, post_number_value, len(extracted), url)
                try:
                    attachment = self._attachments.createAttachment(
                        session_id=session_id,
                        content=content,
                        filename=filename,
                        mime_type=mime_type,
                        source=SOURCE_FORUM_IMAGE,
                        original_path=url,
                    )
                except Exception:
                    continue
                extracted.append({
                    "attachment_id": attachment.attachment_id,
                    "filename": filename,
                    "mime_type": mime_type,
                    "url": url,
                })
                if len(extracted) >= max_images:
                    break

        if not extracted:
            return ToolResult(
                tool_call_id=tool_call.toolCallId, tool_name="extract_shuiyuan_images",
                result=f"No images found in topic {topic_id} (or all downloads failed).",
                is_error=True,
            )
        return ToolResult(
            tool_call_id=tool_call.toolCallId, tool_name="extract_shuiyuan_images",
            result=json.dumps({"topic_id": topic_id, "images": extracted}, ensure_ascii=False),
        )
