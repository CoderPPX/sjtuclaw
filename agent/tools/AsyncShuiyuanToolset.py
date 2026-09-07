"""Typed asynchronous Shuiyuan forum tools."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

from pydantic_ai import ApprovalRequired, RunContext, ToolFailed
from pydantic_ai.toolsets import FunctionToolset

from agent.attachments.Attachment import SOURCE_FORUM_IMAGE
from agent.integrations.shuiyuan.DiceCommand import DiceMatch, detectDice, rollDice
from agent.integrations.shuiyuan.ShuiyuanClient import ShuiyuanApiError
from agent.runtime.RunDeps import PydanticRunDeps


_MAX_RESULT_CHARS = 8000
_IMG_TAG_RE = re.compile(r'<img[^>]+src=["\']([^"\']+)["\']', re.IGNORECASE)
_MD_IMG_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)")
_NOISE_SEGMENTS = ("/images/emoji/", "/user_avatar/")


def _truncate(data: Any) -> str:
    text = json.dumps(data, ensure_ascii=False, indent=2)
    return text if len(text) <= _MAX_RESULT_CHARS else text[:_MAX_RESULT_CHARS] + f"\n...[truncated, {len(text) - _MAX_RESULT_CHARS} chars]"


def _client(ctx: RunContext[PydanticRunDeps]) -> Any:
    if ctx.deps.shuiyuan_client is None:
        raise ToolFailed("Shuiyuan integration is not configured")
    return ctx.deps.shuiyuan_client


def _authorize(ctx: RunContext[PydanticRunDeps], name: str, args: dict[str, Any], confirm: bool = False) -> None:
    policy = ctx.deps.permission_policy
    if policy is None:
        return
    decision = policy.decide(
        name, args, "external_write",
        mode=getattr(ctx.deps.owner, "approvalMode", None),
        require_confirm=confirm,
    )
    if decision.action == "deny":
        raise ToolFailed(decision.reason)
    if decision.action == "approval" and not ctx.tool_call_approved:
        raise ApprovalRequired(metadata={"reason": decision.reason, "risk_hint": decision.risk_hint})


def _post_list(data: dict[str, Any]) -> list[dict[str, Any]]:
    posts = (data.get("post_stream") or {}).get("posts") or data.get("posts") or []
    return posts if isinstance(posts, list) else []


def _single_post_number(data: dict[str, Any]) -> int:
    posts = _post_list(data)
    if len(posts) == 1 and isinstance(posts[0], dict) and isinstance(posts[0].get("post_number"), int):
        return max(0, posts[0]["post_number"])
    return 0


def _inject_dice(data: dict[str, Any], username: str = "") -> None:
    for post in _post_list(data):
        if not isinstance(post, dict):
            continue
        content = post.get("raw") or post.get("cooked") or post.get("plain_text") or ""
        if post.get("cooked") and not post.get("raw"):
            content = re.sub(r"<[^>]+>", "", content).strip()
        match = detectDice(str(content))
        if match is None:
            continue
        if match.mentioned and match.mentioned != username:
            post["dice_at_other"] = match.mentioned
        else:
            post["dice_nums"] = match.nums
            post["dice_max"] = match.max_val


def _image_urls(post: dict[str, Any]) -> list[str]:
    urls: list[str] = []
    for expression, source in ((_IMG_TAG_RE, str(post.get("cooked") or "")), (_MD_IMG_RE, str(post.get("raw") or ""))):
        for match in expression.finditer(source):
            url = match.group(1).strip()
            if url and not any(segment in url for segment in _NOISE_SEGMENTS) and url not in urls:
                urls.append(url)
    return urls


def _sniff_mime(content: bytes) -> str:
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


def buildAsyncShuiyuanToolset(
    *, include_writes: bool = True, include_images: bool = True
) -> FunctionToolset:
    toolset = FunctionToolset(id="shuiyuan-async")

    @toolset.tool
    async def search_shuiyuan(ctx: RunContext[PydanticRunDeps], query: str) -> str:
        """Search topics on the Shuiyuan forum."""
        if not query.strip():
            raise ToolFailed("query is required")
        try:
            return _truncate(await asyncio.to_thread(_client(ctx).search, query))
        except ShuiyuanApiError as error:
            raise ToolFailed(str(error)) from error

    @toolset.tool
    async def get_shuiyuan_user(ctx: RunContext[PydanticRunDeps], username: str) -> str:
        """Get a Shuiyuan user profile."""
        if not username.strip():
            raise ToolFailed("username is required")
        try:
            return _truncate(await asyncio.to_thread(_client(ctx).getUser, username))
        except ShuiyuanApiError as error:
            raise ToolFailed(str(error)) from error

    @toolset.tool
    async def check_shuiyuan_replies(
        ctx: RunContext[PydanticRunDeps],
        after_notification_id: int = 0,
        unread_only: bool = True,
        limit: int = 20,
    ) -> str:
        """Poll reply notifications without marking them read."""
        if after_notification_id < 0 or not 1 <= limit <= 50:
            raise ToolFailed("after_notification_id must be >= 0 and limit must be between 1 and 50")
        try:
            client = _client(ctx)
            types = await asyncio.to_thread(client.getNotificationTypes)
            replied = types.get("replied")
            if not isinstance(replied, int):
                raise ShuiyuanApiError("notification_types does not define replied")
            data = await asyncio.to_thread(client.getNotifications)
            notifications = data.get("notifications", [])
            replies: list[dict[str, Any]] = []
            observed: list[int] = []
            for notification in notifications if isinstance(notifications, list) else []:
                if not isinstance(notification, dict) or not isinstance(notification.get("id"), int):
                    continue
                nid = notification["id"]
                observed.append(nid)
                if nid <= after_notification_id or notification.get("notification_type") != replied:
                    continue
                if unread_only and notification.get("read") is True:
                    continue
                data_block = notification.get("data") if isinstance(notification.get("data"), dict) else {}
                topic_id, post_number = notification.get("topic_id"), notification.get("post_number")
                if not isinstance(topic_id, int) or not isinstance(post_number, int):
                    continue
                replies.append({
                    "notification_id": nid, "read": bool(notification.get("read", False)),
                    "created_at": notification.get("created_at"), "username": data_block.get("username"),
                    "display_username": data_block.get("display_username"), "topic_title": data_block.get("topic_title"),
                    "topic_id": topic_id, "post_number": post_number,
                    "url": client.postUrl(topic_id, post_number),
                })
            replies.sort(key=lambda item: item["notification_id"])
            returned = replies[:limit]
            latest = returned[-1]["notification_id"] if returned else max([after_notification_id, *observed])
            return _truncate({
                "replies": returned, "count": len(returned), "has_more": len(replies) > limit,
                "latest_notification_id": latest, "unread_only": unread_only,
            })
        except ShuiyuanApiError as error:
            raise ToolFailed(str(error)) from error

    @toolset.tool
    async def read_shuiyuan_topic(
        ctx: RunContext[PydanticRunDeps],
        topic_id: int,
        post_number: int = 0,
        visible_floor: int = 0,
        page: int = 0,
    ) -> str:
        """Read a topic, optionally focusing one stable post or visible floor."""
        if topic_id <= 0 or any(value < 0 for value in (post_number, visible_floor, page)):
            raise ToolFailed("topic_id must be positive and optional positions must be non-negative")
        if sum(value > 0 for value in (post_number, visible_floor, page)) > 1:
            raise ToolFailed("Use only one of post_number, visible_floor, or page")
        try:
            client = _client(ctx)
            data = await asyncio.to_thread(
                client.readVisibleFloor, topic_id, visible_floor
            ) if visible_floor else await asyncio.to_thread(
                client.readTopic, topic_id, post_number=post_number, page=page
            )
            if post_number:
                exact = [post for post in _post_list(data) if isinstance(post, dict) and post.get("post_number") == post_number]
                if not exact:
                    raise ToolFailed(_truncate({"error": "requested post_number was not returned", "requested_post_number": post_number}))
                data = {key: data[key] for key in ("id", "title", "slug", "posts_count") if key in data} | {"post_stream": {"posts": exact}}
            _inject_dice(data, await asyncio.to_thread(client.getCurrentUsername))
            target = post_number or _single_post_number(data)
            if target:
                await asyncio.to_thread(client.setReplyTarget, topic_id, target)
            return _truncate(data)
        except ShuiyuanApiError as error:
            raise ToolFailed(str(error)) from error

    @toolset.tool
    async def read_shuiyuan_posts(
        ctx: RunContext[PydanticRunDeps], topic_id: int, post_ids: list[int]
    ) -> str:
        """Read up to 20 specific global post IDs."""
        if topic_id <= 0 or not post_ids:
            raise ToolFailed("topic_id and a non-empty post_ids array are required")
        requested = [int(value) for value in post_ids[:20]]
        try:
            client = _client(ctx)
            data = await asyncio.to_thread(client.readPosts, topic_id, requested)
            posts = _post_list(data)
            returned = [post.get("id") for post in posts if isinstance(post, dict) and isinstance(post.get("id"), int)]
            missing = [value for value in requested if value not in returned]
            if missing:
                raise ToolFailed(_truncate({"error": "one or more requested post_ids were not returned", "missing_post_ids": missing, "returned_post_ids": returned}))
            _inject_dice(data, await asyncio.to_thread(client.getCurrentUsername))
            target = _single_post_number(data)
            if target:
                await asyncio.to_thread(client.setReplyTarget, topic_id, target)
            return _truncate(data)
        except ShuiyuanApiError as error:
            raise ToolFailed(str(error)) from error

    if include_writes:
        @toolset.tool(sequential=True)
        async def like_shuiyuan_post(ctx: RunContext[PydanticRunDeps], post_id: int) -> str:
            """Like a Shuiyuan post after policy approval."""
            _authorize(ctx, "like_shuiyuan_post", {"post_id": post_id})
            try:
                return _truncate(await asyncio.to_thread(_client(ctx).likePost, int(post_id)))
            except (ShuiyuanApiError, TypeError, ValueError) as error:
                raise ToolFailed(str(error)) from error

        @toolset.tool(sequential=True)
        async def react_shuiyuan_post(ctx: RunContext[PydanticRunDeps], post_id: int, reaction: str) -> str:
            """React to a Shuiyuan post after policy approval."""
            _authorize(ctx, "react_shuiyuan_post", {"post_id": post_id, "reaction": reaction})
            if post_id <= 0 or not reaction.strip():
                raise ToolFailed("post_id must be positive and reaction is required")
            try:
                return _truncate(await asyncio.to_thread(_client(ctx).reactToPost, int(post_id), reaction))
            except ShuiyuanApiError as error:
                raise ToolFailed(str(error)) from error

        @toolset.tool(sequential=True)
        async def create_shuiyuan_topic(ctx: RunContext[PydanticRunDeps], title: str, raw: str, category: int = 0) -> str:
            """Create a Shuiyuan topic after mandatory approval."""
            _authorize(ctx, "create_shuiyuan_topic", {"title": title}, True)
            if not title or not raw:
                raise ToolFailed("title and raw are required")
            try:
                return _truncate(await asyncio.to_thread(_client(ctx).createTopic, title, raw, int(category or 0)))
            except (ShuiyuanApiError, TypeError, ValueError) as error:
                raise ToolFailed(str(error)) from error

        @toolset.tool(sequential=True)
        async def reply_shuiyuan(
            ctx: RunContext[PydanticRunDeps],
            topic_id: int,
            raw: str = "",
            dice_nums: int = 0,
            dice_max: int = 0,
        ) -> str:
            """Reply to a Shuiyuan topic after mandatory approval.

            topic_id must never be guessed: use a topic ID the user gave
            (or linked) or one returned by read_shuiyuan_* in this
            conversation, so the reply lands on the topic the user actually
            means; if ambiguous, ask the user first.
            """
            _authorize(ctx, "reply_shuiyuan", {"topic_id": topic_id}, True)
            if topic_id <= 0:
                raise ToolFailed("topic_id must be positive")
            client = _client(ctx)
            reply_to = await asyncio.to_thread(client.replyTarget, topic_id)
            if dice_nums > 0 and dice_max > 0:
                raw = rollDice(DiceMatch(nums=dice_nums, max_val=dice_max))
            if not raw:
                raise ToolFailed("topic_id and raw are required")
            try:
                return _truncate(await asyncio.to_thread(client.reply, topic_id, raw, reply_to))
            except ShuiyuanApiError as error:
                raise ToolFailed(str(error)) from error

    if include_images:
        @toolset.tool
        async def extract_shuiyuan_images(
            ctx: RunContext[PydanticRunDeps], topic_id: int, post_number: int = 0, max_images: int = 5
        ) -> str:
            """Download topic images into the current owner's attachment store."""
            client = _client(ctx)
            attachments = ctx.deps.attachment_service
            if attachments is None:
                raise ToolFailed("Attachments are not configured")
            if topic_id <= 0:
                raise ToolFailed("topic_id must be positive")
            max_images = max(1, min(int(max_images), 20))
            try:
                data = await asyncio.to_thread(client.readTopic, topic_id, post_number=post_number)
            except Exception as error:
                raise ToolFailed(f"Failed to read topic: {error}") from error
            extracted: list[dict[str, Any]] = []
            for post in _post_list(data):
                if not isinstance(post, dict):
                    continue
                for url in _image_urls(post):
                    if len(extracted) >= max_images:
                        break
                    try:
                        content = await asyncio.to_thread(client.download, url)
                        filename = f"shuiyuan_{topic_id}_p{post.get('post_number', '')}_{Path(url.split('?')[0]).name or 'image_' + str(len(extracted) + 1)}"
                        attachment = await asyncio.to_thread(
                            attachments.createAttachment,
                            session_id=ctx.deps.owner_id,
                            content=content,
                            filename=filename,
                            mime_type=_sniff_mime(content),
                            source=SOURCE_FORUM_IMAGE,
                            original_path=url,
                        )
                    except Exception:
                        continue
                    extracted.append({"attachment_id": attachment.attachment_id, "filename": filename, "mime_type": _sniff_mime(content), "url": url})
            if not extracted:
                raise ToolFailed(f"No images found in topic {topic_id} (or all downloads failed).")
            return _truncate({"topic_id": topic_id, "images": extracted})

    return toolset
