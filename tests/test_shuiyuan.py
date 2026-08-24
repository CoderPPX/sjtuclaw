"""Shuiyuan integration tests: config, API key flow (RSA), client (mocked), tools."""

from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from agent.integrations.shuiyuan.ApiKeyFlow import (  # noqa: E402
    ApiKeyFlowError, ApiKeyRequest, completeRequest, prepareRequest,
)
from agent.integrations.shuiyuan.ShuiyuanClient import ShuiyuanApiError, ShuiyuanClient  # noqa: E402
from agent.integrations.shuiyuan.ShuiyuanConfig import (  # noqa: E402
    ShuiyuanConfig, loadShuiyuanConfig, saveShuiyuanConfig,
    SHUIYUAN_CONFIG_PATH,
)
from agent.integrations.shuiyuan.DiceCommand import DiceMatch, detectDice, rollDice  # noqa: E402
from agent.integrations.shuiyuan.ShuiyuanTools import (  # noqa: E402
    CheckShuiyuanRepliesTool, CreateShuiyuanTopicTool, GetShuiyuanUserTool,
    LikeShuiyuanPostTool, ReactShuiyuanPostTool, ReadShuiyuanPostsTool,
    ReadShuiyuanTopicTool, ReplyShuiyuanTool, SearchShuiyuanTool, _injectDiceNums,
)
from agent.tools.ToolCall import ToolCall  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import padding  # noqa: E402


def _encryptPayload(request: ApiKeyRequest, key: str, nonce: str) -> str:
    """Encrypt a fake Discourse response with the request's public key."""
    pub_key = request.private_key.public_key()
    payload = json.dumps({"key": key, "nonce": nonce}).encode()
    encrypted = pub_key.encrypt(payload, padding.PKCS1v15())
    return base64.b64encode(encrypted).decode()


class ShuiyuanConfigTest(unittest.TestCase):
    def test_defaults_when_missing(self) -> None:
        with mock.patch.object(Path, "is_file", return_value=False):
            with mock.patch("agent.integrations.shuiyuan.ShuiyuanConfig.SHUIYUAN_CONFIG_PATH", Path("/nonexistent")):
                cfg = loadShuiyuanConfig()
                self.assertFalse(cfg.hasApiKey)
                self.assertEqual(cfg.site_url, "https://shuiyuan.sjtu.edu.cn")

    def test_save_load_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "shuiyuan.json"
            with mock.patch("agent.integrations.shuiyuan.ShuiyuanConfig.SHUIYUAN_CONFIG_PATH", path):
                saveShuiyuanConfig(ShuiyuanConfig(
                    site_url="https://test.example.com",
                    api_key="key123", api_username="alice", client_id="cid",
                ))
                cfg = loadShuiyuanConfig()
                self.assertTrue(cfg.hasApiKey)
                self.assertEqual(cfg.api_key, "key123")
                self.assertEqual(cfg.site_url, "https://test.example.com")


class ApiKeyFlowTest(unittest.TestCase):
    def test_prepare_and_complete(self) -> None:
        req = prepareRequest("TestApp", "https://test.example.com")
        self.assertIn("user-api-key/new", req.auth_url)
        self.assertTrue(req.client_id)
        self.assertTrue(req.nonce)

        payload = _encryptPayload(req, "my_api_key", req.nonce)
        result = completeRequest(req, payload)
        self.assertEqual(result.key, "my_api_key")
        self.assertEqual(result.client_id, req.client_id)

    def test_nonce_mismatch_raises(self) -> None:
        req = prepareRequest("TestApp", "https://test.example.com")
        payload = _encryptPayload(req, "key", "wrong_nonce")
        with self.assertRaises(ApiKeyFlowError):
            completeRequest(req, payload)

    def test_invalid_payload_raises(self) -> None:
        req = prepareRequest("TestApp", "https://test.example.com")
        with self.assertRaises(ApiKeyFlowError):
            completeRequest(req, "not-valid-base64!!!")

    def test_custom_scopes(self) -> None:
        req = prepareRequest("App", "https://x.com", scopes=["read", "write"])
        self.assertIn("scopes=read%2Cwrite", req.auth_url)

    def test_invalid_scopes_raise(self) -> None:
        with self.assertRaises(ApiKeyFlowError):
            prepareRequest("App", "https://x.com", scopes=["hack"])


