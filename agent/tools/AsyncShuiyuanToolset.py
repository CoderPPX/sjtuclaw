"""Typed asynchronous Shuiyuan forum tools."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

from pydantic import StrictInt
from pydantic_ai import ApprovalRequired, BinaryContent, RunContext, ToolFailed, ToolReturn
from pydantic_ai.toolsets import FunctionToolset

from agent.attachments.Attachment import SOURCE_FORUM_AVATAR, SOURCE_FORUM_IMAGE
from agent.integrations.shuiyuan.DiceCommand import DiceMatch, detectDice, rollDice
from agent.integrations.shuiyuan.ShuiyuanClient import ShuiyuanApiError
from agent.runtime.RunDeps import PydanticRunDeps, approvalMode


_MAX_REPLY_IMAGES = 4
_IMG_TAG_RE = re.compile(r'<img[^>]+src=["\']([^"\']+)["\']', re.IGNORECASE)
_MD_IMG_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)")
_NOISE_SEGMENTS = ("/images/emoji/", "/user_avatar/")
CULTURE_GUIDE_PATH = Path("skills/shuiyuan/references/culture-guide.md")
_MAX_TERM_LENGTH = 200
_DEFAULT_MAX_CHARS = 4000
_MAX_CHARS = 12000


def _payload(data: Any, *_unused: Any) -> str:
    return json.dumps(data, ensure_ascii=False)


def _positive(value: int, label: str) -> None:
    if type(value) is not int or value < 1:
        raise ToolFailed(f"{label} must be a positive integer")


def _postPayload(post: dict[str, Any], replies: list[int] | None = None) -> dict[str, Any]:
    reactions = {}
    for item in post.get("retorts") or []:
        if isinstance(item, dict):
            reactions[str(item.get("emoji", ""))] = len(item.get("usernames") or []) if isinstance(item.get("usernames"), list) else item.get("count", 0)
    parent = post.get("reply_to_post_number")
    result = {"post_number": post.get("post_number"), "username": post.get("username"),
        "name": post.get("name"), "created_at": post.get("created_at"),
        "reply_to": parent if type(parent) is int and parent > 0 else None,
        "replies": replies,
        "content_format": "discourse" if isinstance(post.get("raw"), str) else "html",
        "content": post.get("raw") if isinstance(post.get("raw"), str) else post.get("cooked"),
        "likes": next((a.get("count", 0) for a in post.get("actions_summary", []) if a.get("id") == 2), 0),
        "reactions": reactions}
    polls = [summary for poll in post.get("polls") or []
             if isinstance(poll, dict) and (summary := _pollSummary(poll)) is not None]
    if polls:
        result["polls"] = polls
    for key in ("dice_nums", "dice_max", "dice_at_other"):
        if key in post:
            result[key] = post[key]
    return result


_REPLY_CONCURRENCY = 4


async def _replyNumbers(client: Any, posts: list[dict[str, Any]]) -> dict[int, list[int] | None]:
    """Direct visible reply post_numbers per post; null means the lookup failed."""
    results: dict[int, list[int] | None] = {}
    targets: list[dict[str, Any]] = []
    for post in posts:
        number = post.get("post_number")
        if type(number) is not int:
            continue
        reply_count = post.get("reply_count")
        if type(reply_count) is int and reply_count > 0:
            results[number] = None
            if type(post.get("id")) is int:
                targets.append(post)
        else:
            results[number] = []

    semaphore = asyncio.Semaphore(_REPLY_CONCURRENCY)

    async def fetch(post: dict[str, Any]) -> None:
        async with semaphore:
            try:
                children = await asyncio.to_thread(client.getPostReplies, post["id"])
            except ShuiyuanApiError:
                results[post["post_number"]] = None
                return
            numbers: list[int] = []
            for child in children:
                number = child.get("post_number") if isinstance(child, dict) else None
                if type(number) is int and number not in numbers:
                    numbers.append(number)
            results[post["post_number"]] = numbers

    if targets:
        await asyncio.gather(*(fetch(post) for post in targets))
    return results


def _pollSummary(poll: dict[str, Any]) -> dict[str, Any] | None:
    name = poll.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    title = poll.get("title")
    return {"name": name, "title": title if isinstance(title, str) else None}


def _pollDetail(poll: dict[str, Any]) -> dict[str, Any]:
    options = [o for o in poll.get("options") or [] if isinstance(o, dict)]
    result = {
        "name": poll.get("name"),
        "title": poll.get("title") if isinstance(poll.get("title"), str) else None,
        "type": poll.get("type"),
        "status": poll.get("status"),
        "closes_at": poll.get("close"),
        "results_visibility": poll.get("results"),
        "results_available": any(isinstance(o.get("votes"), int) for o in options),
        "voter_count": poll.get("voters"),
        "option_content_format": "html",
        "options": [{"id": o.get("id"), "content": o.get("html"), "votes": o.get("votes")} for o in options],
    }
    for key in ("min", "max", "step", "ranked_choice_outcome"):
        if key in poll:
            result[key] = poll[key]
    return result


_VOTER_LIMIT = 50
_VOTER_PAGE_CAP = 40


def _voterEntryCount(page: list | dict) -> int:
    if isinstance(page, list):
        return len(page)
    return sum(len(v) for v in page.values() if isinstance(v, list))


def _mergeVoterPages(pages: list) -> list | dict:
    if isinstance(pages[0], list):
        merged: list = []
        for page in pages:
            merged.extend(page)
        return merged
    merged_dict: dict = {}
    for page in pages:
        for digest, entries in page.items():
            if not isinstance(entries, list):
                raise ShuiyuanApiError("voters response has an unexpected shape")
            merged_dict.setdefault(digest, []).extend(entries)
    return merged_dict


def _fetchPollVoters(client: Any, post_id: int, poll_name: str) -> tuple[list | dict, bool]:
    pages: list = []
    for page in range(1, _VOTER_PAGE_CAP + 1):
        data = client.getPollVoters(post_id, poll_name, _VOTER_LIMIT, page)
        voters = data.get("voters") if isinstance(data, dict) else None
        if voters is not None and not isinstance(voters, (list, dict)):
            raise ShuiyuanApiError("voters response has an unexpected shape")
        if not voters:  # voters:null / empty is Discourse's "no rows on this page"
            return (_mergeVoterPages(pages) if pages else []), True
        pages.append(voters)
        if _voterEntryCount(voters) < _VOTER_LIMIT:
            return _mergeVoterPages(pages), True
    return _mergeVoterPages(pages), False


def _voterUsernames(entries: list) -> list[str]:
    """Discourse voter entries: plain user, {rank, user} or {rank: user}; keep usernames only."""
    usernames: list[str] = []
    for entry in entries:
        user = entry
        if isinstance(entry, dict):
            if isinstance(entry.get("user"), dict):
                user = entry["user"]
            elif "username" not in entry and len(entry) == 1 and isinstance(next(iter(entry.values()), None), dict):
                user = next(iter(entry.values()))
        if isinstance(user, dict) and isinstance(user.get("username"), str) and user["username"]:
            usernames.append(user["username"])
            continue
        raise ShuiyuanApiError("voters response has an unexpected entry shape")
    return usernames


def _attachPollVoters(detail: dict[str, Any], raw: list | dict) -> None:
    if isinstance(raw, list):
        detail["voters"] = _voterUsernames(raw)
        return
    by_digest = {o.get("id"): o for o in detail["options"]}
    for digest, entries in raw.items():
        option = by_digest.get(digest)
        if option is None:
            raise ShuiyuanApiError(f"voters reference an unknown option: {digest!r}")
        option["voters"] = _voterUsernames(entries)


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
        mode=approvalMode(ctx.deps),
        require_confirm=confirm,
    )
    if decision.action == "deny":
        raise ToolFailed(decision.reason)
    if decision.action == "approval" and not ctx.tool_call_approved:
        raise ApprovalRequired(metadata={"reason": decision.reason, "risk_hint": decision.risk_hint, "arguments": args})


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


def buildAsyncShuiyuanToolset() -> FunctionToolset:
    toolset = FunctionToolset(id="shuiyuan-async")

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def search_shuiyuan(ctx: RunContext[PydanticRunDeps], query: str, page: StrictInt = 1) -> str:
        """Search topic titles and post bodies. excerpt is a search snippet, not full content."""
        if not query.strip():
            raise ToolFailed("query is required")
        _positive(page, "page")
        try:
            client = _client(ctx)
            data = await asyncio.to_thread(client.search, query, page)
            topics = {t["id"]: t for t in data.get("topics", [])}
            hits = []
            for post in data.get("posts", []):
                tid = post.get("topic_id")
                hits.append({"title": topics.get(tid, {}).get("title"), "topic_id": tid,
                    "post_number": post.get("post_number"), "username": post.get("username"), "name": post.get("name"),
                    "excerpt": post.get("blurb"), "url": client.postUrl(tid, post.get("post_number", 1))})
            more = bool((data.get("grouped_search_result") or {}).get("more_full_page_results"))
            return _payload({"hits": hits, "page": page, "has_more": more, "next_page": page+1 if more else None})
        except ShuiyuanApiError as error:
            raise ToolFailed(str(error)) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def get_shuiyuan_user_info(ctx: RunContext[PydanticRunDeps], username: str) -> str:
        """Get a user's username, name, biography and profile URL; names are always included."""
        if not username.strip():
            raise ToolFailed("username is required")
        client = _client(ctx)
        try:
            data = await asyncio.to_thread(client.getUser, username)
            user = data.get("user") or {}
            return _payload({"username": user.get("username"), "name": user.get("name"),
                "content": user.get("bio_raw") if isinstance(user.get("bio_raw"), str) else user.get("bio_cooked"),
                "content_format": "discourse" if isinstance(user.get("bio_raw"), str) else "html",
                "url": f"{client.site}/u/{username}", "trust_level": user.get("trust_level")})
        except ShuiyuanApiError as error:
            raise ToolFailed(str(error)) from error

    @toolset.tool(metadata={'modes': ['chat', 'session'], 'enabled': False})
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
            return _payload({
                "replies": returned, "count": len(returned), "has_more": len(replies) > limit,
                "latest_notification_id": latest, "unread_only": unread_only,
            })
        except ShuiyuanApiError as error:
            raise ToolFailed(str(error)) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def read_shuiyuan(
        ctx: RunContext[PydanticRunDeps], topic_id: StrictInt, post_numbers: list[StrictInt],
    ) -> str:
        """Read exact Shuiyuan posts by topic-local post_number (URL tail; gaps allowed).

        post_numbers accepts 1..20 exact floors, not visible-floor indices; duplicates
        are collapsed and request order is preserved. A page fetched for one floor also
        satisfies other requested floors on that page, but only requested posts are
        returned. Result has topic_id, title, posts, missing_post_numbers.
        posts[].content is source Markdown or explicitly marked HTML fallback.
        posts[].reply_to is the parent post_number (null for a root post);
        posts[].replies holds visible direct reply post_numbers ([] when none,
        null when that lookup failed). posts[].polls names polls for read_shuiyuan_poll.
        """
        _positive(topic_id, "topic_id")
        if not 1 <= len(post_numbers) <= 20:
            raise ToolFailed("post_numbers must contain 1..20 items")
        for n in post_numbers:
            _positive(n, "post_number")
        wanted = list(dict.fromkeys(post_numbers))
        wanted_set = set(wanted)
        client = _client(ctx)
        found: dict[int, dict[str, Any]] = {}
        title = None
        try:
            for n in wanted:
                if n in found:
                    continue
                try:
                    data = await asyncio.to_thread(client.readTopic, topic_id, post_number=n)
                except ShuiyuanApiError as error:
                    if error.status_code == 404:
                        continue
                    raise
                title = title or data.get("title")
                for post in _post_list(data):
                    number = post.get("post_number")
                    if number in wanted_set and number not in found:
                        found[number] = post
            ordered = [found[n] for n in wanted if n in found]
            _inject_dice({"posts": ordered}, await asyncio.to_thread(client.getCurrentUsername))
            reply_numbers = await _replyNumbers(client, ordered)
            return _payload({
                "topic_id": topic_id,
                "title": title,
                "posts": [_postPayload(post, reply_numbers.get(post.get("post_number"), []))
                          for post in ordered],
                "missing_post_numbers": [n for n in wanted if n not in found],
            })
        except ShuiyuanApiError as error:
            raise ToolFailed(str(error)) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def read_shuiyuan_poll(
        ctx: RunContext[PydanticRunDeps],
        topic_id: StrictInt, post_number: StrictInt,
        poll_name: str = "", include_voter_list: bool = False,
    ) -> str:
        """Read poll results on one Shuiyuan post. Read-only: never votes or changes votes.

        votes=null means results are not visible to the current account, never zero.
        Multi-choice option votes may sum above voter_count. For ranked_choice polls
        read ranked_choice_outcome, not option votes. include_voter_list=true adds the
        voter list when the current account may see it: voters_available=false means
        hidden, not empty, and a list excludes anonymous votes so it can be shorter
        than voter_count. Results are a snapshot at read time.
        """
        _positive(topic_id, "topic_id")
        _positive(post_number, "post_number")
        client = _client(ctx)
        try:
            post = await asyncio.to_thread(client.resolvePost, topic_id, post_number)
            polls = [p for p in post.get("polls") or [] if isinstance(p, dict)]
            if poll_name.strip():
                wanted = [p for p in polls if p.get("name") == poll_name.strip()]
                if not wanted:
                    names = [p.get("name") for p in polls if isinstance(p.get("name"), str)]
                    raise ToolFailed(
                        f"poll {poll_name!r} not found on post {post_number}; available: {names}")
            else:
                wanted = polls
            post_id = post.get("id")
            if wanted and include_voter_list and type(post_id) is not int:
                raise ShuiyuanApiError("post response does not expose an id")
            details = []
            for poll in wanted:
                detail = _pollDetail(poll)
                if include_voter_list:
                    if detail["results_available"] and poll.get("public") is True:
                        detail["voters_available"] = True
                        raw, complete = await asyncio.to_thread(
                            _fetchPollVoters, client, post_id, detail["name"])
                        _attachPollVoters(detail, raw)
                        detail["voters_complete"] = complete
                    else:
                        detail["voters_available"] = False
                details.append(detail)
            return _payload({"topic_id": topic_id, "post_number": post_number, "polls": details})
        except ShuiyuanApiError as error:
            raise ToolFailed(str(error)) from error

    @toolset.tool(sequential=True, metadata={'modes': ['chat', 'session']})
    async def like_shuiyuan_post(ctx: RunContext[PydanticRunDeps], topic_id: StrictInt, post_number: StrictInt) -> str:
        """Ensure a like on exactly topic_id/post_number. Repeating never intentionally cancels it."""
        _positive(topic_id, "topic_id")
        _positive(post_number, "post_number")
        try:
            client = _client(ctx)
            post = await asyncio.to_thread(client.resolvePost, topic_id, post_number)
            _authorize(ctx, "like_shuiyuan_post", {"topic_id": topic_id, "post_number": post_number, "target_author": post.get("username")})
            await asyncio.to_thread(client.likePost, post["id"])
            return _payload({"status": "succeeded", "topic_id": topic_id, "post_number": post_number})
        except ShuiyuanApiError as error:
            raise ToolFailed(str(error)) from error

    @toolset.tool(sequential=True, metadata={'modes': ['chat', 'session']})
    async def react_shuiyuan_post(ctx: RunContext[PydanticRunDeps], topic_id: StrictInt, post_number: StrictInt, reaction: str) -> str:
        """Ensure this exact emoji on topic_id/post_number. Repeating never intentionally toggles it off."""
        _positive(topic_id, "topic_id")
        _positive(post_number, "post_number")
        if not reaction.strip().strip(":"):
            raise ToolFailed("reaction is required")
        try:
            client = _client(ctx)
            post = await asyncio.to_thread(client.resolvePost, topic_id, post_number)
            _authorize(ctx, "react_shuiyuan_post", {"topic_id": topic_id, "post_number": post_number, "reaction": reaction, "target_author": post.get("username")})
            result = await asyncio.to_thread(client.reactToPost, post["id"], reaction)
            return _payload({"status": "succeeded", "topic_id": topic_id, "post_number": post_number, "reaction": result["reaction"]})
        except ShuiyuanApiError as error:
            raise ToolFailed(str(error)) from error

    @toolset.tool(sequential=True, metadata={'modes': ['chat', 'session'], 'enabled': False})
    async def create_shuiyuan_topic(ctx: RunContext[PydanticRunDeps], title: str, raw: str, category: int = 0) -> str:
        """Create a Shuiyuan topic after mandatory approval."""
        _authorize(ctx, "create_shuiyuan_topic", {"title": title}, True)
        if not title or not raw:
            raise ToolFailed("title and raw are required")
        try:
            return _payload(await asyncio.to_thread(_client(ctx).createTopic, title, raw, int(category or 0)))
        except (ShuiyuanApiError, TypeError, ValueError) as error:
            raise ToolFailed(str(error)) from error

    @toolset.tool(sequential=True, metadata={'modes': ['chat', 'session']})
    async def reply_shuiyuan(
        ctx: RunContext[PydanticRunDeps],
        topic_id: StrictInt,
        content: str = "",
        post_number: StrictInt = 1,
        dice_nums: int = 0,
        dice_max: int = 0,
        attachment_ids: list[str] | None = None,
    ) -> str:
        """Reply to a Shuiyuan topic after mandatory approval.

        post_number defaults to 1 for a topic reply; explicit numbers must exist.
        topic_id must never be guessed: use a topic ID the user gave
        (or linked) or one returned by read_shuiyuan or read_shuiyuan_poll
        in this conversation, so the reply lands on the topic the user actually
        means; if ambiguous, ask the user first. attachment_ids (max 4)
        reference image attachments already in the store (uploads,
        extracted forum images, avatars, generated images); each is
        uploaded to the forum and appended to the reply as image markdown.
        """
        ids = [str(value).strip() for value in (attachment_ids or []) if str(value).strip()]
        if len(ids) > _MAX_REPLY_IMAGES:
            raise ToolFailed(f"at most {_MAX_REPLY_IMAGES} images per reply")
        if topic_id <= 0:
            raise ToolFailed("topic_id must be positive")
        client = _client(ctx)
        _positive(topic_id, "topic_id")
        _positive(post_number, "post_number")
        try:
            target = await asyncio.to_thread(client.resolvePost, topic_id, post_number)
        except ShuiyuanApiError as error:
            raise ToolFailed(str(error)) from error
        reply_to = post_number
        if bool(dice_nums) != bool(dice_max) or min(dice_nums, dice_max) < 0:
            raise ToolFailed("dice_nums and dice_max must both be positive or both zero")
        if not content and not ids and not dice_nums:
            raise ToolFailed("topic_id and content are required")
        uploads: list[dict[str, str]] = []
        image_inputs: list[tuple[Any, bytes]] = []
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
                image_content = await asyncio.to_thread(
                    service.loadContent, ctx.deps.owner_id, attachment_id
                )
                if not image_content:
                    raise ToolFailed(f"Attachment content missing: {attachment_id}")
                image_inputs.append((attachment, image_content))
        _authorize(ctx, "reply_shuiyuan", {"topic_id": topic_id, "post_number": post_number,
            "content": content, "dice_nums": dice_nums, "dice_max": dice_max, "attachment_ids": ids,
            "target_author": target.get("username"), "target_excerpt": str(target.get("raw") or target.get("cooked") or "")[:300]}, True)
        if dice_nums:
            content = rollDice(DiceMatch(nums=dice_nums, max_val=dice_max))
        for attachment, image_content in image_inputs:
            try:
                uploaded = await asyncio.to_thread(client.uploadImage, image_content, attachment.filename, attachment.mime_type)
            except ShuiyuanApiError as error:
                raise ToolFailed(str(error)) from error
            uploads.append({"attachment_id": attachment.attachment_id, "filename": attachment.filename, "short_url": uploaded["short_url"]})
        if uploads:
            image_md = "\n\n".join(
                f"![{item['filename']}]({item['short_url']})" for item in uploads
            )
            content = f"{content}\n\n{image_md}" if content else image_md
        try:
            result = await asyncio.to_thread(client.reply, topic_id, content, reply_to)
        except ShuiyuanApiError as error:
            raise ToolFailed(str(error)) from error
        return _payload({
            "status": "pending" if result.get("action") == "enqueued" else "succeeded",
            "topic_id": topic_id, "post_number": result.get("post_number"),
            "reply_to_post_number": post_number,
            "url": client.postUrl(topic_id, result["post_number"]) if result.get("post_number") else None,
            "images": len(uploads),
            "uploads": uploads,
        })

    @toolset.tool(metadata={'modes': ['chat', 'session']})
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
        failures: list[dict[str, Any]] = []
        seen: set[str] = set()
        for post in _post_list(data):
            if not isinstance(post, dict):
                continue
            if post_number and post.get("post_number") != post_number:
                continue
            for url in _image_urls(post):
                if url in seen:
                    continue
                seen.add(url)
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
                except Exception as error:
                    failures.append({"post_number": post.get("post_number"), "url": url, "error": str(error)[:300]})
                    continue
                extracted.append({"post_number": post.get("post_number"), "attachment_id": attachment.attachment_id, "filename": filename, "mime_type": _sniff_mime(content), "url": url})
        return _payload({"topic_id": topic_id, "images": extracted, "failures": failures})

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def get_shuiyuan_user_avatar(
        ctx: RunContext[PydanticRunDeps],
        username: str,
        size: int = 0,
    ) -> str | ToolReturn:
        """Download a Shuiyuan user's avatar into the attachment store.

        Vision-capable models receive native image content. The stored
        attachment_id can be reused by reply_shuiyuan; size=0 uses the host default.
        """
        if not username.strip():
            raise ToolFailed("username is required")
        client = _client(ctx)
        template = ""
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
            return_value=_payload({
                "avatar": avatar,
                "note": "头像已存入附件库；视觉模型随本结果接收图片，回复可复用 attachment_id。",
            }),
            content=[BinaryContent(data=content, media_type=avatar["mime_type"])],
        )

    @toolset.tool_plain(metadata={'modes': ['chat', 'session']})
    def read_shuiyuan_culture(
        term: str,
    ) -> str:
        """Explain an unfamiliar Shuiyuan slang term, meme, emoji, or context."""
        return readShuiyuanCulture(term, 20_000)

    return toolset
