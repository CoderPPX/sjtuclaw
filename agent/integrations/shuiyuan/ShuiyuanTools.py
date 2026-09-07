"""SJTUClaw Tools for the Shuiyuan (Discourse) forum.

Tools use remote API calls and perform no local I/O. Mutating tools are marked
as writes so they pass through the runtime approval gate. Registered in
ToolRegistry when config/shuiyuan.json has a valid api_key.
"""

from __future__ import annotations

import json
import re

from agent.integrations.shuiyuan.DiceCommand import DiceMatch, detectDice, rollDice
from agent.integrations.shuiyuan.ShuiyuanClient import ShuiyuanApiError, ShuiyuanClient
from agent.tools.Tool import Tool
from agent.tools.ToolCall import ToolCall
from agent.tools.ToolDefinition import SAFETY_EXTERNAL_WRITE, SAFETY_READ_ONLY, ToolDefinition
from agent.tools.ToolResult import ToolResult

_MAX_RESULT_CHARS = 8000


def _truncate(data: dict, max_chars: int = _MAX_RESULT_CHARS) -> str:
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if len(text) > max_chars:
        text = text[:max_chars] + f"\n...[truncated, {len(text) - max_chars} more chars]"
    return text


def _injectDiceNums(data: dict, bot_username: str = "") -> dict:
    """Scan every post for a dice command; attach ``dice_nums`` / ``dice_max``.

    If ``bot_username`` is provided, @-mentions matching it are treated as bare
    rolls (inject dice_nums/dice_max). @-mentions of other users cause the
    fields to be omitted (``dice_at_other`` is set instead).
    """
    posts = (data.get("post_stream") or {}).get("posts") or data.get("posts") or []
    if not isinstance(posts, list):
        return data
    for post in posts:
        if not isinstance(post, dict):
            continue
        raw = post.get("raw")
        cooked = post.get("cooked")
        content = raw or cooked or post.get("plain_text") or ""
        if not content:
            continue
        if not raw and cooked:
            content = re.sub(r"<[^>]+>", "", content).strip()
        match = detectDice(content)
        if match is None:
            continue
        if match.mentioned is not None and match.mentioned != bot_username:
            post["dice_at_other"] = match.mentioned
            continue
        post["dice_nums"] = match.nums
        post["dice_max"] = match.max_val
    return data


def _singlePostNumber(data: dict) -> int:
    """Return the post_number when the response contains exactly one post.

    Used to detect a "focused read" (visible_floor or a single post_id) so the
    reply tool can thread the reply under that post. Returns 0 when the response
    holds zero or multiple posts (page browse / multi-post read -> no target).
    """
    posts = (data.get("post_stream") or {}).get("posts") or data.get("posts") or []
    if isinstance(posts, list) and len(posts) == 1 and isinstance(posts[0], dict):
        pn = posts[0].get("post_number")
        if isinstance(pn, int) and pn > 0:
            return pn
    return 0


class SearchShuiyuanTool(Tool):
    """Search topics on the Shuiyuan forum."""

    def __init__(self, client: ShuiyuanClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="search_shuiyuan",
            description="Search topics on the SJTU Shuiyuan forum (水源社区)",
            safety_level=SAFETY_READ_ONLY,
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"},
                },
                "required": ["query"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        query = str(tool_call.arguments.get("query", ""))
        if not query:
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="search_shuiyuan",
                result="query is required",
                is_error=True,
            )
        try:
            data = self._client.search(query)
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="search_shuiyuan",
                result=_truncate(data),
            )
        except ShuiyuanApiError as e:
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="search_shuiyuan",
                result=str(e),
                is_error=True,
            )


