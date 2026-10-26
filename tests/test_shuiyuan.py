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

from pydantic_ai import BinaryContent, RunContext, ToolFailed, ToolReturn  # noqa: E402

from agent.integrations.shuiyuan.ApiKeyFlow import (  # noqa: E402
    ApiKeyFlowError, ApiKeyRequest, completeRequest, prepareRequest,
)
from agent.integrations.shuiyuan.ShuiyuanClient import ShuiyuanApiError, ShuiyuanClient  # noqa: E402
from agent.integrations.shuiyuan.ShuiyuanConfig import (  # noqa: E402
    ShuiyuanConfig, ShuiyuanConfigError, loadShuiyuanConfig, saveShuiyuanConfig,
    SHUIYUAN_CONFIG_PATH,
)
from agent.integrations.shuiyuan.DiceCommand import DiceMatch, detectDice, rollDice  # noqa: E402
from agent.attachments.Attachment import SOURCE_FORUM_AVATAR, SOURCE_FORUM_IMAGE, Attachment  # noqa: E402
from agent.runtime.RunDeps import PydanticRunDeps  # noqa: E402
from agent.tools.AsyncShuiyuanToolset import (  # noqa: E402
    _inject_dice, _parseTopicUrl, buildAsyncShuiyuanToolset, downloadShuiyuanAvatar,
    readShuiyuanCulture,
)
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

    def test_avatar_size_defaults_invalid_and_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "shuiyuan.json"
            with mock.patch("agent.integrations.shuiyuan.ShuiyuanConfig.SHUIYUAN_CONFIG_PATH", path):
                self.assertEqual(loadShuiyuanConfig().avatar_size, 240)
                path.write_text(json.dumps({"api_key": "k", "avatar_size": "bad"}), encoding="utf-8")
                with self.assertRaises(ShuiyuanConfigError):
                    loadShuiyuanConfig()
                path.write_text(json.dumps({"api_key": "k", "avatar_size": 120}), encoding="utf-8")
                self.assertEqual(loadShuiyuanConfig().avatar_size, 120)
                saveShuiyuanConfig(loadShuiyuanConfig())
                self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["avatar_size"], 120)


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

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.post")
    def test_upload_image_multipart_returns_short_url(self, mock_post) -> None:
        mock_post.return_value = self._mockResp(
            200, {"short_url": "upload://abc.png", "url": "/uploads/default/abc.png"}
        )
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        data = client.uploadImage(b"\x89PNG\r\n\x1a\n", "a.png", "image/png")
        self.assertEqual(data["short_url"], "upload://abc.png")
        kwargs = mock_post.call_args.kwargs
        self.assertEqual(kwargs["data"], {"type": "composer"})
        self.assertEqual(kwargs["files"]["file"], ("a.png", b"\x89PNG\r\n\x1a\n", "image/png"))

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.post")
    def test_upload_image_401_raises(self, mock_post) -> None:
        mock_post.return_value = self._mockResp(401)
        client = ShuiyuanClient(ShuiyuanConfig(api_key="bad"))
        with self.assertRaises(ShuiyuanApiError):
            client.uploadImage(b"x", "a.png", "image/png")

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.post")
    def test_upload_image_missing_short_url_raises(self, mock_post) -> None:
        mock_post.return_value = self._mockResp(200, {"id": 1})
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        with self.assertRaises(ShuiyuanApiError):
            client.uploadImage(b"x", "a.png", "image/png")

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
        self.assertFalse(mock_get.call_args.kwargs.get("follow_redirects"))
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
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["status"], "succeeded")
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
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["status"], "succeeded")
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
        self.assertEqual(result["status"], "succeeded")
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
        self.assertEqual(result["status"], "succeeded")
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
        with self.assertRaisesRegex(ShuiyuanApiError, "could not be confirmed"):
            client.reactToPost(9671613, "xray")

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.put")
    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_react_to_post_requires_current_state(self, mock_get, mock_put) -> None:
        mock_get.return_value = self._mockResp(200, {"id": 9671613})
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        with self.assertRaisesRegex(ShuiyuanApiError, "my_retorts"):
            client.reactToPost(9671613, "heart")
        mock_put.assert_not_called()

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_get_poll_voters_sends_expected_params(self, mock_get) -> None:
        mock_get.return_value = self._mockResp(200, {"voters": []})
        client = ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        client.getPollVoters(33, "poll", 50, 2)
        self.assertIn("/polls/voters.json", mock_get.call_args[0][0])
        self.assertEqual(mock_get.call_args[1]["params"],
                         {"post_id": 33, "poll_name": "poll", "limit": 50, "page": 2})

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
    def test_resolve_exact_number_with_gaps(self, mock_get) -> None:
        mock_get.return_value = self._mockResp(200, {"post_stream":{"posts":[{"id":202,"post_number":7},{"id":303,"post_number":9}]}})
        client=ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        self.assertEqual(client.resolvePost(42,7)["id"],202)
        self.assertEqual(mock_get.call_args.kwargs["params"]["include_raw"],"true")

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_resolve_missing_number_does_not_use_visible_position(self, mock_get) -> None:
        mock_get.return_value = self._mockResp(200, {"post_stream":{"posts":[{"id":202,"post_number":7}]}})
        client=ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        with self.assertRaisesRegex(ShuiyuanApiError,"not returned"):
            client.resolvePost(42,1)

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get")
    def test_resolve_rejects_missing_post(self, mock_get) -> None:
        mock_get.return_value = self._mockResp(200, {"post_stream":{"posts":[]}})
        with self.assertRaisesRegex(ShuiyuanApiError,"not returned"):
            ShuiyuanClient(ShuiyuanConfig(api_key="k")).resolvePost(42,1)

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

    def test_client_has_no_implicit_reply_target(self) -> None:
        client=ShuiyuanClient(ShuiyuanConfig(api_key="k"))
        self.assertFalse(hasattr(client,"_reply_targets"))
        self.assertFalse(hasattr(client,"setReplyTarget"))

    @mock.patch("agent.integrations.shuiyuan.ShuiyuanClient.httpx.post")
    def test_post_401_raises(self, mock_post) -> None:
        mock_post.return_value = self._mockResp(401)
        client = ShuiyuanClient(ShuiyuanConfig(api_key="bad"))
        with self.assertRaises(ShuiyuanApiError):
            client.createTopic("T", "B")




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
    """_inject_dice must attach dice_nums / dice_max only for bare rolls."""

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
        _inject_dice(data)
        p = data["posts"][0]
        self.assertIn("dice_nums", p)
        self.assertIn("dice_max", p)
        self.assertEqual(p["dice_nums"], 3)
        self.assertEqual(p["dice_max"], 6)

    def test_skips_at_other(self) -> None:
        """@Bob roll 2d10 → should NOT inject dice_nums/dice_max."""
        data = {"posts": [dict(self._MOCK_POST_AT_OTHER)]}
        _inject_dice(data)
        p = data["posts"][0]
        self.assertNotIn("dice_nums", p)
        self.assertIn("dice_at_other", p)

    def test_at_self_injects_when_bot_username(self) -> None:
        """@bot roll → when bot_username matches, inject dice_nums/dice_max."""
        data = {"posts": [{"raw": "@myBot roll 2d6"}]}
        _inject_dice(data, username="myBot")
        p = data["posts"][0]
        self.assertIn("dice_nums", p)
        self.assertNotIn("dice_at_other", p)

    def test_skips_on_no_match(self) -> None:
        data = {"posts": [dict(self._MOCK_POST_NORMAL)]}
        _inject_dice(data)
        self.assertNotIn("dice_nums", data["posts"][0])

    def test_handles_empty_posts(self) -> None:
        data = {"posts": []}
        _inject_dice(data)  # must not raise