class ShuiyuanClientTest(unittest.TestCase):
    def _mockResp(self, status=200, data=None):
        resp = mock.Mock()
        resp.status_code = status
        resp.json.return_value = data or {}
        resp.raise_for_status.return_value = None
        return resp

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_search(self, mock_get) -> None:
        mock_get.return_value = self._mockResp(200, {"topics": [{"id": 1, "title": "T"}]})
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        result = client.search("query")
        self.assertEqual(result["topics"][0]["title"], "T")

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_download_follows_redirects_and_scopes_auth(self, mock_get) -> None:
        resp = mock.Mock()
        resp.status_code = 200
        resp.content = b"\x89PNG\r\n\x1a\nbytes"
        resp.raise_for_status.return_value = None
        mock_get.return_value = resp
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k", site_url="https://s.example"))
        # secure-uploads need the 302 followed to the storage CDN
        result = client.download("https://s.example/secure-uploads/x.png")
        self.assertEqual(result, b"\x89PNG\r\n\x1a\nbytes")
        self.assertTrue(mock_get.call_args.kwargs.get("follow_redirects"))
        self.assertIn("User-Api-Key", mock_get.call_args.kwargs.get("headers", {}))
        # external hotlinked images are fetched without the forum API key
        mock_get.reset_mock()
        mock_get.return_value = resp
        client.download("https://external.invalid/x.png")
        self.assertNotIn("User-Api-Key", mock_get.call_args.kwargs.get("headers", {}))
        mock_get.assert_called_once()

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_get_notifications(self, mock_get) -> None:
        mock_get.return_value = self._mockResp(200, {"notifications": []})
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        result = client.getNotifications()
        self.assertEqual(result["notifications"], [])
        self.assertIn("/notifications.json", mock_get.call_args[0][0])

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_get_notification_types(self, mock_get) -> None:
        mock_get.return_value = self._mockResp(
            200, {"notification_types": {"mentioned": 1, "replied": 2}}
        )
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        result = client.getNotificationTypes()
        self.assertEqual(result["replied"], 2)
        self.assertIn("/site.json", mock_get.call_args[0][0])

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.post")
    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_like_post(self, mock_get, mock_post) -> None:
        mock_get.return_value = self._mockResp(
            200, {"id": 9671613, "actions_summary": [{"id": 2, "can_act": True}]}
        )
        mock_post.return_value = self._mockResp(
            200, {"id": 9671613, "actions_summary": [{"id": 2, "acted": True}]}
        )
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        result = client.likePost(9671613)
        self.assertTrue(result["liked"])
        self.assertTrue(result["changed"])
        self.assertIn("/posts/9671613.json", mock_get.call_args[0][0])
        self.assertIn("/post_actions.json", mock_post.call_args[0][0])
        self.assertEqual(
            mock_post.call_args.kwargs["data"],
            {"id": 9671613, "post_action_type_id": 2},
        )

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.post")
    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_like_post_skips_if_already_liked(self, mock_get, mock_post) -> None:
        mock_get.return_value = self._mockResp(
            200, {
                "id": 9671613,
                "actions_summary": [{"id": 2, "acted": True, "count": 8}],
            }
        )
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        result = client.likePost(9671613)
        self.assertTrue(result["liked"])
        self.assertFalse(result["changed"])
        self.assertEqual(result["like_count"], 8)
        self.assertEqual(result["message"], "Post was already liked")
        mock_post.assert_not_called()

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.post")
    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_like_post_requires_actions_summary(self, mock_get, mock_post) -> None:
        mock_get.return_value = self._mockResp(200, {"id": 9671613})
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        with self.assertRaisesRegex(ShuiyuanApiError, "actions_summary"):
            client.likePost(9671613)
        mock_post.assert_not_called()

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.put")
    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_react_to_post(self, mock_get, mock_put) -> None:
        mock_get.return_value = self._mockResp(
            200, {"id": 9671613, "retorts": [], "my_retorts": []}
        )
        mock_put.return_value = self._mockResp(
            200, {
                "id": 9671613,
                "retorts": [{"emoji": "heart", "usernames": ["bot"]}],
                "my_retorts": [{"emoji": "heart"}],
            }
        )
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        result = client.reactToPost(9671613, ":heart:")
        self.assertEqual(result["reaction"], "heart")
        self.assertTrue(result["changed"])
        self.assertIn("/retorts/9671613.json", mock_put.call_args[0][0])
        self.assertEqual(mock_put.call_args.kwargs["data"], {"retort": "heart"})

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.put")
    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_react_to_post_normalizes_colon_form(self, mock_get, mock_put) -> None:
        mock_get.return_value = self._mockResp(
            200, {"id": 9671613, "my_retorts": [{"emoji": "heart"}]}
        )
        mock_put.return_value = self._mockResp(
            200, {
                "id": 9671613,
                "my_retorts": [{"emoji": "heart"}, {"emoji": "+1"}],
            }
        )
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        result = client.reactToPost(9671613, ":+1:")
        self.assertEqual(result["reaction"], "+1")
        self.assertEqual(mock_put.call_args.kwargs["data"], {"retort": "+1"})

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.put")
    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_react_to_post_skips_identical_reaction(self, mock_get, mock_put) -> None:
        mock_get.return_value = self._mockResp(
            200, {"id": 9671613, "my_retorts": [{"emoji": "heart"}]}
        )
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        result = client.reactToPost(9671613, "heart")
        self.assertFalse(result["changed"])
        self.assertEqual(result["reaction"], "heart")
        mock_put.assert_not_called()

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.put")
    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_react_to_post_detects_server_normalized_duplicate(
        self, mock_get, mock_put,
    ) -> None:
        mock_get.return_value = self._mockResp(
            200, {"id": 9671613, "my_retorts": [{"emoji": "x_ray"}]}
        )
        mock_put.return_value = self._mockResp(
            200, {"id": 9671613, "my_retorts": [{"emoji": "x_ray"}]}
        )
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        result = client.reactToPost(9671613, "xray")
        self.assertFalse(result["changed"])
        self.assertEqual(result["message"], "Post already has this reaction")

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.put")
    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_react_to_post_requires_current_state(self, mock_get, mock_put) -> None:
        mock_get.return_value = self._mockResp(200, {"id": 9671613})
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        with self.assertRaisesRegex(ShuiyuanApiError, "my_retorts"):
            client.reactToPost(9671613, "heart")
        mock_put.assert_not_called()

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_read_topic(self, mock_get) -> None:
        mock_get.return_value = self._mockResp(200, {"id": 42, "title": "Topic"})
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        result = client.readTopic(42)
        self.assertEqual(result["id"], 42)
        # Verify default URL (no pagination)
        url = mock_get.call_args[0][0]
        self.assertIn("/t/42.json", url)

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_read_topic_by_post_number(self, mock_get) -> None:
        mock_get.return_value = self._mockResp(200, {"id": 42, "title": "Topic"})
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        client.readTopic(42, post_number=905)
        url = mock_get.call_args[0][0]
        self.assertIn("/t/42/905.json", url)

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_read_topic_by_page(self, mock_get) -> None:
        mock_get.return_value = self._mockResp(200, {"id": 42, "title": "Topic"})
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        client.readTopic(42, page=5)
        url = mock_get.call_args[0][0]
        params = mock_get.call_args[1].get("params", {})
        self.assertEqual(params.get("page"), 5)

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_read_visible_floor(self, mock_get) -> None:
        mock_get.side_effect = [
            self._mockResp(200, {"post_stream": {"stream": [101, 202, 303]}}),
            self._mockResp(200, {"post_stream": {"posts": [{"id": 202}]}}),
        ]
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        result = client.readVisibleFloor(42, 2)
        self.assertEqual(result["post_stream"]["posts"][0]["id"], 202)
        params = mock_get.call_args_list[1].kwargs["params"]
        self.assertEqual(params, [("post_ids[]", "202")])

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_read_visible_floor_out_of_range(self, mock_get) -> None:
        mock_get.return_value = self._mockResp(
            200, {"post_stream": {"stream": [101, 202]}}
        )
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        with self.assertRaisesRegex(ShuiyuanApiError, "2 visible posts"):
            client.readVisibleFloor(42, 3)

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_read_visible_floor_rejects_missing_post(self, mock_get) -> None:
        mock_get.side_effect = [
            self._mockResp(200, {"post_stream": {"stream": [101]}}),
            self._mockResp(200, {"post_stream": {"posts": []}}),
        ]
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        with self.assertRaisesRegex(ShuiyuanApiError, "did not return"):
            client.readVisibleFloor(42, 1)

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_401_raises(self, mock_get) -> None:
        mock_get.return_value = self._mockResp(401)
        client = ShuiyuanClient(ShuiyuanConfig(api_key="bad"))
        with self.assertRaises(ShuiyuanApiError):
            client.search("q")

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_429_raises(self, mock_get) -> None:
        mock_get.return_value = self._mockResp(429)
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        with self.assertRaises(ShuiyuanApiError):
            client.search("q")

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.post")
    def test_create_topic(self, mock_post) -> None:
        mock_post.return_value = self._mockResp(200, {"id": 1, "topic_id": 100})
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        result = client.createTopic("Test", "Body")
        self.assertEqual(result["topic_id"], 100)
        sent = mock_post.call_args[1]["data"]
        self.assertEqual(sent["title"], "Test")
        self.assertIn("Body", sent["raw"])
        self.assertIn("发自我的 SJTUClaw", sent["raw"])  # signature appended

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.post")
    def test_create_topic_truncates_title(self, mock_post) -> None:
        mock_post.return_value = self._mockResp(200, {})
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        client.createTopic("A" * 100, "body")
        sent = mock_post.call_args[1]["data"]
        self.assertEqual(len(sent["title"]), 48)

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.post")
    def test_reply(self, mock_post) -> None:
        mock_post.return_value = self._mockResp(200, {"id": 2, "topic_id": 50})
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        result = client.reply(50, "Reply body")
        self.assertEqual(result["topic_id"], 50)
        sent = mock_post.call_args[1]["data"]
        self.assertIn("Reply body", sent["raw"])
        self.assertIn("发自我的 SJTUClaw", sent["raw"])  # signature appended
        self.assertNotIn("reply_to_post_number", sent)  # top-level reply by default

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.post")
    def test_reply_to_post_number_threads(self, mock_post) -> None:
        mock_post.return_value = self._mockResp(200, {"id": 2, "topic_id": 50})
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        client.reply(50, "Reply body", reply_to_post_number=905)
        sent = mock_post.call_args[1]["data"]
        self.assertEqual(sent["topic_id"], 50)
        self.assertEqual(sent["reply_to_post_number"], 905)  # threaded under post 905

    def test_reply_target_cache(self) -> None:
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        self.assertEqual(client.replyTarget(464811), 0)  # unknown topic -> 0
        client.setReplyTarget(464811, 612)
        self.assertEqual(client.replyTarget(464811), 612)
        # re-reading the same topic overwrites the focus post
        client.setReplyTarget(464811, 700)
        self.assertEqual(client.replyTarget(464811), 700)
        # invalid ids are ignored
        client.setReplyTarget(0, 5)
        client.setReplyTarget(464811, 0)
        self.assertEqual(client.replyTarget(464811), 700)

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.post")
    def test_post_401_raises(self, mock_post) -> None:
        mock_post.return_value = self._mockResp(401)
        client = ShuiyuanClient(ShuiyuanConfig(api_key="bad"))
        with self.assertRaises(ShuiyuanApiError):
            client.createTopic("T", "B")


