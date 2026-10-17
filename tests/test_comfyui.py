"""ComfyUI integration tests: config, template binding/patching, client
(httpx mocked), and the generate_image toolset. No real ComfyUI server is
ever contacted."""

from __future__ import annotations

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

import httpx  # noqa: E402
from pydantic_ai import BinaryContent, RunContext, ToolFailed, ToolReturn  # noqa: E402

from agent.attachments.Attachment import SOURCE_DIFFUSION, Attachment  # noqa: E402
from agent.integrations.comfyui import loadComfyUIConfig  # noqa: E402
from agent.integrations.comfyui.ComfyUIConfig import (  # noqa: E402
    ComfyUIConfig, ComfyUIConfigError, ComfyUITemplateConfig,
    COMFYUI_CONFIG_PATH,
)
from agent.integrations.comfyui.ComfyUIClient import ComfyUIApiError, ComfyUIClient  # noqa: E402
from agent.integrations.comfyui.ComfyUITemplate import (  # noqa: E402
    ComfyUITemplateError, buildGraph, loadTemplate, validateBindings,
)
from agent.runtime.RunDeps import PydanticRunDeps  # noqa: E402
from agent.tools.AsyncComfyUIToolset import buildAsyncComfyUIToolset  # noqa: E402

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24


def _miniGraph() -> dict:
    """A deliberately non-Qwen template (SD-style input names) proving the
    bindings are generic. Node ids are arbitrary strings."""
    return {
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "m.safetensors"}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": 512, "height": 512, "batch_size": 1}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["4", 0]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "bad hands", "clip": ["4", 0]}},
        "10": {"class_type": "FakeEditEncode", "inputs": {"resolution": 0, "clip": ["4", 1]}},
        "11": {"class_type": "FakeSwitch", "inputs": {"switch": "True", "on_true": ["5", 0], "on_false": ["10", 1]}},
        "3": {"class_type": "KSampler", "inputs": {
            "seed": 0, "steps": 20, "cfg": 8.0, "sampler_name": "euler",
            "scheduler": "normal", "denoise": 1.0, "model": ["4", 0],
            "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["11", 0],
        }},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "claw", "images": ["8", 0]}},
    }


def _miniBindings() -> dict:
    return {
        "prompt": {"node": "6", "input": "text"},
        "negative": {"node": "7", "input": "text"},
        "refs": {"node": "10", "input_prefix": "images.image_", "max": 3, "resolution_input": "resolution"},
        "sampler": {"node": "3"},
        "latent": {
            "node": "5", "batch_input": "batch_size",
            # real booleans: the switch input is BOOLEAN and string "False"
            # is truthy in Python (the array/wolf tiling-artifact root cause)
            "mode_switch": {"node": "11", "input": "switch", "with_refs": False, "without_refs": True},
        },
        "output": {"node": "9"},
    }


def _writeTemplate(directory: Path, graph: dict | None = None) -> ComfyUITemplateConfig:
    path = directory / "mini.api.json"
    path.write_text(json.dumps(graph or _miniGraph()), encoding="utf-8")
    return ComfyUITemplateConfig(
        name="mini", path=str(path),
        description="mini test template",
        bindings=_miniBindings(), strip_nodes=("9b",),
    )


def _writeConfigJson(directory: Path, raw: object) -> Path:
    path = directory / "comfyui.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    return path