class CheckShuiyuanRepliesTool(Tool):
    """Poll reply notifications for the authenticated Shuiyuan user."""

    def __init__(self, client: ShuiyuanClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="check_shuiyuan_replies",
            description=(
                "Poll notifications for new replies to the authenticated Shuiyuan user. "
                "This is read-only and does not mark notifications as read. "
                "Pass the previous latest_notification_id as after_notification_id "
                "on the next poll to avoid duplicates."
            ),
            safety_level=SAFETY_READ_ONLY,
            parameters={
                "type": "object",
                "properties": {
                    "after_notification_id": {
                        "type": "integer",
                        "minimum": 0,
                        "description": "Return replies newer than this notification ID. Default 0.",
                    },
                    "unread_only": {
                        "type": "boolean",
                        "description": "Return only unread reply notifications. Default true.",
                    },
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 50,
                        "description": "Maximum replies to return per poll. Default 20, max 50.",
                    },
                },
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        try:
            after_id = int(tool_call.arguments.get("after_notification_id", 0) or 0)
            limit = int(tool_call.arguments.get("limit", 20) or 20)
        except (ValueError, TypeError):
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="check_shuiyuan_replies",
                result="after_notification_id and limit must be integers",
                is_error=True,
            )
        unread_only = tool_call.arguments.get("unread_only", True)
        if not isinstance(unread_only, bool):
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="check_shuiyuan_replies",
                result="unread_only must be a boolean",
                is_error=True,
            )
        if after_id < 0 or not 1 <= limit <= 50:
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="check_shuiyuan_replies",
                result="after_notification_id must be >= 0 and limit must be between 1 and 50",
                is_error=True,
            )

        try:
            notification_types = self._client.getNotificationTypes()
            replied_type = notification_types.get("replied")
            if not isinstance(replied_type, int):
                raise ShuiyuanApiError(
                    "Site notification_types does not define replied"
                )

            data = self._client.getNotifications()
            notifications = data.get("notifications", [])
            if not isinstance(notifications, list):
                raise ShuiyuanApiError(
                    "Notifications response does not contain a notifications array"
                )

            observed_ids: list[int] = []
            replies: list[dict] = []
            for notification in notifications:
                if not isinstance(notification, dict):
                    continue
                notification_id = notification.get("id")
                if not isinstance(notification_id, int):
                    continue
                observed_ids.append(notification_id)
                if notification_id <= after_id:
                    continue
                if notification.get("notification_type") != replied_type:
                    continue
                if unread_only and notification.get("read") is True:
                    continue

                topic_id = notification.get("topic_id")
                post_number = notification.get("post_number")
                if not isinstance(topic_id, int) or not isinstance(post_number, int):
                    continue
                notification_data = notification.get("data", {})
                if not isinstance(notification_data, dict):
                    notification_data = {}
                replies.append({
                    "notification_id": notification_id,
                    "read": bool(notification.get("read", False)),
                    "created_at": notification.get("created_at"),
                    "username": notification_data.get("username"),
                    "display_username": notification_data.get("display_username"),
                    "topic_title": notification_data.get("topic_title"),
                    "topic_id": topic_id,
                    "post_number": post_number,
                    "url": self._client.postUrl(topic_id, post_number),
                })

            replies.sort(key=lambda item: item["notification_id"])
            has_more = len(replies) > limit
            returned_replies = replies[:limit]
            if returned_replies:
                latest_id = returned_replies[-1]["notification_id"]
            else:
                latest_id = max([after_id, *observed_ids])

            result = {
                "replies": returned_replies,
                "count": len(returned_replies),
                "has_more": has_more,
                "latest_notification_id": latest_id,
                "unread_only": unread_only,
                "instruction": (
                    "Use latest_notification_id as after_notification_id on the next poll. "
                    "Use read_shuiyuan_topic with topic_id and post_number to read a reply."
                ),
            }
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="check_shuiyuan_replies",
                result=_truncate(result),
            )
        except ShuiyuanApiError as e:
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="check_shuiyuan_replies",
                result=str(e),
                is_error=True,
            )


