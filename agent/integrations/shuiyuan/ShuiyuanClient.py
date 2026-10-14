"""Shuiyuan Discourse API client (httpx, no Node/Playwright)."""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin

import httpx

from agent.integrations.shuiyuan.ShuiyuanConfig import ShuiyuanConfig
from agent.providers.ProxyEnvironment import compatibleProxyEnvironment


class ShuiyuanApiError(Exception):
    """Raised when a Shuiyuan API call fails."""


_SIGNATURE = '\n\n-------\n\n<div align="right">\n\n*发自我的 SJTUClaw*\n\n</div>'


class ShuiyuanClient:
    """Minimal Discourse API client using a User API Key."""

    def __init__(self, config: ShuiyuanConfig, timeout: float = 15.0) -> None:
        self._config: ShuiyuanConfig = config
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

    @property
    def site(self) -> str:
        """Configured site origin, e.g. ``https://shuiyuan.sjtu.edu.cn``."""
        return self._site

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
            # httpx reads socks:// ALL_PROXY from the environment and rejects
            # the scheme; normalize it the same way the runtime does.
            with compatibleProxyEnvironment():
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

    @property
    def avatarSize(self) -> int:
        """Configured default avatar size (Discourse supports 8-1000)."""
        return int(self._config.avatar_size)

    def avatarUrl(self, avatar_template: str, size: int) -> str:
        """Resolve a Discourse avatar_template into an absolute download URL.

        Discourse serves avatars from the user JSON's ``avatar_template`` by
        replacing its ``{size}`` placeholder; relative paths resolve against
        the forum site, absolute (CDN) URLs pass through untouched.
        """
        return urljoin(self._site + "/", avatar_template.replace("{size}", str(size)))

    def listCategories(self) -> dict:
        """List forum categories."""
        return self._get("/categories.json")

    def getPost(self, post_id: int) -> dict:
        """Read one post by its global Discourse post ID."""
        return self._get(f"/posts/{post_id}.json")

    def likePost(self, post_id: int) -> dict:
        """Like a post unless the authenticated user has already liked it."""
        post = self.getPost(post_id)
        actions = post.get("actions_summary")
        if not isinstance(actions, list):
            raise ShuiyuanApiError(
                "Post response does not contain an actions_summary array"
            )
        like_action = next(
            (
                action
                for action in actions
                if isinstance(action, dict) and action.get("id") == 2
            ),
            None,
        )
        if like_action is not None and like_action.get("acted") is True:
            return {
                "post_id": post_id,
                "liked": True,
                "changed": False,
                "like_count": like_action.get("count"),
                "message": "Post was already liked",
            }

        updated = self._post(
            "/post_actions.json",
            data={"id": post_id, "post_action_type_id": 2},
        )
        updated_actions = updated.get("actions_summary", [])
        updated_like_action = next(
            (
                action
                for action in updated_actions
                if isinstance(action, dict) and action.get("id") == 2
            ),
            None,
        )
        return {
            "post_id": post_id,
            "liked": True,
            "changed": True,
            "like_count": (
                updated_like_action.get("count")
                if updated_like_action is not None
                else None
            ),
            "message": "Post liked",
        }

    def reactToPost(self, post_id: int, reaction: str) -> dict:
        """Add a Retort emoji unless the user has already added it."""
        normalized = reaction.strip()
        if len(normalized) >= 2 and normalized.startswith(":") and normalized.endswith(":"):
            normalized = normalized[1:-1]
        if not normalized:
            raise ShuiyuanApiError("reaction must be non-empty")

        post = self.getPost(post_id)
        my_retorts = post.get("my_retorts")
        if not isinstance(my_retorts, list):
            raise ShuiyuanApiError(
                "Post response does not expose a my_retorts array; "
                "the Shuiyuan Retort API may be unavailable"
            )
        existing = {
            str(item.get("emoji", ""))
            for item in my_retorts
            if isinstance(item, dict)
        }
        if normalized in existing:
            return {
                "post_id": post_id,
                "reaction": normalized,
                "changed": False,
                "message": "Post already has this reaction",
            }

        updated = self._put(
            f"/retorts/{post_id}.json",
            data={"retort": normalized},
        )
        updated_my_retorts = updated.get("my_retorts", [])
        updated_emojis = [
            str(item.get("emoji", ""))
            for item in updated_my_retorts
            if isinstance(item, dict) and item.get("emoji")
        ]
        added = next((emoji for emoji in updated_emojis if emoji not in existing), "")
        changed = bool(added)
        return {
            "post_id": post_id,
            "reaction": added or normalized,
            "changed": changed,
            "message": (
                "Post reaction set"
                if changed
                else "Post already has this reaction"
            ),
        }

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

    def uploadImage(self, content: bytes, filename: str, mime_type: str) -> dict:
        """Upload an image for composer use; returns the Discourse upload dict.

        POST /uploads.json (multipart/form-data, ``type=composer``). The reply
        and topic tools embed the returned ``short_url`` (``upload://…``) as
        image markdown, which Discourse resolves server-side.
        """
        url = f"{self._site}/uploads.json"
        try:
            with compatibleProxyEnvironment():
                resp = httpx.post(
                    url,
                    files={"file": (filename, content, mime_type or "application/octet-stream")},
                    data={"type": "composer"},
                    headers=self._headers,
                    timeout=self._timeout,
                )
            if resp.status_code == 401:
                raise ShuiyuanApiError("API key invalid or expired (401)")
            if resp.status_code == 429:
                raise ShuiyuanApiError("Rate limited (429) - try later")
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as e:
            raise ShuiyuanApiError(f"Request failed: {e}") from e
        if not isinstance(data, dict) or not data.get("short_url"):
            raise ShuiyuanApiError("upload response missing short_url")
        return data

    def _get(self, path: str, params: dict | None = None) -> dict:
        url = f"{self._site}{path}"
        try:
            with compatibleProxyEnvironment():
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
            with compatibleProxyEnvironment():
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

    def _put(self, path: str, data: dict | None = None) -> dict:
        url = f"{self._site}{path}"
        try:
            with compatibleProxyEnvironment():
                resp = httpx.put(
                    url,
                    data=data,
                    headers=self._headers,
                    timeout=self._timeout,
                )
            if resp.status_code == 401:
                raise ShuiyuanApiError("API key invalid or expired (401)")
            if resp.status_code == 429:
                raise ShuiyuanApiError("Rate limited (429) - try later")
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as e:
            raise ShuiyuanApiError(f"Request failed: {e}") from e

    def download(self, url: str) -> bytes:
        """Download a binary resource (e.g. a post image) and return its bytes.

        The forum API key is only sent to same-site URLs; external hotlinked
        images are fetched anonymously so the key is never leaked to another
        host. Secure uploads (/secure-uploads/...) answer with a 302 to the
        forum's own storage CDN (a presigned S3 URL), so redirects must be
        followed - httpx defaults to not following them, which would leave the
        download with an empty body.
        """
        if not url.startswith(("http://", "https://")):
            raise ShuiyuanApiError(f"Invalid download URL: {url}")
        headers = self._headers if url.startswith(self._site) else {}
        try:
            with compatibleProxyEnvironment():
                resp = httpx.get(
                    url, headers=headers, timeout=self._timeout,
                    follow_redirects=True,
                )
            if resp.status_code == 401:
                raise ShuiyuanApiError("API key invalid or expired (401)")
            if resp.status_code == 429:
                raise ShuiyuanApiError("Rate limited (429) - try later")
            resp.raise_for_status()
            return resp.content
        except httpx.HTTPError as e:
            raise ShuiyuanApiError(f"Download failed: {e}") from e