class ShuiyuanAvatarTest(unittest.IsolatedAsyncioTestCase):
    """avatarUrl resolution + get_shuiyuan_user(enabled=True) avatar download."""

    PNG_BYTES = b"\x89PNG\r\n\x1a\nfakepng"

    @staticmethod
    def _client(avatar_size: int = 240) -> mock.Mock:
        client = mock.Mock(spec=ShuiyuanClient)
        client.avatarSize = avatar_size
        client.avatarUrl.side_effect = (
            lambda template, size: f"https://shuiyuan.sjtu.edu.cn{template}".replace("{size}", str(size))
        )
        client.download.return_value = ShuiyuanAvatarTest.PNG_BYTES
        return client

    @staticmethod
    def _attachments() -> mock.Mock:
        service = mock.Mock()
        service.createAttachment.return_value = mock.Mock(attachment_id="att-1")
        return service

    def test_avatar_size_comes_from_config(self) -> None:
        client = ShuiyuanClient(ShuiyuanConfig(avatar_size=320))
        self.assertEqual(client.avatarSize, 320)

    def test_avatar_url_replaces_size_and_joins_site(self) -> None:
        client = ShuiyuanClient(ShuiyuanConfig())
        url = client.avatarUrl("/user_avatar/shuiyuan.sjtu.edu.cn/jet/{size}/123_2.png", 240)
        self.assertEqual(
            url,
            "https://shuiyuan.sjtu.edu.cn/user_avatar/shuiyuan.sjtu.edu.cn/jet/240/123_2.png",
        )

    def test_avatar_url_keeps_absolute_cdn_url(self) -> None:
        client = ShuiyuanClient(ShuiyuanConfig())
        url = client.avatarUrl("https://sea1.discourse-cdn.com/user_avatar/{size}/x.png", 96)
        self.assertEqual(url, "https://sea1.discourse-cdn.com/user_avatar/96/x.png")

    async def test_download_stores_avatar_attachment(self) -> None:
        client = self._client()
        service = self._attachments()
        avatar, content = await downloadShuiyuanAvatar(
            client, service, "chat-1",
            username="jet",
            template="/user_avatar/x/{size}/a.png",
            size=480,
        )
        self.assertEqual(content, self.PNG_BYTES)
        self.assertEqual(avatar["attachment_id"], "att-1")
        self.assertEqual(avatar["size"], 480)
        self.assertEqual(avatar["mime_type"], "image/png")
        self.assertIn("/480/", avatar["url"])
        kwargs = service.createAttachment.call_args.kwargs
        self.assertEqual(kwargs["session_id"], "chat-1")
        self.assertEqual(kwargs["source"], SOURCE_FORUM_AVATAR)
        self.assertEqual(kwargs["filename"], "shuiyuan_avatar_jet.png")
        self.assertEqual(kwargs["content"], self.PNG_BYTES)
        client.download.assert_called_once_with(avatar["url"])

    async def test_size_zero_falls_back_to_config_and_clamps(self) -> None:
        avatar, _ = await downloadShuiyuanAvatar(
            self._client(avatar_size=5000), self._attachments(), "chat-1",
            username="jet",
            template="/user_avatar/x/{size}/a.png",
            size=0,
        )
        self.assertEqual(avatar["size"], 1000)

    async def test_missing_avatar_template_fails(self) -> None:
        with self.assertRaises(ToolFailed):
            await downloadShuiyuanAvatar(
                self._client(), self._attachments(), "chat-1",
                username="jet", template="   ", size=240,
            )

    def test_toolset_exposes_split_user_tools(self) -> None:
        full = buildAsyncShuiyuanToolset().tools
        self.assertIn("get_shuiyuan_user_info", full)
        self.assertIn("get_shuiyuan_user_avatar", full)
        self.assertNotIn("get_shuiyuan_user", full)
        from agent.runtime.ToolProfiles import CHAT_PROFILE, exposedToolNames
        restricted = frozenset(full) - {"extract_shuiyuan_images", "get_shuiyuan_user_avatar"}
        no_images = exposedToolNames(buildAsyncShuiyuanToolset(), CHAT_PROFILE, restricted)
        self.assertIn("get_shuiyuan_user_info", no_images)
        self.assertNotIn("get_shuiyuan_user_avatar", no_images)