class ReadShuiyuanTopicTool(Tool):
    """Read a Shuiyuan topic's posts by topic ID, with pagination support."""

    def __init__(self, client: ShuiyuanClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="read_shuiyuan_topic",
            description=(
                "Read posts from a Shuiyuan forum topic. "
                "For a URL /t/.../{topic_id}/{post_number}, pass post_number; the tool "
                "requires an exact match and returns only that post. "
                "For a user-stated Nth visible floor, pass visible_floor=N instead. "
                "post_number and visible_floor differ when posts are deleted or moved. "
                "Use page only for sequential browsing."
            ),
            safety_level=SAFETY_READ_ONLY,
            parameters={
                "type": "object",
                "properties": {
                    "topic_id": {"type": "integer", "description": "Topic ID"},
                    "post_number": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "Stable Discourse post number from the URL tail. Exact match required.",
                    },
                    "visible_floor": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "1-based visible post position when the user explicitly says the Nth floor. Not a URL tail.",
                    },
                    "page": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "Page number (~20 posts per page). Use to browse sequentially.",
                    },
                },
                "required": ["topic_id"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        try:
            topic_id = int(tool_call.arguments.get("topic_id", 0))
        except (ValueError, TypeError):
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="read_shuiyuan_topic",
                result="topic_id must be an integer",
                is_error=True,
            )
        try:
            post_number = int(tool_call.arguments.get("post_number", 0) or 0)
            visible_floor = int(tool_call.arguments.get("visible_floor", 0) or 0)
            page = int(tool_call.arguments.get("page", 0) or 0)
        except (ValueError, TypeError):
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="read_shuiyuan_topic",
                result="post_number, visible_floor, and page must be integers",
                is_error=True,
            )
        if any(value < 0 for value in (post_number, visible_floor, page)):
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="read_shuiyuan_topic",
                result="post_number, visible_floor, and page must be >= 1 when provided",
                is_error=True,
            )
        selected_modes = sum(value > 0 for value in (post_number, visible_floor, page))
        if selected_modes > 1:
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="read_shuiyuan_topic",
                result="Use only one of post_number, visible_floor, or page",
                is_error=True,
            )
        try:
            if visible_floor:
                data = self._client.readVisibleFloor(topic_id, visible_floor)
            else:
                data = self._client.readTopic(topic_id, post_number=post_number, page=page)

            if post_number:
                posts = data.get("post_stream", {}).get("posts", [])
                exact_posts = [
                    post for post in posts
                    if isinstance(post, dict) and post.get("post_number") == post_number
                ]
                if not exact_posts:
                    returned_numbers = [
                        post.get("post_number") for post in posts
                        if isinstance(post, dict) and isinstance(post.get("post_number"), int)
                    ]
                    return ToolResult(
                        tool_call_id=tool_call.toolCallId,
                        tool_name="read_shuiyuan_topic",
                        result=json.dumps({
                            "error": "requested post_number was not returned",
                            "requested_post_number": post_number,
                            "returned_post_numbers": returned_numbers,
                            "instruction": (
                                "Do not infer the target from nearby posts and do not claim it "
                                "was deleted. Ask the user to verify the link or provide its content."
                            ),
                        }, ensure_ascii=False),
                        is_error=True,
                    )
                data = {
                    key: data[key]
                    for key in ("id", "title", "slug", "posts_count")
                    if key in data
                } | {"post_stream": {"posts": exact_posts}}
            _injectDiceNums(data, bot_username=self._client.getCurrentUsername())
            # Record the focused post so reply_shuiyuan can thread under it
            # without the LLM having to pass reply_to_post_number. post_number
            # mode knows the target directly; visible_floor resolves to a single
            # post; page/default reads hold many posts and record no target.
            target = post_number if post_number else _singlePostNumber(data)
            if target:
                self._client.setReplyTarget(topic_id, target)
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="read_shuiyuan_topic",
                result=_truncate(data),
            )
        except ShuiyuanApiError as e:
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="read_shuiyuan_topic",
                result=str(e),
                is_error=True,
            )


class GetShuiyuanUserTool(Tool):
    """Get a Shuiyuan user's profile by username."""

    def __init__(self, client: ShuiyuanClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="get_shuiyuan_user",
            description="Get a user's profile on the SJTU Shuiyuan forum",
            safety_level=SAFETY_READ_ONLY,
            parameters={
                "type": "object",
                "properties": {
                    "username": {"type": "string", "description": "Username"},
                },
                "required": ["username"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        username = str(tool_call.arguments.get("username", ""))
        if not username:
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="get_shuiyuan_user",
                result="username is required",
                is_error=True,
            )
        try:
            data = self._client.getUser(username)
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="get_shuiyuan_user",
                result=_truncate(data),
            )
        except ShuiyuanApiError as e:
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="get_shuiyuan_user",
                result=str(e),
                is_error=True,
            )


