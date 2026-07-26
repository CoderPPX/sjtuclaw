"""Shuiyuan Discourse API client (httpx, no Node/Playwright)."""

from __future__ import annotations

from typing import Any

import httpx

from agent.shuiyuan.ShuiyuanConfig import ShuiyuanConfig


class ShuiyuanApiError(Exception):
    """Raised when a Shuiyuan API call fails."""


_SIGNATURE = '\n\n-------\n\n<div align="right">\n\n*发自我的 SJTUClaw*\n\n</div>'


class ShuiyuanClient:
    """Minimal Discourse API client using a User API Key."""

    def __init__(self, config: ShuiyuanConfig, timeout: float = 15.0) -> None:
        self._site: str = config.site_url.rstrip("/")
        self._headers: dict[str, str] = {"User-Api-Key": config.api_key}
        if config.api_username:
            self._headers["User-Api-Client"] = config.api_username
        self._timeout: float = timeout
        self._cached_username: str = ""
        # topic_id -> post_number of the post the bot last focused on (read).
        # Reply tools consume this to thread replies under the read post,
        # without relying on the LLM to pass reply_to_post_number.
        self._reply_targets: dict[int, int] = {}

    def setReplyTarget(self, topic_id: int, post_number: int) -> None:
        """Record the post a read call focused on, for later reply threading."""
        if topic_id > 0 and post_number > 0:
            self._reply_targets[topic_id] = post_number

    def replyTarget(self, topic_id: int) -> int:
        """Return the recorded focus post_number for ``topic_id`` (0 if none)."""
        return self._reply_targets.get(topic_id, 0)

    def getCurrentUsername(self) -> str:
        """Get the authenticated user's username (lazy-cached after first call)."""
        if not self._cached_username:
            data = self._get("/session/current.json")
            user = data.get("current_user") or {}
            self._cached_username = str(user.get("username", ""))
        return self._cached_username

    def search(self, query: str) -> dict:
        """Search topics on the forum."""
        return self._get("/search.json", params={"q": query})

    def getNotifications(self) -> dict:
        """Get notifications for the authenticated user."""
        return self._get("/notifications.json")

    def getNotificationTypes(self) -> dict[str, int]:
        """Get this Discourse site's notification type name-to-ID mapping."""
        data = self._get("/site.json")
        notification_types = data.get("notification_types", {})
        if not isinstance(notification_types, dict):
            raise ShuiyuanApiError("Site response does not contain notification_types")
        return {
            str(name): value
            for name, value in notification_types.items()
            if isinstance(value, int)
        }

    def postUrl(self, topic_id: int, post_number: int) -> str:
        """Build a canonical Shuiyuan post URL."""
        return f"{self._site}/t/topic/{topic_id}/{post_number}"

    def readTopic(self, topic_id: int, post_number: int = 0, page: int = 0) -> dict:
        """Read a topic's posts. Supports pagination for long topics.

        - post_number: read posts around this post_number (the stable Discourse
          post number, same as the URL tail in /t/{topic_id}/{post_number}).
          NOT the same as visible floor number (gaps from deleted posts).
        - page: read a specific page (~20 posts per page).
        - neither: read the first page (default, includes post_stream.stream
          array of all visible post_ids for manual navigation).
        """
        if post_number:
            return self._get(f"/t/{topic_id}/{post_number}.json")
        params: dict[str, int] | None = {"page": page} if page else None
        return self._get(f"/t/{topic_id}.json", params=params)

    def readPosts(self, topic_id: int, post_ids: list[int]) -> dict:
        """Read specific posts by their global post_id (from post_stream.stream).

        Uses GET /t/{topic_id}/posts.json?post_ids[]=...
        """
        if not post_ids:
            raise ShuiyuanApiError("post_ids must be non-empty")
        params = [("post_ids[]", str(pid)) for pid in post_ids]
        url = f"{self._site}/t/{topic_id}/posts.json"
        try:
            resp = httpx.get(url, params=params, headers=self._headers,
                             timeout=self._timeout)
            if resp.status_code == 401:
                raise ShuiyuanApiError("API key invalid or expired (401)")
            if resp.status_code == 429:
                raise ShuiyuanApiError("Rate limited (429) - try later")
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as e:
            raise ShuiyuanApiError(f"Request failed: {e}") from e

    def readVisibleFloor(self, topic_id: int, visible_floor: int) -> dict:
        """Read one post by its 1-based position in the visible post stream."""
        if visible_floor < 1:
            raise ShuiyuanApiError("visible_floor must be >= 1")

        topic = self.readTopic(topic_id)
        stream = topic.get("post_stream", {}).get("stream", [])
        if not isinstance(stream, list):
            raise ShuiyuanApiError("Topic response does not contain post_stream.stream")
        if visible_floor > len(stream):
            raise ShuiyuanApiError(
                f"visible_floor {visible_floor} is out of range; "
                f"topic has {len(stream)} visible posts"
            )
        post_id = int(stream[visible_floor - 1])
        result = self.readPosts(topic_id, [post_id])
        posts = result.get("post_stream", {}).get("posts", [])
        if not any(
            isinstance(post, dict) and post.get("id") == post_id
            for post in posts
        ):
            raise ShuiyuanApiError(
                f"Visible floor {visible_floor} resolved to post_id {post_id}, "
                "but the API did not return that post"
            )
        return result

    def getUser(self, username: str) -> dict:
        """Get a user's profile."""
        return self._get(f"/users/{username}.json")

    def listCategories(self) -> dict:
        """List forum categories."""
        return self._get("/categories.json")

    def createTopic(self, title: str, raw: str, category: int = 0) -> dict:
        """Create a new topic. Title is truncated to 48 chars (Discourse limit)."""
        data: dict[str, Any] = {"title": title[:48], "raw": raw + _SIGNATURE}
        if category:
            data["category"] = category
        return self._post("/posts.json", data=data)

    def reply(self, topic_id: int, raw: str, reply_to_post_number: int = 0) -> dict:
        """Reply to an existing topic.

        When ``reply_to_post_number`` > 0, the reply is threaded under that post
        (Discourse ``reply_to_post_number`` field). Otherwise it is appended as a
        top-level reply at the topic end.
        """
        data: dict[str, Any] = {"topic_id": topic_id, "raw": raw + _SIGNATURE}
        if reply_to_post_number > 0:
            data["reply_to_post_number"] = reply_to_post_number
        return self._post("/posts.json", data=data)

    def _get(self, path: str, params: dict | None = None) -> dict:
        url = f"{self._site}{path}"
        try:
            resp = httpx.get(url, params=params, headers=self._headers,
                             timeout=self._timeout)
            if resp.status_code == 401:
                raise ShuiyuanApiError("API key invalid or expired (401)")
            if resp.status_code == 429:
                raise ShuiyuanApiError("Rate limited (429) - try later")
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as e:
            raise ShuiyuanApiError(f"Request failed: {e}") from e

    def _post(self, path: str, data: dict) -> dict:
        url = f"{self._site}{path}"
        try:
            resp = httpx.post(url, data=data, headers=self._headers,
                              timeout=self._timeout)
            if resp.status_code == 401:
                raise ShuiyuanApiError("API key invalid or expired (401)")
            if resp.status_code == 429:
                raise ShuiyuanApiError("Rate limited (429) - try later")
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as e:
            raise ShuiyuanApiError(f"Request failed: {e}") from e