class ShuiyuanAsyncToolTest(unittest.IsolatedAsyncioTestCase):
    """Tool closures honour deps.tool_result_char_limit and the avatar contract."""

    def _ctx(self, client, service=None, limit=8000) -> RunContext:
        return RunContext(
            deps=PydanticRunDeps(
                owner_id="chat-1", owner_type="chat", owner=None,
                shuiyuan_client=client,
                attachment_service=service,
            ),
            model=None, usage=None,
        )

    @staticmethod
    def _client() -> mock.Mock:
        client = mock.Mock(spec=ShuiyuanClient)
        client.postUrl.side_effect = lambda tid,n: f"https://shuiyuan.sjtu.edu.cn/t/topic/{tid}/{n}"
        client.avatarSize = 240
        client.avatarUrl.side_effect = (
            lambda template, size: f"https://shuiyuan.sjtu.edu.cn{template}".replace("{size}", str(size))
        )
        client.download.return_value = ShuiyuanAvatarTest.PNG_BYTES
        client.getUser.return_value = {
            "user": {"avatar_template": "/user_avatar/x/{size}/a.png"},
        }
        return client

    async def test_search_truncated_to_configured_limit(self) -> None:
        client = self._client()
        client.search.return_value = {"topics": [{"id":1,"title": "x" * 30000}], "posts":[{"topic_id":1,"post_number":1}]}
        tool = buildAsyncShuiyuanToolset().tools["search_shuiyuan"].function
        result = await tool(self._ctx(client, limit=500), query="t")
        from agent.runtime.ToolResultPolicy import normalizeResult, serialize
        bounded = normalizeResult(result)
        self.assertTrue(bounded["truncated"])
        self.assertLessEqual(len(serialize(bounded["content"])), 20000)

    async def test_default_limit_keeps_small_result(self) -> None:
        client = self._client()
        client.search.return_value = {"topics": []}
        tool = buildAsyncShuiyuanToolset().tools["search_shuiyuan"].function
        result = await tool(self._ctx(client), query="t")
        self.assertNotIn("truncated", result)

    async def test_avatar_tool_returns_image_and_payload(self) -> None:
        tool = buildAsyncShuiyuanToolset().tools["get_shuiyuan_user_avatar"].function
        result = await tool(
            self._ctx(self._client(), service=ShuiyuanAvatarTest._attachments()),
            username="jet",
        )
        self.assertIsInstance(result, ToolReturn)
        payload = json.loads(result.return_value)
        self.assertEqual(payload["avatar"]["attachment_id"], "att-1")
        self.assertIn("附件库", payload["note"])
        self.assertEqual(len(result.content), 1)
        image = result.content[0]
        self.assertIsInstance(image, BinaryContent)
        self.assertEqual(image.media_type, "image/png")
        self.assertEqual(image.data, ShuiyuanAvatarTest.PNG_BYTES)

    async def test_avatar_template_shortcut_skips_profile_lookup(self) -> None:
        client = self._client()
        tool = buildAsyncShuiyuanToolset().tools["get_shuiyuan_user_avatar"].function
        result = await tool(
            self._ctx(client, service=ShuiyuanAvatarTest._attachments()),
            username="jet",
        )
        self.assertIsInstance(result, ToolReturn)
        payload = json.loads(result.return_value)
        self.assertEqual(payload["avatar"]["size"], 240)
        self.assertEqual(payload["avatar"]["url"], "https://shuiyuan.sjtu.edu.cn/user_avatar/x/240/a.png")
        client.getUser.assert_called_once_with("jet")

    @staticmethod
    def _reply_service(*attachments: Attachment) -> mock.Mock:
        service = mock.Mock()
        by_id = {a.attachment_id: a for a in attachments}
        service.get.side_effect = lambda sid, aid: by_id.get(aid)
        service.loadContent.return_value = ShuiyuanAvatarTest.PNG_BYTES
        return service

    @staticmethod
    def _reply_tool():
        return buildAsyncShuiyuanToolset().tools["reply_shuiyuan"].function

    async def test_reply_with_images_uploads_and_embeds_markdown(self) -> None:
        client = self._client()
        client.resolvePost.return_value = {"id": 33, "post_number": 3}
        client.reply.return_value = {"id": 901, "topic_id": 5}
        client.uploadImage.side_effect = [
            {"short_url": "upload://a.png"}, {"short_url": "upload://b.png"},
        ]
        service = self._reply_service(
            Attachment(attachment_id="att-1", filename="one.png", mime_type="image/png",
                       size=12, source=SOURCE_FORUM_IMAGE),
            Attachment(attachment_id="att-2", filename="two.png", mime_type="image/png",
                       size=12, source=SOURCE_FORUM_AVATAR),
        )
        ctx = self._ctx(client, service=service)
        result = await self._reply_tool()(
            ctx, topic_id=5, post_number=3, content="Look:", attachment_ids=["att-1", "att-2"],
        )
        payload = json.loads(result)
        self.assertEqual(payload["images"], 2)
        self.assertEqual([u["short_url"] for u in payload["uploads"]], ["upload://a.png", "upload://b.png"])
        posted = client.reply.call_args.args
        self.assertEqual(posted[0], 5)
        self.assertIn("Look:", posted[1])
        self.assertIn("![one.png](upload://a.png)", posted[1])
        self.assertIn("![two.png](upload://b.png)", posted[1])
        self.assertEqual(posted[2], 3)

    async def test_reply_without_images_unchanged(self) -> None:
        client = self._client()
        client.resolvePost.return_value = {"id": 11, "post_number": 1}
        client.reply.return_value = {"id": 902, "topic_id": 5}
        result = await self._reply_tool()(self._ctx(client), topic_id=5, content="hi")
        payload = json.loads(result)
        self.assertEqual(payload["images"], 0)
        client.uploadImage.assert_not_called()
        self.assertIn("hi", client.reply.call_args.args[1])
        self.assertNotIn("![", client.reply.call_args.args[1])

    async def test_reply_rejects_non_image_attachment(self) -> None:
        client = self._client()
        service = self._reply_service(
            Attachment(attachment_id="doc", filename="doc.pdf", mime_type="application/pdf",
                       size=12, source="web_upload"),
        )
        with self.assertRaises(ToolFailed):
            await self._reply_tool()(
                self._ctx(client, service=service), topic_id=5, content="x",
                attachment_ids=["doc"],
            )
        client.uploadImage.assert_not_called()
        client.reply.assert_not_called()

    async def test_reply_rejects_missing_attachment(self) -> None:
        client = self._client()
        service = self._reply_service()
        with self.assertRaises(ToolFailed):
            await self._reply_tool()(
                self._ctx(client, service=service), topic_id=5, content="x",
                attachment_ids=["nope"],
            )
        client.reply.assert_not_called()

    async def test_reply_rejects_more_than_four_images(self) -> None:
        client = self._client()
        with self.assertRaises(ToolFailed):
            await self._reply_tool()(
                self._ctx(client, service=mock.Mock()), topic_id=5, content="x",
                attachment_ids=["a", "b", "c", "d", "e"],
            )
        client.reply.assert_not_called()