class LikeShuiyuanPostTool(Tool):
    """Like one Shuiyuan post (write, requires approval)."""

    def __init__(self, client: ShuiyuanClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="like_shuiyuan_post",
            description=(
                "Like a Shuiyuan post by its global post_id. "
                "The tool checks the current state first and does nothing if the "
                "authenticated user has already liked the post."
            ),
            safety_level=SAFETY_EXTERNAL_WRITE,  # low-consequence external write (no mandatory confirm)
            parameters={
                "type": "object",
                "properties": {
                    "post_id": {
                        "type": "integer",
                        "minimum": 1,
                        "description": (
                            "Global Discourse post ID, for example an ID returned "
                            "by read_shuiyuan_topic or read_shuiyuan_posts."
                        ),
                    },
                },
                "required": ["post_id"],
            },
        )

    def approvalHint(self, arguments: dict) -> str:
        try:
            post_id = int(arguments.get("post_id", 0) or 0)
        except (ValueError, TypeError):
            post_id = 0
        if post_id > 0:
            return f"like global post_id {post_id}; skips if already liked"
        return "like a Shuiyuan post; post_id is invalid"

    def execute(self, tool_call: ToolCall) -> ToolResult:
        try:
            post_id = int(tool_call.arguments.get("post_id", 0))
        except (ValueError, TypeError):
            post_id = 0
        if post_id <= 0:
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="like_shuiyuan_post",
                result="post_id must be a positive integer",
                is_error=True,
            )
        try:
            data = self._client.likePost(post_id)
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="like_shuiyuan_post",
                result=_truncate(data),
            )
        except ShuiyuanApiError as e:
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="like_shuiyuan_post",
                result=str(e),
                is_error=True,
            )


class ReactShuiyuanPostTool(Tool):
    """Set one Shuiyuan post reaction (write, requires approval)."""

    def __init__(self, client: ShuiyuanClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="react_shuiyuan_post",
            description=(
                "Add a Retort emoji reaction to a Shuiyuan post by global post_id. "
                "Use a Discourse emoji name such as heart, +1, smile, or the "
                "colon form :heart:. If the same reaction is already set, the "
                "tool does nothing. Different reactions can coexist."
            ),
            safety_level=SAFETY_EXTERNAL_WRITE,
            parameters={
                "type": "object",
                "properties": {
                    "post_id": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "Global Discourse post ID.",
                    },
                    "reaction": {
                        "type": "string",
                        "description": (
                            "Discourse emoji name, with or without surrounding "
                            "colons, for example heart or :heart:."
                        ),
                    },
                },
                "required": ["post_id", "reaction"],
            },
        )

    def approvalHint(self, arguments: dict) -> str:
        try:
            post_id = int(arguments.get("post_id", 0) or 0)
        except (ValueError, TypeError):
            post_id = 0
        reaction = str(arguments.get("reaction", "")).strip()
        if post_id > 0 and reaction:
            return f"set reaction {reaction} on global post_id {post_id}"
        return "set a Shuiyuan post reaction; arguments are invalid"

    def execute(self, tool_call: ToolCall) -> ToolResult:
        try:
            post_id = int(tool_call.arguments.get("post_id", 0))
        except (ValueError, TypeError):
            post_id = 0
        reaction = str(tool_call.arguments.get("reaction", "")).strip()
        if post_id <= 0 or not reaction:
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="react_shuiyuan_post",
                result="post_id must be a positive integer and reaction is required",
                is_error=True,
            )
        try:
            data = self._client.reactToPost(post_id, reaction)
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="react_shuiyuan_post",
                result=_truncate(data),
            )
        except ShuiyuanApiError as e:
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="react_shuiyuan_post",
                result=str(e),
                is_error=True,
            )


