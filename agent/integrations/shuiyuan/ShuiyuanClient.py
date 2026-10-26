"""Shuiyuan Discourse API client (httpx, no Node/Playwright)."""

from __future__ import annotations

from typing import Any
import threading
from collections import defaultdict
from urllib.parse import urljoin, urlsplit

import httpx

from agent.integrations.shuiyuan.ShuiyuanConfig import ShuiyuanConfig
from agent.providers.ProxyEnvironment import httpRequestOptions


class ShuiyuanApiError(Exception):
    """Raised when a Shuiyuan API call fails."""
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


_SIGNATURE = '\n\n-------\n\n<div align="right">\n\n*发自我的 SJTUClaw*\n\n</div>'


class ShuiyuanClient:
    """Minimal Discourse API client using a User API Key."""

    def __init__(self, config: ShuiyuanConfig, timeout: float = 15.0) -> None:
        self._config: ShuiyuanConfig = config
        self._site: str = config.site_url.rstrip("/")
        self._headers: dict[str, str] = {"User-Api-Key": config.api_key}
        if config.client_id:
            self._headers["User-Api-Client-Id"] = config.client_id
        self._timeout: float = timeout
        self._cached_username: str = ""
        self._post_locks: dict[int, threading.RLock] = defaultdict(threading.RLock)

    @property
    def site(self) -> str:
        """Configured site origin, e.g. ``https://shuiyuan.sjtu.edu.cn``."""
        return self._site

    def getCurrentUsername(self) -> str:
        """Get the authenticated user's username (lazy-cached after first call)."""
        if not self._cached_username:
            data = self._get("/session/current.json")
            user = data.get("current_user") if isinstance(data, dict) else None
            username = user.get("username") if isinstance(user, dict) else None
            self._cached_username = username.strip() if isinstance(username, str) else ""
        return self._cached_username

    def search(self, query: str, page: int = 1) -> dict:
        """Search topics on the forum."""
        return self._get("/search.json", params={"q": query, "page": page})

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
            return self._get(f"/t/{topic_id}/{post_number}.json", params={"include_raw": "true"})
        params = {"include_raw": "true"}
        if page:
            params["page"] = page
        return self._get(f"/t/{topic_id}.json", params=params)

    def readPosts(self, topic_id: int, post_ids: list[int]) -> dict:
        """Read specific posts by their global post_id (from post_stream.stream).

        Uses GET /t/{topic_id}/posts.json?post_ids[]=...
        """
        if not post_ids:
            raise ShuiyuanApiError("post_ids must be non-empty")
        params = [("include_raw", "true"), *[("post_ids[]", str(pid)) for pid in post_ids]]
        url = f"{self._site}/t/{topic_id}/posts.json"
        try:
            # Resolve this request's proxy without mutating process environment.
            resp = httpx.get(url, **httpRequestOptions(url), params=params, headers=self._headers,
                             timeout=self._timeout)
            if resp.status_code == 401:
                raise ShuiyuanApiError("API key invalid or expired (401)", 401)
            if resp.status_code == 429:
                raise ShuiyuanApiError("Rate limited (429) - try later")
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as e:
            raise ShuiyuanApiError(f"Request failed: {e}", e.response.status_code if isinstance(e, httpx.HTTPStatusError) else None) from e

    def resolvePost(self, topic_id: int, post_number: int) -> dict:
        if type(topic_id) is not int or type(post_number) is not int or min(topic_id, post_number) < 1:
            raise ShuiyuanApiError("topic_id and post_number must be positive integers")
        data = self.readTopic(topic_id, post_number=post_number)
        for post in data.get("post_stream", {}).get("posts", []):
            if post.get("post_number") == post_number and post.get("topic_id", topic_id) == topic_id:
                return post
        raise ShuiyuanApiError(f"Post {topic_id}/{post_number} was not returned or is inaccessible")

    def getPollVoters(self, post_id: int, poll_name: str, limit: int, page: int) -> dict:
        """Read one page of a poll's voter list (Discourse /polls/voters.json)."""
        return self._get("/polls/voters.json", params={
            "post_id": post_id, "poll_name": poll_name, "limit": limit, "page": page,
        })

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
        """Ensure a like exists; query after ambiguous writes before reporting."""
        def liked(post: dict) -> bool:
            actions = post.get("actions_summary")
            if not isinstance(actions, list):
                raise ShuiyuanApiError("Post does not expose actions_summary")
            return any(a.get("id") == 2 and a.get("acted") is True for a in actions)
        with self._post_locks[post_id]:
            if not liked(self.getPost(post_id)):
                updated = {}
                try:
                    updated = self._post("/post_actions.json", data={"id": post_id, "post_action_type_id": 2})
                except ShuiyuanApiError:
                    updated = self.getPost(post_id)
                    if not liked(updated):
                        raise
                if not (updated.get("actions_summary") and liked(updated)) and not liked(self.getPost(post_id)):
                    raise ShuiyuanApiError("Like could not be confirmed; verify before retrying")
        return {"status": "succeeded"}

    def reactToPost(self, post_id: int, reaction: str) -> dict:
        """Ensure this exact reaction exists, never retry an uncertain toggle."""
        normalized = reaction.strip().strip(":")
        if not normalized:
            raise ShuiyuanApiError("reaction must be non-empty")
        def present(post: dict) -> bool:
            retorts = post.get("my_retorts")
            if not isinstance(retorts, list):
                raise ShuiyuanApiError("Post does not expose my_retorts")
            return any(item.get("emoji") == normalized for item in retorts if isinstance(item, dict))
        with self._post_locks[post_id]:
            if not present(self.getPost(post_id)):
                updated = {}
                try:
                    updated = self._put(f"/retorts/{post_id}.json", data={"retort": normalized})
                except ShuiyuanApiError:
                    updated = self.getPost(post_id)
                    if not present(updated):
                        raise
                if not (isinstance(updated.get("my_retorts"), list) and present(updated)) and not present(self.getPost(post_id)):
                    raise ShuiyuanApiError("Reaction could not be confirmed; verify before retrying")
        return {"status": "succeeded", "reaction": normalized}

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
            resp = httpx.post(
                url, **httpRequestOptions(url),
                files={"file": (filename, content, mime_type or "application/octet-stream")},
                data={"type": "composer"},
                headers=self._headers,
                timeout=self._timeout,
            )
            if resp.status_code == 401:
                raise ShuiyuanApiError("API key invalid or expired (401)", 401)
            if resp.status_code == 429:
                raise ShuiyuanApiError("Rate limited (429) - try later")
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as e:
            raise ShuiyuanApiError(f"Request failed: {e}", e.response.status_code if isinstance(e, httpx.HTTPStatusError) else None) from e
        if not isinstance(data, dict) or not data.get("short_url"):
            raise ShuiyuanApiError("upload response missing short_url")
        return data

    def _get(self, path: str, params: dict | None = None) -> dict:
        url = f"{self._site}{path}"
        try:
            resp = httpx.get(url, **httpRequestOptions(url), params=params, headers=self._headers,
                             timeout=self._timeout)
            if resp.status_code == 401:
                raise ShuiyuanApiError("API key invalid or expired (401)", 401)
            if resp.status_code == 429:
                raise ShuiyuanApiError("Rate limited (429) - try later")
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as e:
            raise ShuiyuanApiError(f"Request failed: {e}", e.response.status_code if isinstance(e, httpx.HTTPStatusError) else None) from e

    def _post(self, path: str, data: dict) -> dict:
        url = f"{self._site}{path}"
        try:
            resp = httpx.post(url, **httpRequestOptions(url), data=data, headers=self._headers,
                              timeout=self._timeout)
            if resp.status_code == 401:
                raise ShuiyuanApiError("API key invalid or expired (401)", 401)
            if resp.status_code == 429:
                raise ShuiyuanApiError("Rate limited (429) - try later")
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as e:
            raise ShuiyuanApiError(f"Request failed: {e}", e.response.status_code if isinstance(e, httpx.HTTPStatusError) else None) from e

    def _put(self, path: str, data: dict | None = None) -> dict:
        url = f"{self._site}{path}"
        try:
            resp = httpx.put(
                url, **httpRequestOptions(url),
                data=data,
                headers=self._headers,
                timeout=self._timeout,
            )
            if resp.status_code == 401:
                raise ShuiyuanApiError("API key invalid or expired (401)", 401)
            if resp.status_code == 429:
                raise ShuiyuanApiError("Rate limited (429) - try later")
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as e:
            raise ShuiyuanApiError(f"Request failed: {e}", e.response.status_code if isinstance(e, httpx.HTTPStatusError) else None) from e

    def download(self, url: str) -> bytes:
        """Download a binary resource (e.g. a post image) and return its bytes.

        The forum API key is only sent to same-site URLs; external hotlinked
        images are fetched anonymously so the key is never leaked to another
        host. Secure uploads (/secure-uploads/...) answer with a 302 to the
        forum's own storage CDN (a presigned S3 URL), so redirects must be
        followed - httpx defaults to not following them, which would leave the
        download with an empty body.
        """
        def origin(value: str) -> tuple[str, str, int]:
            try:
                parsed = urlsplit(value)
                if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None or parsed.password is not None:
                    raise ValueError("Invalid resource origin")
                port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
                return parsed.scheme, parsed.hostname.lower(), port
            except ValueError as error:
                raise ShuiyuanApiError("Invalid download URL") from error

        site_origin = origin(self._site)
        try:
            for _ in range(21):
                headers = self._headers if origin(url) == site_origin else {}
                resp = httpx.get(url, **httpRequestOptions(url), headers=headers, timeout=self._timeout, follow_redirects=False)
                if resp.status_code not in {301, 302, 303, 307, 308}:
                    break
                location = resp.headers.get("location")
                if not location:
                    raise ShuiyuanApiError("Download redirect has no destination")
                url = urljoin(url, location)
            else:
                raise ShuiyuanApiError("Too many download redirects")
            if resp.status_code == 401:
                raise ShuiyuanApiError("API key invalid or expired (401)", 401)
            if resp.status_code == 429:
                raise ShuiyuanApiError("Rate limited (429) - try later")
            resp.raise_for_status()
            return resp.content
        except httpx.HTTPError as e:
            raise ShuiyuanApiError(f"Download failed: {e}") from e