class ShuiyuanCultureTest(unittest.TestCase):
    """The merged read-only culture lookup lives inside the async toolset."""

    def test_lookup_returns_matching_excerpt(self) -> None:
        result = readShuiyuanCulture("cy", max_chars=1200)
        self.assertIn("cy", result)
        self.assertLessEqual(len(result), 1200 + len("\n…[culture guide excerpt truncated]"))

    def test_unknown_term_does_not_dump_the_guide(self) -> None:
        result = readShuiyuanCulture("term-that-does-not-exist")
        self.assertIn("No Shuiyuan culture-guide entry matched", result)

    def test_toolset_exposes_plain_read_only_tool(self) -> None:
        from agent.tools.AsyncShuiyuanToolset import buildAsyncShuiyuanToolset
        toolset = buildAsyncShuiyuanToolset()
        self.assertIn("read_shuiyuan_culture", toolset.tools)
        self.assertIn("unfamiliar Shuiyuan", toolset.tools["read_shuiyuan_culture"].description)


class ShuiyuanTopicUrlTest(unittest.IsolatedAsyncioTestCase):
    """Pasted links resolve in the tool layer: url param, post_number semantics."""

    SITE = "https://shuiyuan.sjtu.edu.cn"

    def _ctx(self, client, limit=8000) -> RunContext:
        return RunContext(
            deps=PydanticRunDeps(
                owner_id="chat-1", owner_type="chat", owner=None,
                shuiyuan_client=client,
            ),
            model=None, usage=None,
        )

    @staticmethod
    def _client() -> mock.Mock:
        client = mock.Mock(spec=ShuiyuanClient)
        client.site = ShuiyuanTopicUrlTest.SITE
        client.getCurrentUsername.return_value = "tester"
        return client

    def _tool(self):
        return buildAsyncShuiyuanToolset().tools["read_shuiyuan_topic"].function

    def test_parse_variants(self) -> None:
        site = self.SITE
        self.assertEqual(_parseTopicUrl("https://shuiyuan.sjtu.edu.cn/t/topic/467752/1695", site), (467752, 1695))
        self.assertEqual(_parseTopicUrl("https://shuiyuan.sjtu.edu.cn/t/topic/467752", site), (467752, 0))
        self.assertEqual(_parseTopicUrl("https://shuiyuan.sjtu.edu.cn/t/topic/467752/1695/?u=me", site), (467752, 1695))
        self.assertEqual(_parseTopicUrl("https://shuiyuan.sjtu.edu.cn/t/467752", site), (467752, 0))
        # non-numeric tail ("last") means topic-level read, not a floor
        self.assertEqual(_parseTopicUrl("https://shuiyuan.sjtu.edu.cn/t/topic/467752/last", site), (467752, 0))
        self.assertEqual(_parseTopicUrl("/t/topic/467752/1695", site), (467752, 1695))  # bare path

    def test_parse_rejects_foreign_host_and_garbage(self) -> None:
        with self.assertRaises(ToolFailed):
            _parseTopicUrl("https://forum.example.com/t/topic/1/2", self.SITE)
        with self.assertRaises(ToolFailed):
            _parseTopicUrl("https://shuiyuan.sjtu.edu.cn/questions/123", self.SITE)

    async def test_url_focuses_post_number(self) -> None:
        client = self._client()
        client.readTopic.return_value = {
            "id": 467752, "title": "t", "slug": "topic", "posts_count": 1686,
            "post_stream": {"posts": [{"id": 10197022, "post_number": 1695, "cooked": "<p>x</p>"}]},
        }
        result = await self._tool()(
            self._ctx(client), url="https://shuiyuan.sjtu.edu.cn/t/topic/467752/1695",
        )
        client.readTopic.assert_called_once_with(467752, post_number=1695, page=0)
        self.assertIn("1695", result)
        self.assertFalse(hasattr(client, "setReplyTarget"))

    async def test_url_without_tail_reads_whole_topic(self) -> None:
        client = self._client()
        client.readTopic.return_value = {
            "id": 467752, "posts_count": 1686,
            "post_stream": {"posts": [{"id": 1, "post_number": 1, "cooked": "x"}]},
        }
        await self._tool()(self._ctx(client), url="https://shuiyuan.sjtu.edu.cn/t/topic/467752")
        client.readTopic.assert_called_once_with(467752, post_number=0, page=0)

    async def test_url_conflicts_with_explicit_params(self) -> None:
        client = self._client()
        with self.assertRaises(ToolFailed):
            await self._tool()(
                self._ctx(client),
                url="https://shuiyuan.sjtu.edu.cn/t/topic/467752/1695", topic_id=1,
            )
        client.readTopic.assert_not_called()


if __name__ == "__main__":
    unittest.main()
