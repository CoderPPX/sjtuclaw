"""Typed asynchronous Shuiyuan forum tools."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pydantic_ai import ApprovalRequired, BinaryContent, RunContext, ToolFailed, ToolReturn
from pydantic_ai.toolsets import FunctionToolset

from agent.attachments.Attachment import SOURCE_FORUM_AVATAR, SOURCE_FORUM_IMAGE
from agent.integrations.shuiyuan.DiceCommand import DiceMatch, detectDice, rollDice
from agent.integrations.shuiyuan.ShuiyuanClient import ShuiyuanApiError
from agent.runtime.RunDeps import PydanticRunDeps


_MAX_RESULT_CHARS = 8000
_MAX_REPLY_IMAGES = 4
_IMG_TAG_RE = re.compile(r'<img[^>]+src=["\']([^"\']+)["\']', re.IGNORECASE)
_MD_IMG_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)")
_NOISE_SEGMENTS = ("/images/emoji/", "/user_avatar/")
CULTURE_GUIDE_PATH = Path("skills/shuiyuan/references/culture-guide.md")
_MAX_TERM_LENGTH = 200
_DEFAULT_MAX_CHARS = 4000
_MAX_CHARS = 12000


def _truncate(data: Any, max_chars: int | None = None) -> str:
    limit = int(max_chars) if max_chars and int(max_chars) > 0 else _MAX_RESULT_CHARS
    text = json.dumps(data, ensure_ascii=False, indent=2)
    return text if len(text) <= limit else text[:limit] + f"\n...[truncated, {len(text) - limit} chars]"


def _client(ctx: RunContext[PydanticRunDeps]) -> Any:
    if ctx.deps.shuiyuan_client is None:
        raise ToolFailed("Shuiyuan integration is not configured")
    return ctx.deps.shuiyuan_client


def _charLimit(ctx: RunContext[PydanticRunDeps]) -> int:
    """Per-tool-result char cap (config/runtime.json max_tool_result_chars)."""
    limit = getattr(ctx.deps, "tool_result_char_limit", None)
    return int(limit) if limit and int(limit) > 0 else _MAX_RESULT_CHARS


def _authorize(ctx: RunContext[PydanticRunDeps], name: str, args: dict[str, Any], confirm: bool = False) -> None:
    policy = ctx.deps.permission_policy
    if policy is None:
        return
    decision = policy.decide(
        name, args, "external_write",
        mode=ctx.deps.owner.approval_mode,
        require_confirm=confirm,
    )
    if decision.action == "deny":
        raise ToolFailed(decision.reason)
    if decision.action == "approval" and not ctx.tool_call_approved:
        raise ApprovalRequired(metadata={"reason": decision.reason, "risk_hint": decision.risk_hint})


def _parseTopicUrl(url: str, site: str) -> tuple[int, int]:
    """Resolve a pasted topic link to ``(topic_id, post_number)``.

    The trailing number of a Discourse topic URL is a post_number (the
    topic's own allocation sequence, gaps from deleted posts included) -
    NOT a visible-floor index, which is why link pasting used to break
    against ``visible_floor`` bounds. Accepts ``/t/<slug>/<id>[/<n>]``,
    the short ``/t/<id>`` form, query strings and trailing slashes; a
    non-numeric tail (``/t/<id>/last``) simply means "topic, no focus".
    """
    raw = str(url).strip()
    parsed = urlparse(raw if "//" in raw else f"https://{raw}")
    host = (parsed.netloc or "").lower()
    site_host = urlparse(site).netloc.lower()
    if host and site_host and host != site_host:
        raise ToolFailed(f"链接 {host!r} 不是当前水源站点 {site_host!r}")
    match = re.search(r"/t/(?:([^/]+)/)?(\d+)(?:/(\d+))?", parsed.path)
    if not match:
        raise ToolFailed(f"无法从链接解析话题（应为 /t/<slug>/<topic_id>[/<楼层>]）: {url!r}")
    return int(match.group(2)), int(match.group(3) or 0)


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


def _sections(markdown: str) -> list[str]:
    sections: list[str] = []
    current: list[str] = []
    for line in markdown.splitlines():
        if line.startswith("## ") and current:
            sections.append("\n".join(current).strip())
            current = []
        current.append(line)
    if current:
        sections.append("\n".join(current).strip())
    return [section for section in sections if section]


async def downloadShuiyuanAvatar(
    client: Any,
    attachments: Any,
    owner_id: str,
    *,
    username: str,
    template: str,
    size: int,
) -> tuple[dict[str, Any], bytes]:
    """Download and store a user avatar; returns (payload, image bytes).

    Discourse serves avatars off ``avatar_template`` by replacing its
    ``{size}`` placeholder (supported 8-1000); the client resolves relative
    paths against the forum site. Downloads go through the client so the API
    key never reaches another host. The bytes are returned separately so the
    caller can attach them to the tool result (same-turn visibility).
    """
    if not isinstance(template, str) or not template.strip():
        raise ToolFailed(f"user {username!r} has no avatar_template")
    # size=0 means "use the configured default"; clamp to Discourse's 8-1000.
    requested = int(size) if size and int(size) > 0 else client.avatarSize
    resolved = max(8, min(requested, 1000))
    url = await asyncio.to_thread(client.avatarUrl, template, resolved)
    content = await asyncio.to_thread(client.download, url)
    mime_type = _sniff_mime(content)
    extension = {
        "image/png": "png", "image/jpeg": "jpg", "image/gif": "gif",
        "image/webp": "webp", "image/svg+xml": "svg",
    }.get(mime_type, "png")
    filename = f"shuiyuan_avatar_{username}.{extension}"
    attachment = await asyncio.to_thread(
        attachments.createAttachment,
        session_id=owner_id,
        content=content,
        filename=filename,
        mime_type=mime_type,
        source=SOURCE_FORUM_AVATAR,
        original_path=url,
    )
    avatar = {
        "attachment_id": attachment.attachment_id,
        "filename": filename,
        "mime_type": mime_type,
        "size": resolved,
        "url": url,
    }
    return avatar, content


def readShuiyuanCulture(term: str, max_chars: int = _DEFAULT_MAX_CHARS) -> str:
    """Return bounded culture-guide excerpts matching a Shuiyuan term."""
    normalized = str(term).strip()
    if not normalized:
        raise ToolFailed("term is required")
    if len(normalized) > _MAX_TERM_LENGTH:
        raise ToolFailed(f"term must be at most {_MAX_TERM_LENGTH} characters")
    try:
        markdown = CULTURE_GUIDE_PATH.read_text(encoding="utf-8")
    except OSError as error:
        raise ToolFailed(f"Shuiyuan culture guide is unavailable: {error}") from error

    matches = [
        section for section in _sections(markdown)
        if normalized.casefold() in section.casefold()
    ]
    limit = max(256, min(int(max_chars), _MAX_CHARS))
    if not matches:
        return f"No Shuiyuan culture-guide entry matched {normalized!r}."
    result = "\n\n".join(matches)
    if len(result) > limit:
        result = result[:limit].rstrip() + "\n…[culture guide excerpt truncated]"
    return result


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
            return _truncate(await asyncio.to_thread(_client(ctx).search, query), _charLimit(ctx))
        except ShuiyuanApiError as error:
            raise ToolFailed(str(error)) from error

    @toolset.tool
    async def get_shuiyuan_user_info(ctx: RunContext[PydanticRunDeps], username: str) -> str:
        """Get a Shuiyuan user's profile JSON (badges, groups, bio, avatar_template)."""
        if not username.strip():
            raise ToolFailed("username is required")
        client = _client(ctx)
        try:
            data = await asyncio.to_thread(client.getUser, username)
        except ShuiyuanApiError as error:
            raise ToolFailed(str(error)) from error
        return _truncate(data, _charLimit(ctx))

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
            }, _charLimit(ctx))
        except ShuiyuanApiError as error:
            raise ToolFailed(str(error)) from error

    @toolset.tool
    async def read_shuiyuan_topic(
        ctx: RunContext[PydanticRunDeps],
        topic_id: int = 0,
        url: str = "",
        post_number: int = 0,
        visible_floor: int = 0,
        page: int = 0,
    ) -> str:
        """Read a topic, optionally focusing one post or visible floor. 用户消息里带水源链接时，直接把原链接传给 url —— 工具自行解析 topic_id 和楼层，链接尾数按 post_number 处理（不要用 visible_floor 去猜链接尾数，删除楼层会造成编号空洞）。

        Args:
            topic_id: Numeric topic id; omit when url is given.
            url: A pasted shuiyuan topic link, e.g.
                https://shuiyuan.sjtu.edu.cn/t/topic/467752/1695. The tool
                parses topic_id and the trailing post_number itself; a link
                without a numeric tail reads the topic from its start.
            post_number: Focus one post by topic-local post_number.
            visible_floor: Focus the Nth currently-visible post (1-based).
            page: 1-based page into the post stream.
        """
        url_text = str(url or "").strip()
        if url_text and (topic_id or post_number or visible_floor or page):
            raise ToolFailed("url 已含话题与楼层定位，不要再传 topic_id/post_number/visible_floor/page")
        if url_text:
            try:
                client = _client(ctx)
                topic_id, post_number = _parseTopicUrl(url_text, client.site)
            except ShuiyuanApiError as error:
                raise ToolFailed(str(error)) from error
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
                    raise ToolFailed(_truncate({"error": "requested post_number was not returned", "requested_post_number": post_number}, _charLimit(ctx)))
                data = {key: data[key] for key in ("id", "title", "slug", "posts_count") if key in data} | {"post_stream": {"posts": exact}}
            _inject_dice(data, await asyncio.to_thread(client.getCurrentUsername))
            target = post_number or _single_post_number(data)
            if target:
                await asyncio.to_thread(client.setReplyTarget, topic_id, target)
            return _truncate(data, _charLimit(ctx))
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
                raise ToolFailed(_truncate({"error": "one or more requested post_ids were not returned", "missing_post_ids": missing, "returned_post_ids": returned}, _charLimit(ctx)))
            _inject_dice(data, await asyncio.to_thread(client.getCurrentUsername))
            target = _single_post_number(data)
            if target:
                await asyncio.to_thread(client.setReplyTarget, topic_id, target)
            return _truncate(data, _charLimit(ctx))
        except ShuiyuanApiError as error:
            raise ToolFailed(str(error)) from error

    if include_writes:
        @toolset.tool(sequential=True)
        async def like_shuiyuan_post(ctx: RunContext[PydanticRunDeps], post_id: int) -> str:
            """Like a Shuiyuan post after policy approval."""
            _authorize(ctx, "like_shuiyuan_post", {"post_id": post_id})
            try:
                return _truncate(await asyncio.to_thread(_client(ctx).likePost, int(post_id)), _charLimit(ctx))
            except (ShuiyuanApiError, TypeError, ValueError) as error:
                raise ToolFailed(str(error)) from error

        @toolset.tool(sequential=True)
        async def react_shuiyuan_post(ctx: RunContext[PydanticRunDeps], post_id: int, reaction: str) -> str:
            """React to a Shuiyuan post after policy approval."""
            _authorize(ctx, "react_shuiyuan_post", {"post_id": post_id, "reaction": reaction})
            if post_id <= 0 or not reaction.strip():
                raise ToolFailed("post_id must be positive and reaction is required")
            try:
                return _truncate(await asyncio.to_thread(_client(ctx).reactToPost, int(post_id), reaction), _charLimit(ctx))
            except ShuiyuanApiError as error:
                raise ToolFailed(str(error)) from error

        @toolset.tool(sequential=True)
        async def create_shuiyuan_topic(ctx: RunContext[PydanticRunDeps], title: str, raw: str, category: int = 0) -> str:
            """Create a Shuiyuan topic after mandatory approval."""
            _authorize(ctx, "create_shuiyuan_topic", {"title": title}, True)
            if not title or not raw:
                raise ToolFailed("title and raw are required")
            try:
                return _truncate(await asyncio.to_thread(_client(ctx).createTopic, title, raw, int(category or 0)), _charLimit(ctx))
            except (ShuiyuanApiError, TypeError, ValueError) as error:
                raise ToolFailed(str(error)) from error

        @toolset.tool(sequential=True)
        async def reply_shuiyuan(
            ctx: RunContext[PydanticRunDeps],
            topic_id: int,
            raw: str = "",
            dice_nums: int = 0,
            dice_max: int = 0,
            attachment_ids: list[str] | None = None,
        ) -> str:
            """Reply to a Shuiyuan topic after mandatory approval.

            topic_id must never be guessed: use a topic ID the user gave
            (or linked) or one returned by read_shuiyuan_* in this
            conversation, so the reply lands on the topic the user actually
            means; if ambiguous, ask the user first. attachment_ids (max 4)
            reference image attachments already in the store (uploads,
            extracted forum images, avatars, generated images); each is
            uploaded to the forum and appended to the reply as image markdown.
            """
            ids = [str(value).strip() for value in (attachment_ids or []) if str(value).strip()]
            if len(ids) > _MAX_REPLY_IMAGES:
                raise ToolFailed(f"at most {_MAX_REPLY_IMAGES} images per reply")
            _authorize(ctx, "reply_shuiyuan", {"topic_id": topic_id, "attachment_ids": ids}, True)
            if topic_id <= 0:
                raise ToolFailed("topic_id must be positive")
            client = _client(ctx)
            reply_to = await asyncio.to_thread(client.replyTarget, topic_id)
            if dice_nums > 0 and dice_max > 0:
                raw = rollDice(DiceMatch(nums=dice_nums, max_val=dice_max))
            if not raw and not ids:
                raise ToolFailed("topic_id and raw are required")
            uploads: list[dict[str, str]] = []
            if ids:
                service = ctx.deps.attachment_service
                if service is None:
                    raise ToolFailed("Attachments are not configured")
                for attachment_id in ids:
                    try:
                        attachment = await asyncio.to_thread(
                            service.get, ctx.deps.owner_id, attachment_id
                        )
                    except Exception:
                        attachment = None
                    if attachment is None:
                        raise ToolFailed(f"Attachment not found: {attachment_id}")
                    if not str(attachment.mime_type).startswith("image/"):
                        raise ToolFailed(
                            f"attachment {attachment_id} is not an image "
                            f"({attachment.mime_type})"
                        )
                    content = await asyncio.to_thread(
                        service.loadContent, ctx.deps.owner_id, attachment_id
                    )
                    if not content:
                        raise ToolFailed(f"Attachment content missing: {attachment_id}")
                    try:
                        uploaded = await asyncio.to_thread(
                            client.uploadImage, content, attachment.filename, attachment.mime_type,
                        )
                    except ShuiyuanApiError as error:
                        raise ToolFailed(str(error)) from error
                    uploads.append({
                        "attachment_id": attachment_id,
                        "filename": attachment.filename,
                        "short_url": uploaded["short_url"],
                    })
            if uploads:
                image_md = "\n\n".join(
                    f"![{item['filename']}]({item['short_url']})" for item in uploads
                )
                raw = f"{raw}\n\n{image_md}" if raw else image_md
            try:
                result = await asyncio.to_thread(client.reply, topic_id, raw, reply_to)
            except ShuiyuanApiError as error:
                raise ToolFailed(str(error)) from error
            return _truncate({
                "post": result,
                "images": len(uploads),
                "uploads": uploads,
            }, _charLimit(ctx))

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
            return _truncate({"topic_id": topic_id, "images": extracted}, _charLimit(ctx))

        @toolset.tool
        async def get_shuiyuan_user_avatar(
            ctx: RunContext[PydanticRunDeps],
            username: str,
            template: str = "",
            size: int = 0,
        ) -> str | ToolReturn:
            """Download a Shuiyuan user's avatar into the attachment store.

            The image is attached to this tool result directly, so
            vision-capable models see it immediately; it also stays in the
            attachment store and is re-injected on later turns, and can be
            referenced by reply_shuiyuan via its attachment_id. Pass the
            avatar_template string from a profile or post JSON as `template`
            to skip the profile lookup; 0 for `size` uses the configured
            avatar_size (Discourse supports 8-1000).
            """
            if not username.strip():
                raise ToolFailed("username is required")
            client = _client(ctx)
            if not template.strip():
                try:
                    data = await asyncio.to_thread(client.getUser, username)
                except ShuiyuanApiError as error:
                    raise ToolFailed(str(error)) from error
                user = data.get("user") if isinstance(data, dict) else None
                found = user.get("avatar_template") if isinstance(user, dict) else None
                if not isinstance(found, str) or not found.strip():
                    raise ToolFailed(f"user {username!r} has no avatar_template")
                template = found
            attachments = ctx.deps.attachment_service
            if attachments is None:
                raise ToolFailed("Attachments are not configured")
            try:
                avatar, content = await downloadShuiyuanAvatar(
                    client, attachments, ctx.deps.owner_id,
                    username=username.strip(), template=template.strip(), size=size,
                )
            except ShuiyuanApiError as error:
                raise ToolFailed(str(error)) from error
            except Exception as error:
                raise ToolFailed(f"Failed to fetch avatar: {error}") from error
            return ToolReturn(
                return_value=_truncate({
                    "avatar": avatar,
                    "note": "头像已存入附件库并随本结果直接注入：你现在就能看到图片；"
                            "下一轮用户发言时仍会重新注入一次，之后仅保留引用，"
                            "跨轮引用用 attachment_id（reply_shuiyuan 携带发帖即可）。",
                }, _charLimit(ctx)),
                content=[BinaryContent(data=content, media_type=avatar["mime_type"])],
            )

    @toolset.tool_plain
    def read_shuiyuan_culture(
        term: str,
        max_chars: int = _DEFAULT_MAX_CHARS,
    ) -> str:
        """Explain an unfamiliar Shuiyuan slang term, meme, emoji, or context."""
        return readShuiyuanCulture(term, max_chars)

    return toolset