class CreateShuiyuanTopicTool(Tool):
    """Create a new topic on the Shuiyuan forum (write, requires approval)."""

    def __init__(self, client: ShuiyuanClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="create_shuiyuan_topic",
            description="Create a new topic on the SJTU Shuiyuan forum. Title <= 48 chars. Markdown body.",
            safety_level=SAFETY_EXTERNAL_WRITE,
            require_confirm=True,  # publishing visible forum content - always confirm
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Topic title (max 48 chars, truncated if longer)"},
                    "raw": {"type": "string", "description": "Post body (Markdown)"},
                    "category": {"type": "integer", "description": "Category ID (optional)"},
                },
                "required": ["title", "raw"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        title = str(tool_call.arguments.get("title", ""))
        raw = str(tool_call.arguments.get("raw", ""))
        category = int(tool_call.arguments.get("category", 0) or 0)
        if not title or not raw:
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="create_shuiyuan_topic",
                result="title and raw are required",
                is_error=True,
            )
        try:
            data = self._client.createTopic(title, raw, category)
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="create_shuiyuan_topic",
                result=_truncate(data),
            )
        except ShuiyuanApiError as e:
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="create_shuiyuan_topic",
                result=str(e),
                is_error=True,
            )


class ReplyShuiyuanTool(Tool):
    """Reply to a Shuiyuan topic (write, requires approval).

    When ``dice_nums`` + ``dice_max`` are passed, code rolls the dice and
    posts the result directly (``raw`` is ignored in that case).

    The reply is threaded under the post the bot last focused on (via a prior
    read_shuiyuan_topic / read_shuiyuan_posts call) -- the LLM does not pass
    ``reply_to_post_number``; the client tracks it. With no recorded focus post,
    the reply is appended at the topic end.
    """

    def __init__(self, client: ShuiyuanClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="reply_shuiyuan",
            description=(
                "Reply to a topic on the SJTU Shuiyuan forum. topic_id must "
                "never be guessed - use a topic ID from the user or from "
                "read_shuiyuan_* results in this conversation, so the reply "
                "lands on the topic the user actually means. "
                "The reply is automatically threaded under the post you last read "
                "(via read_shuiyuan_topic / read_shuiyuan_posts); you do not pass a "
                "post number. When read_shuiyuan_topic returns dice_nums / dice_max, "
                "pass them instead of raw – the tool rolls the dice and replies."
            ),
            safety_level=SAFETY_EXTERNAL_WRITE,
            require_confirm=True,  # visible reply content - always confirm
            parameters={
                "type": "object",
                "properties": {
                    "topic_id": {"type": "integer", "description": "Topic ID to reply to"},
                    "raw": {"type": "string", "description": "Reply body (Markdown); ignored when dice_nums+dice_max are set"},
                    "dice_nums": {"type": "integer", "description": "Number of dice (from read_shuiyuan_topic)"},
                    "dice_max": {"type": "integer", "description": "Die sides (from read_shuiyuan_topic)"},
                },
                "required": ["topic_id"],
            },
        )

    def approvalHint(self, arguments: dict) -> str:
        """Surface the code-resolved reply target in the approval card.

        The LLM never passes ``reply_to_post_number``; the user, when approving,
        still gets to see which post the reply will thread under (or that it
        will be a top-level reply).
        """
        try:
            topic_id = int(arguments.get("topic_id", 0) or 0)
        except (ValueError, TypeError):
            topic_id = 0
        target = self._client.replyTarget(topic_id) if topic_id else 0
        if target > 0:
            return f"threads under post #{target}"
        return "top-level reply (no prior focused read)"

    def execute(self, tool_call: ToolCall) -> ToolResult:
        try:
            topic_id = int(tool_call.arguments.get("topic_id", 0))
        except (ValueError, TypeError):
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="reply_shuiyuan",
                result="topic_id must be an integer",
                is_error=True,
            )
        # Threading target is decided by code, not the LLM: use the post the
        # bot last focused on in this topic (0 -> top-level reply).
        reply_to_post_number = self._client.replyTarget(topic_id)

        # Dice path – code rolls, code posts, LLM never touches numbers
        try:
            dice_nums = int(tool_call.arguments.get("dice_nums", 0) or 0)
            dice_max = int(tool_call.arguments.get("dice_max", 0) or 0)
        except (ValueError, TypeError):
            dice_nums = dice_max = 0
        if dice_nums > 0 and dice_max > 0:
            match = DiceMatch(nums=dice_nums, max_val=dice_max)
            dice_result = rollDice(match)
            try:
                data = self._client.reply(topic_id, dice_result, reply_to_post_number)
                return ToolResult(
                    tool_call_id=tool_call.toolCallId,
                    tool_name="reply_shuiyuan",
                    result=_truncate(data),
                )
            except ShuiyuanApiError as e:
                return ToolResult(
                    tool_call_id=tool_call.toolCallId,
                    tool_name="reply_shuiyuan",
                    result=str(e),
                    is_error=True,
                )

        # Raw-text path – LLM-written content
        raw = str(tool_call.arguments.get("raw", ""))
        if not topic_id or not raw:
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="reply_shuiyuan",
                result="topic_id and raw are required",
                is_error=True,
            )
        try:
            data = self._client.reply(topic_id, raw, reply_to_post_number)
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="reply_shuiyuan",
                result=_truncate(data),
            )
        except ShuiyuanApiError as e:
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="reply_shuiyuan",
                result=str(e),
                is_error=True,
            )