class ComfyUIConfigTest(unittest.TestCase):
    """config/comfyui.json: absent=None, malformed=strict error."""

    def test_missing_file_returns_none(self) -> None:
        with mock.patch.object(Path, "is_file", return_value=False):
            self.assertIsNone(loadComfyUIConfig())

    def _loadFrom(self, tmp: Path) -> object:
        with mock.patch(
            "agent.integrations.comfyui.ComfyUIConfig.COMFYUI_CONFIG_PATH",
            tmp / "comfyui.json",
        ):
            return loadComfyUIConfig()

    def test_valid_config_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            tpl = _writeTemplate(tmp)
            _writeConfigJson(tmp, {
                "base_url": "http://127.0.0.1:8188/",
                "templates": {"mini": {
                    "path": tpl.path, "description": tpl.description,
                    "bindings": _miniBindings(), "strip_nodes": ["9b"],
                }},
                "max_reference_images": 7,
            })
            cfg = self._loadFrom(tmp)
            assert isinstance(cfg, ComfyUIConfig)
            self.assertEqual(cfg.base_url, "http://127.0.0.1:8188")  # trailing / stripped
            self.assertEqual(cfg.max_reference_images, 7)
            self.assertEqual(cfg.default_template, "")  # defaults to first template
            self.assertIs(cfg.template(None), cfg.templates["mini"])
            self.assertIsNone(cfg.template("nope"))

    def test_malformed_json_raises(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            (tmp / "comfyui.json").write_text("{not json", encoding="utf-8")
            with self.assertRaises(ComfyUIConfigError):
                self._loadFrom(tmp)

    def test_unknown_binding_key_raises(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            tpl = _writeTemplate(tmp)
            _writeConfigJson(tmp, {"base_url": "http://x", "templates": {"mini": {
                "path": tpl.path, "bindings": {**_miniBindings(), "texture": {"node": "4"}},
            }}})
            with self.assertRaises(ComfyUIConfigError):
                self._loadFrom(tmp)

    def test_missing_required_binding_raises(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            tpl = _writeTemplate(tmp)
            bindings = _miniBindings()
            del bindings["output"]
            _writeConfigJson(tmp, {"base_url": "http://x", "templates": {"mini": {
                "path": tpl.path, "bindings": bindings,
            }}})
            with self.assertRaises(ComfyUIConfigError):
                self._loadFrom(tmp)

    def test_sampler_fixed_seed_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            tpl = _writeTemplate(tmp)
            bindings = _miniBindings() | {"sampler": {"node": "3", "fixed": {"seed": 5}}}
            _writeConfigJson(tmp, {"base_url": "http://x", "templates": {"mini": {
                "path": tpl.path, "bindings": bindings,
            }}})
            with self.assertRaises(ComfyUIConfigError):
                self._loadFrom(tmp)

    def test_unknown_default_template_raises(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            tpl = _writeTemplate(tmp)
            _writeConfigJson(tmp, {"base_url": "http://x", "default_template": "other",
                                   "templates": {"mini": {"path": tpl.path, "bindings": _miniBindings()}}})
            with self.assertRaises(ComfyUIConfigError):
                self._loadFrom(tmp)


class ComfyUITemplateTest(unittest.TestCase):
    """Binding validation and graph patching (generic, non-Qwen template)."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.template_config = _writeTemplate(Path(self._tmp.name))
        self.loaded = loadTemplate(self.template_config)

    def test_load_accepts_api_format(self) -> None:
        self.assertEqual(len(self.loaded.graph), 9)
        self.assertFalse(validateBindings(self.template_config, self.loaded.graph))

    def test_load_rejects_ui_format(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "ui.json"
            path.write_text(json.dumps({"nodes": [], "links": []}), encoding="utf-8")
            bad = ComfyUITemplateConfig(name="ui", path=str(path), bindings=_miniBindings())
            with self.assertRaises(ComfyUITemplateError):
                loadTemplate(bad)

    def test_validation_reports_missing_nodes_and_inputs(self) -> None:
        graph = _miniGraph()
        del graph["9"]
        problems = validateBindings(self.template_config, graph)
        self.assertTrue(any("output: node '9'" in p for p in problems))
        bad_inputs = dict(_miniBindings())
        bad_inputs["prompt"] = {"node": "6", "input": "not_text"}
        problems = validateBindings(
            ComfyUITemplateConfig(name="m", path="x", bindings=bad_inputs), graph | {"9": _miniGraph()["9"]}
        )
        self.assertTrue(any("no input 'not_text'" in p for p in problems))

    def test_txt2img_mode_patches_and_keeps_defaults(self) -> None:
        graph = buildGraph(self.loaded, prompt="a sunny beach")
        self.assertEqual(graph["6"]["inputs"]["text"], "a sunny beach")
        self.assertEqual(graph["7"]["inputs"]["text"], "bad hands")  # template default kept
        self.assertIs(graph["11"]["inputs"]["switch"], True)  # no refs -> txt2img
        self.assertEqual(graph["5"]["inputs"]["width"], 512)  # untouched
        self.assertNotIn("image_1", graph["10"]["inputs"])
        self.assertNotIn("9b", graph)

    def test_edit_mode_injects_reference_loaders(self) -> None:
        graph = buildGraph(
            self.loaded, prompt="make it night",
            reference_filenames=["claw_a.png", "claw_b.jpg"], ref_resolution=768,
        )
        self.assertEqual(graph["6"]["inputs"]["text"], "make it night")
        # autogrow V3 (ComfyUI >=0.3x) expects dotted keys so the executor
        # re-nests them into execute(images={...}); flat image_N fails.
        self.assertEqual(graph["10"]["inputs"]["images.image_1"], ["claw_ref_1", 0])
        self.assertEqual(graph["10"]["inputs"]["images.image_2"], ["claw_ref_2", 0])
        self.assertNotIn("image_1", graph["10"]["inputs"])
        self.assertEqual(graph["claw_ref_1"]["class_type"], "LoadImage")
        self.assertEqual(graph["claw_ref_1"]["inputs"]["image"], "claw_a.png")
        self.assertEqual(graph["10"]["inputs"]["resolution"], 768)
        self.assertIs(graph["11"]["inputs"]["switch"], False)  # refs -> edit branch

    def test_provided_params_override_and_absent_ones_survive(self) -> None:
        graph = buildGraph(
            self.loaded, prompt="x", steps=31, cfg=3.5, denoise=0.7,
            sampler_name="dpmpp_2m", scheduler="karras", seed=123,
            width=768, height=640, batch_size=2,
        )
        sampler = graph["3"]["inputs"]
        self.assertEqual(sampler["steps"], 31)
        self.assertEqual(sampler["cfg"], 3.5)
        self.assertEqual(sampler["denoise"], 0.7)
        self.assertEqual(sampler["sampler_name"], "dpmpp_2m")
        self.assertEqual(sampler["scheduler"], "karras")
        self.assertEqual(sampler["seed"], 123)
        latent = graph["5"]["inputs"]
        self.assertEqual(latent["width"], 768)  # literal overrides the link
        self.assertEqual(latent["height"], 640)
        self.assertEqual(latent["batch_size"], 2)

    def test_fixed_pins_values_over_model_args(self) -> None:
        cfg_with_fixed = ComfyUITemplateConfig(
            name="mini", path=self.template_config.path,
            bindings=_miniBindings() | {
                "sampler": {"node": "3", "fixed": {"denoise": 1.0, "cfg": 1.0}},
            }, strip_nodes=("9b",),
        )
        loaded = loadTemplate(cfg_with_fixed)
        graph = buildGraph(loaded, prompt="x", steps=31, cfg=3.5, denoise=0.7)
        sampler = graph["3"]["inputs"]
        self.assertEqual(sampler["denoise"], 1.0)   # pinned value wins
        self.assertEqual(sampler["cfg"], 1.0)       # pinned value wins
        self.assertEqual(sampler["steps"], 31)      # unpinned passes through

    def test_fixed_unknown_node_input_reported(self) -> None:
        bindings = _miniBindings() | {"sampler": {"node": "3", "fixed": {"speed": 2}}}
        problems = validateBindings(
            ComfyUITemplateConfig(name="m", path="x", bindings=bindings), _miniGraph()
        )
        self.assertTrue(any("no fixed input 'speed'" in p for p in problems))

    def test_reference_overflow_rejected(self) -> None:
        with self.assertRaises(ComfyUITemplateError):
            buildGraph(
                self.loaded, prompt="x",
                reference_filenames=["a", "b", "c", "d"],  # template max is 3
            )

    def test_missing_template_file_raises(self) -> None:
        bad = ComfyUITemplateConfig(name="gone", path="/nonexistent/x.json", bindings=_miniBindings())
        with self.assertRaises(ComfyUITemplateError):
            loadTemplate(bad)


def _resp(status: int, body: object | bytes) -> httpx.Response:
    if isinstance(body, bytes):
        return httpx.Response(status, content=body)
    return httpx.Response(status, json=body)


class ComfyUIClientTest(unittest.TestCase):
    """HTTP behaviour with httpx mocked; nothing leaves the process."""

    def _client(self, **overrides: object) -> ComfyUIClient:
        tpl = ComfyUITemplateConfig(name="mini", path="x", bindings=_miniBindings())
        cfg = ComfyUIConfig(base_url="http://127.0.0.1:8188", templates={"mini": tpl}, **overrides)
        return ComfyUIClient(cfg)

    def test_upload_returns_loadimage_value(self) -> None:
        client = self._client()
        response = _resp(200, {"name": "claw_a (1).png", "subfolder": "", "type": "input"})
        with mock.patch("agent.integrations.comfyui.ComfyUIClient.httpx.post", return_value=response) as post:
            value = client.uploadImage(PNG_BYTES, "claw_a.png", "image/png")
        self.assertEqual(value, "claw_a (1).png")
        kwargs = post.call_args.kwargs
        self.assertEqual(kwargs["data"]["type"], "input")

    def test_upload_with_subfolder_prefixes_value(self) -> None:
        client = self._client()
        response = _resp(200, {"name": "b.png", "subfolder": "claw", "type": "input"})
        with mock.patch("agent.integrations.comfyui.ComfyUIClient.httpx.post", return_value=response):
            self.assertEqual(client.uploadImage(PNG_BYTES, "b.png", "image/png"), "claw/b.png")

    def test_upload_http_error_raises(self) -> None:
        client = self._client()
        with mock.patch("agent.integrations.comfyui.ComfyUIClient.httpx.post", return_value=_resp(500, {})):
            with self.assertRaises(ComfyUIApiError):
                client.uploadImage(PNG_BYTES, "a.png", "image/png")

    def test_submit_returns_prompt_id(self) -> None:
        client = self._client()
        response = _resp(200, {"prompt_id": "abc-1", "number": 1, "node_errors": {}})
        with mock.patch("agent.integrations.comfyui.ComfyUIClient.httpx.post", return_value=response) as post:
            self.assertEqual(client.submit({"1": {}}, "cid", "abc-1"), "abc-1")
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["prompt_id"], "abc-1")
        self.assertEqual(payload["client_id"], "cid")

    def test_submit_validation_error_includes_node_errors(self) -> None:
        client = self._client()
        response = _resp(400, {
            "error": {"type": "invalid_prompt", "message": "Prompt has no outputs"},
            "node_errors": {"6": {"errors": [{"message": " Required input is missing"}]}},
        })
        with mock.patch("agent.integrations.comfyui.ComfyUIClient.httpx.post", return_value=response):
            with self.assertRaises(ComfyUIApiError) as caught:
                client.submit({"6": {}}, "cid", "pid")
        self.assertIn("Prompt has no outputs", str(caught.exception))
        self.assertIn("node 6", str(caught.exception))

    def test_wait_completion_polls_until_done(self) -> None:
        client = self._client()
        entry = {"outputs": {"9": {"images": [{"filename": "x.png", "subfolder": "", "type": "output"}]}},
                 "status": {"status_str": "success", "completed": True}}
        calls = iter([None, None, entry])
        sleeps: list[float] = []
        with mock.patch.object(client, "fetchHistory", side_effect=lambda _: next(calls)):
            result = client.waitCompletion("pid", sleep=lambda s: sleeps.append(s))
        self.assertEqual(result["outputs"]["9"]["images"][0]["filename"], "x.png")
        self.assertEqual(sleeps, [2.0, 2.0])  # default poll interval from config

    def test_wait_completion_reports_execution_error(self) -> None:
        client = self._client()
        entry = {"outputs": {}, "status": {"status_str": "error", "messages": [
            ["execution_error", {"node_type": "KSampler", "exception_message": "CUDA out of memory"}]]}}
        with mock.patch.object(client, "fetchHistory", return_value=entry):
            with self.assertRaises(ComfyUIApiError) as caught:
                client.waitCompletion("pid")
        self.assertIn("CUDA out of memory", str(caught.exception))

    def test_wait_completion_timeout_keeps_prompt_id(self) -> None:
        client = self._client()
        with mock.patch.object(client, "fetchHistory", return_value=None):
            with self.assertRaises(ComfyUIApiError) as caught:
                client.waitCompletion("pid-42", timeout_seconds=-1)
        self.assertIn("pid-42", str(caught.exception))
        self.assertIn("still running", str(caught.exception))

    def test_output_images_filters_non_dicts(self) -> None:
        entry = {"outputs": {"9": {"images": [
            {"filename": "a.png", "subfolder": "", "type": "output"}, "garbage"]}}}
        images = ComfyUIClient.outputImages(entry, "9")
        self.assertEqual(len(images), 1)
        self.assertEqual(ComfyUIClient.outputImages(entry, "missing"), [])

    def test_download_returns_bytes(self) -> None:
        client = self._client()
        with mock.patch(
            "agent.integrations.comfyui.ComfyUIClient.httpx.get",
            return_value=_resp(200, PNG_BYTES),
        ) as get:
            data = client.downloadImage("a.png", "sub", "output")
        self.assertEqual(data, PNG_BYTES)
        self.assertEqual(
            get.call_args.kwargs["params"],
            {"filename": "a.png", "subfolder": "sub", "type": "output"},
        )


class _FakeAttachmentService:
    """Minimal stand-in for gateway/AttachmentStore (no filesystem)."""

    def __init__(self) -> None:
        self._by_id: dict[str, Attachment] = {}
        self.created: list[dict] = []
        self._counter = 0

    def add(self, attachment_id: str, filename: str, mime_type: str) -> None:
        self._by_id[attachment_id] = Attachment(
            attachment_id=attachment_id, filename=filename,
            mime_type=mime_type, size=64, source="web_upload",
        )

    def get(self, owner_id: str, attachment_id: str) -> Attachment:
        return self._by_id[attachment_id]

    def loadContent(self, owner_id: str, attachment_id: str) -> bytes:
        return PNG_BYTES

    def createAttachment(self, **kwargs: object) -> Attachment:
        self._counter += 1
        attachment = Attachment(
            attachment_id=f"gen-{self._counter}",
            filename=str(kwargs["filename"]),
            mime_type=str(kwargs["mime_type"]),
            size=len(kwargs["content"]),
            source=str(kwargs["source"]),
        )
        self.created.append(kwargs)
        return attachment


class ComfyUIToolsetTest(unittest.IsolatedAsyncioTestCase):
    """generate_image contract: same-turn BinaryContent + attachment store."""

    def _ctx(self, client, service, limit=8000) -> RunContext:
        return RunContext(
            deps=PydanticRunDeps(
                owner_id="chat-1", owner_type="chat", owner=None,
                comfyui_client=client,
                attachment_service=service,
            ),
            model=None, usage=None,
        )

    def _tool(self):
        return buildAsyncComfyUIToolset().tools["generate_image"].function

    def _mockClient(self, tmp: Path) -> mock.Mock:
        template_config = _writeTemplate(tmp)
        config = ComfyUIConfig(
            base_url="http://127.0.0.1:8188",
            templates={"mini": template_config},
            max_reference_images=2,
        )
        client = mock.Mock(spec=ComfyUIClient)
        client.config = config
        client.uploadImage.return_value = "claw_ref.png"
        client.submit.return_value = "pid-1"
        client.waitCompletion.return_value = {
            "outputs": {"9": {"images": [
                {"filename": "out_1.png", "subfolder": "", "type": "output"},
                {"filename": "out_2.png", "subfolder": "", "type": "output"},
            ]}},
            "status": {"status_str": "success"},
        }
        client.downloadImage.return_value = PNG_BYTES
        client.outputImages.return_value = [
            {"filename": "out_1.png", "subfolder": "", "type": "output"},
            {"filename": "out_2.png", "subfolder": "", "type": "output"},
        ]
        return client

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    async def test_full_generation_stores_and_returns_images(self) -> None:
        client = self._mockClient(Path(self._tmp.name))
        service = _FakeAttachmentService()
        result = await self._tool()(
            self._ctx(client, service),
            prompt="a lighthouse", negative_prompt="fog",
            steps=15, seed=7,
        )
        assert isinstance(result, ToolReturn)
        payload = json.loads(result.return_value)
        self.assertEqual(payload["template"], "mini")
        self.assertEqual(payload["seed"], 7)
        self.assertEqual(len(payload["images"]), 2)
        self.assertIn("attachment_id", payload["images"][0])
        self.assertIn("下一轮", payload["note"])  # corrected visibility wording
        self.assertIn("reply_shuiyuan", payload["note"])
        self.assertEqual(len(result.content), 2)
        assert isinstance(result.content[0], BinaryContent)
        self.assertEqual(result.content[0].media_type, "image/png")
        created = service.created[0]
        self.assertEqual(created["source"], SOURCE_DIFFUSION)
        self.assertTrue(created["filename"].endswith(".png"))
        # graph submitted to the server: prompt + sampler patched, txt2img switch
        graph = client.submit.call_args.args[0]
        self.assertEqual(graph["6"]["inputs"]["text"], "a lighthouse")
        self.assertEqual(graph["7"]["inputs"]["text"], "fog")
        self.assertEqual(graph["3"]["inputs"]["steps"], 15)
        self.assertIs(graph["11"]["inputs"]["switch"], True)
        self.assertEqual(
            client.downloadImage.call_args_list[0].args, ("out_1.png", "", "output")
        )

    async def test_reference_images_switch_to_edit_mode(self) -> None:
        client = self._mockClient(Path(self._tmp.name))
        service = _FakeAttachmentService()
        service.add("att-1", "photo.jpg", "image/jpeg")
        result = await self._tool()(
            self._ctx(client, service),
            prompt="make it night", reference_attachment_ids=["att-1"],
        )
        assert isinstance(result, ToolReturn)
        payload = json.loads(result.return_value)
        self.assertEqual(payload["reference_images"], 1)
        graph = client.submit.call_args.args[0]
        self.assertIs(graph["11"]["inputs"]["switch"], False)
        self.assertEqual(graph["10"]["inputs"]["images.image_1"], ["claw_ref_1", 0])
        self.assertEqual(graph["claw_ref_1"]["inputs"]["image"], "claw_ref.png")
        client.uploadImage.assert_called_once()
        self.assertEqual(client.uploadImage.call_args.args[2], "image/jpeg")

    async def test_unconfigured_client_fails(self) -> None:
        client = self._mockClient(Path(self._tmp.name))
        ctx = self._ctx(None, _FakeAttachmentService())
        with self.assertRaises(ToolFailed):
            await self._tool()(ctx, prompt="x")

    async def test_unknown_template_lists_available(self) -> None:
        client = self._mockClient(Path(self._tmp.name))
        with self.assertRaises(ToolFailed) as caught:
            await self._tool()(self._ctx(client, _FakeAttachmentService()), prompt="x", template="nope")
        self.assertIn("mini", str(caught.exception))

    async def test_non_image_reference_rejected(self) -> None:
        client = self._mockClient(Path(self._tmp.name))
        service = _FakeAttachmentService()
        service.add("att-doc", "notes.txt", "text/plain")
        with self.assertRaises(ToolFailed) as caught:
            await self._tool()(
                self._ctx(client, service), prompt="x",
                reference_attachment_ids=["att-doc"],
            )
        self.assertIn("att-doc", str(caught.exception))
        client.uploadImage.assert_not_called()

    async def test_reference_overflow_rejected_before_upload(self) -> None:
        client = self._mockClient(Path(self._tmp.name))
        service = _FakeAttachmentService()
        service.add("a1", "a.png", "image/png")
        service.add("a2", "b.png", "image/png")
        service.add("a3", "c.png", "image/png")
        with self.assertRaises(ToolFailed) as caught:
            await self._tool()(
                self._ctx(client, service), prompt="x",
                reference_attachment_ids=["a1", "a2", "a3"],  # config max is 2
            )
        self.assertIn("最多 2", str(caught.exception))
        client.uploadImage.assert_not_called()

    async def test_api_errors_surface_as_tool_failures(self) -> None:
        client = self._mockClient(Path(self._tmp.name))
        client.submit.side_effect = ComfyUIApiError("ComfyUI rejected the prompt: node 6 bad")
        with self.assertRaises(ToolFailed) as caught:
            await self._tool()(self._ctx(client, _FakeAttachmentService()), prompt="x")
        self.assertIn("node 6", str(caught.exception))

    async def test_truncation_honours_char_limit(self) -> None:
        client = self._mockClient(Path(self._tmp.name))
        service = _FakeAttachmentService()
        result = await self._tool()(self._ctx(client, service, limit=256), prompt="x")
        assert isinstance(result, ToolReturn)
        from agent.runtime.ToolResultPolicy import normalizeResult
        self.assertFalse(normalizeResult(result).return_value["truncated"])
        # the suffix carries the dropped-char count, so allow a few extra chars
        self.assertGreater(len(result.return_value), 256)

    async def test_generation_failure_surfaces_as_tool_failure(self) -> None:
        client = self._mockClient(Path(self._tmp.name))
        client.waitCompletion.side_effect = ComfyUIApiError(
            "ComfyUI execution failed: CUDA out of memory"
        )
        with self.assertRaises(ToolFailed) as caught:
            await self._tool()(self._ctx(client, _FakeAttachmentService()), prompt="x")
        self.assertIn("CUDA out of memory", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
