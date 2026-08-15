"""ExtractShuiyuanImagesTool: image URL parsing, download, attachment storage."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.attachments.Attachment import SOURCE_FORUM_IMAGE, Attachment  # noqa: E402
from agent.integrations.shuiyuan.ExtractShuiyuanImagesTool import (  # noqa: E402
    ExtractShuiyuanImagesTool, _extractImageUrls, _sniffMime,
)
from agent.tools.ToolCall import ToolCall  # noqa: E402


class _Client:
    def __init__(self, posts, payload=b"\x89PNG\r\n\x1a\nrest") -> None:
        self._posts = posts
        self._payload = payload
        self.downloaded: list[str] = []

    def readTopic(self, topic_id, post_number=0, page=0):
        return {"post_stream": {"posts": self._posts}}

    def download(self, url):
        self.downloaded.append(url)
        if url == "https://bad.invalid/x.png":
            raise RuntimeError("download failed")
        return self._payload


class _AttachmentService:
    def __init__(self) -> None:
        self.created: list[tuple[str, Attachment, str | None]] = []
        self._seq = 0

    def createAttachment(self, session_id, content, filename, mime_type, source, original_path=None):
        self._seq += 1
        attachment = Attachment(str(self._seq), filename, mime_type, len(content), source, original_path)
        self.created.append((session_id, attachment, original_path))
        return attachment


class ExtractImageUrlsTest(unittest.TestCase):
    def test_cooked_and_markdown_urls_are_deduped(self) -> None:
        post = {
            "cooked": '<p><img src="https://s/u/a.png" alt="a"><img src="https://s/u/a.png"></p>',
            "raw": "text ![alt](https://s/u/b.jpg) more",
        }
        self.assertEqual(_extractImageUrls(post), ["https://s/u/a.png", "https://s/u/b.jpg"])

    def test_sniff_mime(self) -> None:
        self.assertEqual(_sniffMime(b"\x89PNG\r\n\x1a\n..."), "image/png")
        self.assertEqual(_sniffMime(b"\xff\xd8\xff..."), "image/jpeg")
        self.assertEqual(_sniffMime(b"RIFF\x00\x00\x00\x00WEBP..."), "image/webp")
        self.assertEqual(_sniffMime(b"<svg ...>"), "image/svg+xml")
        self.assertEqual(_sniffMime(b"unknown"), "application/octet-stream")

    def test_emoji_and_avatar_are_filtered(self) -> None:
        post = {
            "cooked": (
                '<img src="https://s/u/content.png">'
                '<img src="https://s/images/emoji/noto/sob.png">'
                '<img src="https://s/user_avatar/x/1.png">'
            ),
        }
        self.assertEqual(_extractImageUrls(post), ["https://s/u/content.png"])


class ExtractShuiyuanImagesToolTest(unittest.TestCase):
    def _run(self, client, arguments, session_id="s1"):
        service = _AttachmentService()
        tool = ExtractShuiyuanImagesTool(client, service)
        tool_call = ToolCall(
            tool_call_id="tc1", tool_name="extract_shuiyuan_images",
            arguments=arguments, session_id=session_id,
        )
        return tool.execute(tool_call), service

    def test_extracts_and_stores_images(self) -> None:
        client = _Client([
            {"post_number": 1, "cooked": '<img src="https://s/u/a.png">'},
            {"post_number": 2, "raw": "![x](https://s/u/b.jpg)"},
        ])
        result, service = self._run(client, {"topic_id": 10, "max_images": 5})
        self.assertFalse(result.isError)
        payload = json.loads(result.result)
        self.assertEqual(len(payload["images"]), 2)
        self.assertEqual(payload["topic_id"], 10)
        self.assertEqual([owner for owner, _, _ in service.created], ["s1", "s1"])
        for owner, attachment, original_url in service.created:
            self.assertEqual(attachment.source, SOURCE_FORUM_IMAGE)
            self.assertEqual(attachment.mime_type, "image/png")
            self.assertTrue(attachment.filename.startswith("shuiyuan_10_p"))
            self.assertTrue(original_url.startswith("https://s/u/"))
        self.assertEqual(client.downloaded, ["https://s/u/a.png", "https://s/u/b.jpg"])

    def test_max_images_cap(self) -> None:
        client = _Client([
            {"post_number": 1, "cooked": '<img src="https://s/u/a.png"><img src="https://s/u/b.png">'},
        ])
        _, service = self._run(client, {"topic_id": 10, "max_images": 1})
        self.assertEqual(len(service.created), 1)

    def test_download_failure_is_best_effort(self) -> None:
        client = _Client([
            {"post_number": 1, "cooked": '<img src="https://bad.invalid/x.png"><img src="https://s/u/a.png">'},
        ])
        result, service = self._run(client, {"topic_id": 10})
        self.assertFalse(result.isError)
        self.assertEqual(len(service.created), 1)
        self.assertEqual(service.created[0][2], "https://s/u/a.png")

    def test_no_images_is_error(self) -> None:
        client = _Client([{"post_number": 1, "raw": "no images here"}])
        result, _ = self._run(client, {"topic_id": 10})
        self.assertTrue(result.isError)
        self.assertIn("No images", result.result)


if __name__ == "__main__":
    unittest.main()