class ReadShuiyuanPostsTool(Tool):
    """Read specific posts by their global post_id (from post_stream.stream).

    Use this when you need to read a specific visible floor: first read the
    topic to get post_stream.stream (array of post_ids), then pick the post_id
    at the desired index and read it here.
    """

    def __init__(self, client: ShuiyuanClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="read_shuiyuan_posts",
            description=(
                "Read specific posts by their global post_id. "
                "Use post_stream.stream from read_shuiyuan_topic to find post_ids: "
                "stream[0] = first visible post, stream[N-1] = Nth visible post. "
                "Pass up to 20 post_ids at once."
            ),
            safety_level=SAFETY_READ_ONLY,
            parameters={
                "type": "object",
                "properties": {
                    "topic_id": {"type": "integer", "description": "Topic ID"},
                    "post_ids": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": "Global post IDs (from post_stream.stream). Max 20.",
                    },
                },
                "required": ["topic_id", "post_ids"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        try:
            topic_id = int(tool_call.arguments.get("topic_id", 0))
        except (ValueError, TypeError):
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="read_shuiyuan_posts",
                result="topic_id must be an integer",
                is_error=True,
            )
        post_ids = tool_call.arguments.get("post_ids", [])
        if not isinstance(post_ids, list) or not post_ids:
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="read_shuiyuan_posts",
                result="post_ids must be a non-empty array",
                is_error=True,
            )
        post_ids = post_ids[:20]  # cap at 20
        try:
            requested_ids = [int(pid) for pid in post_ids]
            data = self._client.readPosts(topic_id, requested_ids)
            posts = data.get("post_stream", {}).get("posts", [])
            returned_ids = [
                post.get("id") for post in posts
                if isinstance(post, dict) and isinstance(post.get("id"), int)
            ]
            missing_ids = [
                post_id for post_id in requested_ids if post_id not in returned_ids
            ]
            if missing_ids:
                return ToolResult(
                    tool_call_id=tool_call.toolCallId,
                    tool_name="read_shuiyuan_posts",
                    result=json.dumps({
                        "error": "one or more requested post_ids were not returned",
                        "missing_post_ids": missing_ids,
                        "returned_post_ids": returned_ids,
                        "instruction": (
                            "Do not infer missing posts from nearby content. Verify the "
                            "post_ids or use visible_floor on read_shuiyuan_topic."
                        ),
                    }, ensure_ascii=False),
                    is_error=True,
                )
            _injectDiceNums(data, bot_username=self._client.getCurrentUsername())
            # A single-post read is a focused read -> record it for reply
            # threading. Multi-post reads record no target (ambiguous).
            target = _singlePostNumber(data)
            if target:
                self._client.setReplyTarget(topic_id, target)
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="read_shuiyuan_posts",
                result=_truncate(data),
            )
        except (ShuiyuanApiError, ValueError, TypeError) as e:
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="read_shuiyuan_posts",
                result=str(e),
                is_error=True,
            )