class ShuiyuanToolsTest(unittest.TestCase):
    def _call(self, tool, args):
        return tool.execute(ToolCall(
            tool_call_id="t1", tool_name=tool.definition.name, arguments=args,
        ))

    def test_search_tool(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.search.return_value = {"topics": []}
        tool = SearchShuiyuanTool(mock_client)
        r = self._call(tool, {"query": "test"})
        self.assertFalse(r.isError)
        mock_client.search.assert_called_once_with("test")

    def test_search_tool_empty_query(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        tool = SearchShuiyuanTool(mock_client)
        r = self._call(tool, {"query": ""})
        self.assertTrue(r.isError)

    def test_check_replies_filters_and_builds_cursor(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.getNotificationTypes.return_value = {
            "mentioned": 1,
            "replied": 2,
            "liked": 5,
        }
        mock_client.getNotifications.return_value = {
            "notifications": [
                {
                    "id": 14,
                    "notification_type": 2,
                    "read": False,
                    "created_at": "2026-07-25T12:00:00Z",
                    "topic_id": 451690,
                    "post_number": 3692,
                    "data": {
                        "username": "alice",
                        "display_username": "Alice",
                        "topic_title": "Topic",
                    },
                },
                {
                    "id": 13,
                    "notification_type": 5,
                    "read": False,
                    "topic_id": 1,
                    "post_number": 2,
                    "data": {"username": "bob"},
                },
                {
                    "id": 12,
                    "notification_type": 2,
                    "read": True,
                    "topic_id": 451690,
                    "post_number": 3691,
                    "data": {"username": "carol"},
                },
                {
                    "id": 10,
                    "notification_type": 2,
                    "read": False,
                    "topic_id": 451690,
                    "post_number": 3690,
                    "data": {"username": "old"},
                },
            ]
        }
        mock_client.postUrl.side_effect = (
            lambda topic_id, post_number:
            f"https://shuiyuan.sjtu.edu.cn/t/topic/{topic_id}/{post_number}"
        )
        tool = CheckShuiyuanRepliesTool(mock_client)
        r = self._call(tool, {
            "after_notification_id": 10,
            "unread_only": True,
            "limit": 20,
        })
        self.assertFalse(r.isError)
        result = json.loads(r.result)
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["replies"][0]["notification_id"], 14)
        self.assertEqual(result["replies"][0]["username"], "alice")
        self.assertEqual(result["replies"][0]["post_number"], 3692)
        self.assertEqual(result["latest_notification_id"], 14)
        self.assertFalse(result["has_more"])

    def test_check_replies_limit_preserves_unreturned_cursor(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.getNotificationTypes.return_value = {"replied": 2}
        mock_client.getNotifications.return_value = {
            "notifications": [
                {
                    "id": notification_id,
                    "notification_type": 2,
                    "read": False,
                    "topic_id": 1,
                    "post_number": notification_id,
                    "data": {},
                }
                for notification_id in (13, 12, 11)
            ]
        }
        mock_client.postUrl.side_effect = (
            lambda topic_id, post_number: f"https://example/t/{topic_id}/{post_number}"
        )
        tool = CheckShuiyuanRepliesTool(mock_client)
        r = self._call(tool, {"after_notification_id": 10, "limit": 2})
        result = json.loads(r.result)
        self.assertEqual(
            [reply["notification_id"] for reply in result["replies"]],
            [11, 12],
        )
        self.assertEqual(result["latest_notification_id"], 12)
        self.assertTrue(result["has_more"])

    def test_check_replies_advances_cursor_without_replies(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.getNotificationTypes.return_value = {"replied": 2}
        mock_client.getNotifications.return_value = {
            "notifications": [{"id": 15, "notification_type": 5}]
        }
        tool = CheckShuiyuanRepliesTool(mock_client)
        r = self._call(tool, {"after_notification_id": 10})
        result = json.loads(r.result)
        self.assertEqual(result["replies"], [])
        self.assertEqual(result["latest_notification_id"], 15)

    def test_check_replies_rejects_invalid_arguments(self) -> None:
        tool = CheckShuiyuanRepliesTool(mock.Mock(spec=ShuiyuanClient))
        r = self._call(tool, {"unread_only": "true"})
        self.assertTrue(r.isError)

    def test_check_replies_missing_type_is_error(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.getNotificationTypes.return_value = {"mentioned": 1}
        tool = CheckShuiyuanRepliesTool(mock_client)
        r = self._call(tool, {})
        self.assertTrue(r.isError)
        self.assertIn("replied", r.result)

    def test_read_topic_tool(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.readTopic.return_value = {"id": 1}
        tool = ReadShuiyuanTopicTool(mock_client)
        r = self._call(tool, {"topic_id": 1})
        self.assertFalse(r.isError)
        mock_client.readTopic.assert_called_once_with(1, post_number=0, page=0)

    def test_read_topic_tool_with_post_number(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.readTopic.return_value = {
            "id": 467752,
            "title": "Topic",
            "post_stream": {
                "posts": [
                    {"id": 10, "post_number": 904},
                    {"id": 11, "post_number": 905},
                    {"id": 12, "post_number": 906},
                ]
            },
        }
        tool = ReadShuiyuanTopicTool(mock_client)
        r = self._call(tool, {"topic_id": 467752, "post_number": 905})
        self.assertFalse(r.isError)
        mock_client.readTopic.assert_called_once_with(467752, post_number=905, page=0)
        result = json.loads(r.result)
        self.assertEqual(
            [post["post_number"] for post in result["post_stream"]["posts"]],
            [905],
        )

    def test_read_topic_tool_rejects_post_number_mismatch(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.readTopic.return_value = {
            "id": 451690,
            "post_stream": {
                "posts": [
                    {"id": 10, "post_number": 3674},
                    {"id": 11, "post_number": 3675},
                ]
            },
        }
        tool = ReadShuiyuanTopicTool(mock_client)
        r = self._call(tool, {"topic_id": 451690, "post_number": 3691})
        self.assertTrue(r.isError)
        result = json.loads(r.result)
        self.assertEqual(result["requested_post_number"], 3691)
        self.assertEqual(result["returned_post_numbers"], [3674, 3675])
        self.assertNotIn("deleted", result["error"])

    def test_read_topic_tool_with_visible_floor(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.readVisibleFloor.return_value = {
            "post_stream": {"posts": [{"id": 9671613, "post_number": 917}]}
        }
        tool = ReadShuiyuanTopicTool(mock_client)
        r = self._call(tool, {"topic_id": 467752, "visible_floor": 909})
        self.assertFalse(r.isError)
        mock_client.readVisibleFloor.assert_called_once_with(467752, 909)

    def test_read_topic_tool_rejects_multiple_navigation_modes(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        tool = ReadShuiyuanTopicTool(mock_client)
        r = self._call(tool, {
            "topic_id": 1,
            "post_number": 2,
            "visible_floor": 2,
        })
        self.assertTrue(r.isError)
        mock_client.readTopic.assert_not_called()

    def test_read_topic_tool_bad_id(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        tool = ReadShuiyuanTopicTool(mock_client)
        r = self._call(tool, {"topic_id": "not-a-number"})
        self.assertTrue(r.isError)

    def test_read_topic_records_target_for_post_number(self) -> None:
        """post_number mode records that post so reply threads under it."""
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.getCurrentUsername.return_value = "bot"
        mock_client.readTopic.return_value = {
            "id": 464811,
            "post_stream": {"posts": [{"id": 1, "post_number": 612}]},
        }
        tool = ReadShuiyuanTopicTool(mock_client)
        self._call(tool, {"topic_id": 464811, "post_number": 612})
        mock_client.setReplyTarget.assert_called_once_with(464811, 612)

    def test_read_topic_records_target_for_visible_floor(self) -> None:
        """visible_floor resolves to one post; that post_number is recorded."""
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.getCurrentUsername.return_value = "bot"
        mock_client.readVisibleFloor.return_value = {
            "post_stream": {"posts": [{"id": 9, "post_number": 917}]}
        }
        tool = ReadShuiyuanTopicTool(mock_client)
        self._call(tool, {"topic_id": 467752, "visible_floor": 909})
        mock_client.setReplyTarget.assert_called_once_with(467752, 917)

    def test_read_topic_no_target_for_page_browse(self) -> None:
        """Page reads return many posts; no single target is recorded."""
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.getCurrentUsername.return_value = "bot"
        mock_client.readTopic.return_value = {
            "id": 1,
            "post_stream": {
                "posts": [
                    {"id": 1, "post_number": 1},
                    {"id": 2, "post_number": 2},
                ]
            },
        }
        tool = ReadShuiyuanTopicTool(mock_client)
        self._call(tool, {"topic_id": 1, "page": 1})
        mock_client.setReplyTarget.assert_not_called()

    def test_get_user_tool(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.getUser.return_value = {"user": {"username": "bob"}}
        tool = GetShuiyuanUserTool(mock_client)
        r = self._call(tool, {"username": "bob"})
        self.assertFalse(r.isError)

    def test_like_post_tool(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.likePost.return_value = {
            "post_id": 9671613, "liked": True, "changed": True,
        }
        tool = LikeShuiyuanPostTool(mock_client)
        r = self._call(tool, {"post_id": 9671613})
        self.assertFalse(r.isError)
        self.assertTrue(json.loads(r.result)["changed"])
        mock_client.likePost.assert_called_once_with(9671613)

    def test_like_post_tool_rejects_invalid_post_id(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        tool = LikeShuiyuanPostTool(mock_client)
        r = self._call(tool, {"post_id": 0})
        self.assertTrue(r.isError)
        mock_client.likePost.assert_not_called()

    def test_like_post_tool_write_safety(self) -> None:
        tool = LikeShuiyuanPostTool(mock.Mock(spec=ShuiyuanClient))
        self.assertEqual(tool.definition.safetyLevel, "external_write")
        # liking is low-consequence: no mandatory confirmation
        self.assertFalse(tool.definition.requireConfirm)

    def test_like_post_tool_approval_hint(self) -> None:
        tool = LikeShuiyuanPostTool(mock.Mock(spec=ShuiyuanClient))
        hint = tool.approvalHint({"post_id": 9671613})
        self.assertIn("9671613", hint)
        self.assertIn("already liked", hint)

    def test_like_post_tool_error(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.likePost.side_effect = ShuiyuanApiError("403 Forbidden")
        tool = LikeShuiyuanPostTool(mock_client)
        r = self._call(tool, {"post_id": 9671613})
        self.assertTrue(r.isError)
        self.assertIn("403", r.result)

    def test_react_post_tool(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.reactToPost.return_value = {
            "post_id": 9671613,
            "reaction": "heart",
            "changed": True,
        }
        tool = ReactShuiyuanPostTool(mock_client)
        r = self._call(tool, {"post_id": 9671613, "reaction": ":heart:"})
        self.assertFalse(r.isError)
        self.assertEqual(json.loads(r.result)["reaction"], "heart")
        mock_client.reactToPost.assert_called_once_with(9671613, ":heart:")

    def test_react_post_tool_rejects_invalid_arguments(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        tool = ReactShuiyuanPostTool(mock_client)
        r = self._call(tool, {"post_id": 0, "reaction": ""})
        self.assertTrue(r.isError)
        mock_client.reactToPost.assert_not_called()

    def test_react_post_tool_write_safety(self) -> None:
        tool = ReactShuiyuanPostTool(mock.Mock(spec=ShuiyuanClient))
        self.assertEqual(tool.definition.safetyLevel, "external_write")
        self.assertFalse(tool.definition.requireConfirm)

    def test_react_post_tool_approval_hint(self) -> None:
        tool = ReactShuiyuanPostTool(mock.Mock(spec=ShuiyuanClient))
        hint = tool.approvalHint({"post_id": 9671613, "reaction": ":heart:"})
        self.assertIn("9671613", hint)
        self.assertIn(":heart:", hint)

    def test_react_post_tool_error(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.reactToPost.side_effect = ShuiyuanApiError("reaction unavailable")
        tool = ReactShuiyuanPostTool(mock_client)
        r = self._call(tool, {"post_id": 9671613, "reaction": "heart"})
        self.assertTrue(r.isError)
        self.assertIn("unavailable", r.result)

    def test_tool_error_propagates(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.search.side_effect = ShuiyuanApiError("401")
        tool = SearchShuiyuanTool(mock_client)
        r = self._call(tool, {"query": "x"})
        self.assertTrue(r.isError)
        self.assertIn("401", r.result)

    def test_create_topic_tool(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.createTopic.return_value = {"id": 1, "topic_id": 100}
        tool = CreateShuiyuanTopicTool(mock_client)
        r = self._call(tool, {"title": "Test", "raw": "Body"})
        self.assertFalse(r.isError)
        mock_client.createTopic.assert_called_once_with("Test", "Body", 0)

    def test_create_topic_tool_missing_args(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        tool = CreateShuiyuanTopicTool(mock_client)
        r = self._call(tool, {"title": "", "raw": ""})
        self.assertTrue(r.isError)

    def test_create_topic_tool_write_safety(self) -> None:
        tool = CreateShuiyuanTopicTool(mock.Mock(spec=ShuiyuanClient))
        self.assertEqual(tool.definition.safetyLevel, "external_write")
        # publishing a topic is high-consequence: always confirm
        self.assertTrue(tool.definition.requireConfirm)

    def test_create_topic_tool_error(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.createTopic.side_effect = ShuiyuanApiError("403 Forbidden")
        tool = CreateShuiyuanTopicTool(mock_client)
        r = self._call(tool, {"title": "T", "raw": "B"})
        self.assertTrue(r.isError)
        self.assertIn("403", r.result)

    def test_reply_tool(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.replyTarget.return_value = 0  # no prior focused read -> top-level
        mock_client.reply.return_value = {"id": 2}
        tool = ReplyShuiyuanTool(mock_client)
        r = self._call(tool, {"topic_id": 100, "raw": "Reply"})
        self.assertFalse(r.isError)
        mock_client.reply.assert_called_once_with(100, "Reply", 0)

    def test_reply_tool_threads_under_read_post(self) -> None:
        """The tool threads under the post the client recorded, not an LLM arg."""
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.replyTarget.return_value = 905  # read_shuiyuan_topic recorded 905
        mock_client.reply.return_value = {"id": 2}
        tool = ReplyShuiyuanTool(mock_client)
        r = self._call(tool, {"topic_id": 100, "raw": "Reply"})
        self.assertFalse(r.isError)
        mock_client.replyTarget.assert_called_once_with(100)
        mock_client.reply.assert_called_once_with(100, "Reply", 905)

    def test_reply_tool_ignores_llm_reply_to_arg(self) -> None:
        """reply_to_post_number is not in the schema; an LLM-passed value is ignored."""
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.replyTarget.return_value = 0
        mock_client.reply.return_value = {"id": 2}
        tool = ReplyShuiyuanTool(mock_client)
        self.assertNotIn("reply_to_post_number", tool.definition.parameters["properties"])
        r = self._call(tool, {"topic_id": 100, "raw": "Reply", "reply_to_post_number": 905})
        self.assertFalse(r.isError)
        mock_client.reply.assert_called_once_with(100, "Reply", 0)  # recorded target wins

    def test_reply_tool_missing_args(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.replyTarget.return_value = 0
        tool = ReplyShuiyuanTool(mock_client)
        r = self._call(tool, {"topic_id": 0, "raw": ""})
        self.assertTrue(r.isError)

    def test_reply_tool_write_safety(self) -> None:
        tool = ReplyShuiyuanTool(mock.Mock(spec=ShuiyuanClient))
        self.assertEqual(tool.definition.safetyLevel, "external_write")
        # replying publishes visible content: always confirm
        self.assertTrue(tool.definition.requireConfirm)

    def test_reply_tool_approval_hint_with_target(self) -> None:
        """approvalHint surfaces the code-resolved reply target to the user."""
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.replyTarget.return_value = 1142
        tool = ReplyShuiyuanTool(mock_client)
        hint = tool.approvalHint({"topic_id": 471824, "raw": "hi"})
        self.assertIn("1142", hint)
        mock_client.replyTarget.assert_called_once_with(471824)

    def test_reply_tool_approval_hint_without_target(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.replyTarget.return_value = 0
        tool = ReplyShuiyuanTool(mock_client)
        hint = tool.approvalHint({"topic_id": 471824, "raw": "hi"})
        self.assertIn("top-level", hint)

    def test_reply_tool_dice_rolls_and_replies(self) -> None:
        """When dice_nums+dice_max are passed, code rolls & skips raw; threads under recorded post."""
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.replyTarget.return_value = 905  # the dice-requesting post was read
        mock_client.reply.return_value = {"id": 999}
        tool = ReplyShuiyuanTool(mock_client)
        r = self._call(tool, {"topic_id": 100, "dice_nums": 2, "dice_max": 6})
        self.assertFalse(r.isError)
        call = mock_client.reply.call_args
        self.assertEqual(call[0][0], 100)  # topic_id
        raw_arg = call[0][1]
        self.assertTrue(raw_arg.startswith(":game_die:"))
        self.assertEqual(len(raw_arg.split()), 3)
        self.assertEqual(call[0][2], 905)  # dice reply threads under the requesting post

    def test_read_posts_tool(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.readPosts.return_value = {"post_stream": {"posts": [{"id": 9671613}]}}
        tool = ReadShuiyuanPostsTool(mock_client)
        r = self._call(tool, {"topic_id": 467752, "post_ids": [9671613]})
        self.assertFalse(r.isError)
        mock_client.readPosts.assert_called_once_with(467752, [9671613])

    def test_read_posts_tool_empty_ids(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        tool = ReadShuiyuanPostsTool(mock_client)
        r = self._call(tool, {"topic_id": 1, "post_ids": []})
        self.assertTrue(r.isError)

    def test_read_posts_tool_rejects_missing_ids(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.readPosts.return_value = {"post_stream": {"posts": []}}
        tool = ReadShuiyuanPostsTool(mock_client)
        r = self._call(tool, {"topic_id": 451690, "post_ids": [9668469]})
        self.assertTrue(r.isError)
        result = json.loads(r.result)
        self.assertEqual(result["missing_post_ids"], [9668469])

    def test_read_posts_tool_caps_at_20(self) -> None:
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.readPosts.return_value = {}
        tool = ReadShuiyuanPostsTool(mock_client)
        ids = list(range(1, 30))
        self._call(tool, {"topic_id": 1, "post_ids": ids})
        sent = mock_client.readPosts.call_args[0][1]
        self.assertEqual(len(sent), 20)

    def test_read_posts_records_target_for_single_post(self) -> None:
        """A single-post read is focused -> recorded for reply threading."""
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.getCurrentUsername.return_value = "bot"
        mock_client.readPosts.return_value = {
            "post_stream": {"posts": [{"id": 9671613, "post_number": 917}]}
        }
        tool = ReadShuiyuanPostsTool(mock_client)
        self._call(tool, {"topic_id": 467752, "post_ids": [9671613]})
        mock_client.setReplyTarget.assert_called_once_with(467752, 917)

    def test_read_posts_no_target_for_multiple(self) -> None:
        """Multi-post reads are ambiguous -> no target recorded."""
        mock_client = mock.Mock(spec=ShuiyuanClient)
        mock_client.getCurrentUsername.return_value = "bot"
        mock_client.readPosts.return_value = {
            "post_stream": {
                "posts": [
                    {"id": 1, "post_number": 1},
                    {"id": 2, "post_number": 2},
                ]
            }
        }
        tool = ReadShuiyuanPostsTool(mock_client)
        self._call(tool, {"topic_id": 1, "post_ids": [1, 2]})
        mock_client.setReplyTarget.assert_not_called()


class SkillLoaderDiscoveryTest(unittest.TestCase):
    """Verify SkillLoader discovers SKILL.md entries under skills/."""

    def test_deepsearch_skill_discovered(self) -> None:
        from agent.skills.SkillRegistry import SkillRegistry
        registry = SkillRegistry()
        names = [s["name"] for s in registry.index()]
        self.assertIn("shuiyuan-deepsearch", names)
        self.assertNotIn("shuiyuan", names)


class DiceCommandTest(unittest.TestCase):
    """Pure logic tests for the dice-roll command detector."""

    def test_dice_detects_basic_roll(self) -> None:
        m = detectDice("roll 2d6")
        self.assertIsNotNone(m)
        self.assertEqual(m.nums, 2)
        self.assertEqual(m.max_val, 6)

    def test_dice_detects_chinese(self) -> None:
        m = detectDice("投掷 4d20")
        self.assertIsNotNone(m)
        self.assertEqual(m.nums, 4)
        self.assertEqual(m.max_val, 20)

    def test_dice_extracts_mention(self) -> None:
        """When @user is present, mentioned field is populated."""
        m = detectDice("@SomeoneElse roll 2d6")
        self.assertIsNotNone(m)
        self.assertEqual(m.mentioned, "SomeoneElse")
        self.assertEqual(m.nums, 2)
        self.assertEqual(m.max_val, 6)

    def test_dice_no_mention_when_bare(self) -> None:
        m = detectDice("roll 2d6")
        self.assertIsNotNone(m)
        self.assertIsNone(m.mentioned)

    def test_dice_ignores_plain_text(self) -> None:
        self.assertIsNone(detectDice("nothing here"))
        self.assertIsNone(detectDice(""))

    def test_dice_rejects_invalid_counts(self) -> None:
        self.assertIsNone(detectDice("roll 0d6"))
        self.assertIsNone(detectDice("roll 3d0"))

    def test_dice_uses_multi_line(self) -> None:
        """Only the first matching line should be used."""
        text = "some chatter\nroll 1d6\nmore text"
        self.assertIsNotNone(detectDice(text))

    def test_rollDice_format(self) -> None:
        """rollDice must return :game_die: with N numbers."""
        m = DiceMatch(nums=3, max_val=10)
        import random as rn
        rn.seed(42)
        result = rollDice(m)
        self.assertTrue(result.startswith(":game_die:"))
        parts = result.split()
        self.assertEqual(len(parts), 4)  # :game_die: + 3 numbers

    def test_dice_randomness(self) -> None:
        """Same seed → same result."""
        import random as rn
        m = DiceMatch(nums=2, max_val=10)
        rn.seed(42)
        a = rollDice(m)
        rn.seed(42)
        b = rollDice(m)
        self.assertEqual(a, b)


class DiceInjectionTest(unittest.TestCase):
    """_injectDiceNums must attach dice_nums / dice_max only for bare rolls."""

    _MOCK_POST_BARE = {
        "cooked": "<p>roll 3d6</p>",
        "post_number": 905,
    }

    _MOCK_POST_AT_OTHER = {
        "raw": "@Bob roll 2d10",
        "post_number": 906,
    }

    _MOCK_POST_NORMAL = {
        "raw": "ordinary post",
        "post_number": 904,
    }

    def test_injects_on_bare_roll(self) -> None:
        """Bare roll (the @ in cooked is the poster, not a command target)."""
        data = {"posts": [dict(self._MOCK_POST_BARE)]}
        _injectDiceNums(data)
        p = data["posts"][0]
        self.assertIn("dice_nums", p)
        self.assertIn("dice_max", p)
        self.assertEqual(p["dice_nums"], 3)
        self.assertEqual(p["dice_max"], 6)

    def test_skips_at_other(self) -> None:
        """@Bob roll 2d10 → should NOT inject dice_nums/dice_max."""
        data = {"posts": [dict(self._MOCK_POST_AT_OTHER)]}
        _injectDiceNums(data)
        p = data["posts"][0]
        self.assertNotIn("dice_nums", p)
        self.assertIn("dice_at_other", p)

    def test_at_self_injects_when_bot_username(self) -> None:
        """@bot roll → when bot_username matches, inject dice_nums/dice_max."""
        data = {"posts": [{"raw": "@myBot roll 2d6"}]}
        _injectDiceNums(data, bot_username="myBot")
        p = data["posts"][0]
        self.assertIn("dice_nums", p)
        self.assertNotIn("dice_at_other", p)

    def test_skips_on_no_match(self) -> None:
        data = {"posts": [dict(self._MOCK_POST_NORMAL)]}
        _injectDiceNums(data)
        self.assertNotIn("dice_nums", data["posts"][0])

    def test_handles_empty_posts(self) -> None:
        data = {"posts": []}
        _injectDiceNums(data)  # must not raise


if __name__ == "__main__":
    unittest.main()
