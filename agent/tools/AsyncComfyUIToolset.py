"""ComfyUI image generation tool - the ``generate_image`` tool.

A plain tool over the external ComfyUI server, like web_search over search
providers: the runtime has no notion of "diffusion"; the LLM calls
``generate_image`` and gets generated images back as attachments plus
same-turn ``BinaryContent`` (the same contract as
``get_shuiyuan_user_avatar``). Graph structure comes from user-bound
templates (API-format JSON + binding manifest in config/comfyui.json), so
the tool never hardcodes a workflow.

Generation does not publish anything (unlike reply_shuiyuan), so it runs
without approval gating. The client is read from ``ctx.deps.comfyui_client``
so config can be hot-swapped without rebuilding the toolset.
"""

from __future__ import annotations

import asyncio
import json
import random
import re
import uuid
from pathlib import Path
from typing import Any

from pydantic_ai import BinaryContent, RunContext, ToolFailed, ToolReturn
from pydantic_ai.toolsets import FunctionToolset

from agent.attachments.Attachment import SOURCE_DIFFUSION
from agent.integrations.comfyui.ComfyUIClient import ComfyUIApiError, ComfyUIClient
from agent.integrations.comfyui.ComfyUITemplate import (
    ComfyUITemplateError,
    buildGraph,
    loadTemplate,
)
from agent.runtime.RunDeps import PydanticRunDeps

_KSEED_MAX = 2**64 - 1
_SAFE_SUFFIX_RE = re.compile(r"^\.[A-Za-z0-9]{1,8}$")


def _truncate(data: Any, max_chars: int | None = None) -> str:
    text = json.dumps(data, ensure_ascii=False, indent=2)
    return text if len(text) <= max_chars else text[:max_chars] + f"\n...[truncated, {len(text) - max_chars} chars]"


def _charLimit(ctx: RunContext[PydanticRunDeps]) -> int:
    limit = getattr(ctx.deps, "tool_result_char_limit", None)
    return int(limit) if limit and int(limit) > 0 else 8000


def _client(ctx: RunContext[PydanticRunDeps]) -> ComfyUIClient:
    client = ctx.deps.comfyui_client
    if client is None:
        raise ToolFailed(
            "ComfyUI 未配置；请在 config/comfyui.json 填入 base_url 与 templates"
        )
    return client


def _sniff_mime(content: bytes) -> str:
    if content[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if content[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if content[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    return "application/octet-stream"


def _safe_suffix(filename: str, mime_type: str) -> str:
    suffix = Path(str(filename or "")).suffix
    if _SAFE_SUFFIX_RE.match(suffix):
        return suffix
    return {
        "image/png": ".png", "image/jpeg": ".jpg",
        "image/gif": ".gif", "image/webp": ".webp",
    }.get(mime_type, ".png")


def _service(ctx: RunContext[PydanticRunDeps]) -> Any:
    service = ctx.deps.attachment_service
    if service is None:
        raise ToolFailed("附件服务不可用，无法存取参考图或保存生成结果")
    return service


def buildAsyncComfyUIToolset() -> FunctionToolset:
    """Build the generate_image toolset (one tool; templates from config)."""
    toolset = FunctionToolset(id="comfyui-async")

    @toolset.tool
    async def generate_image(
        ctx: RunContext[PydanticRunDeps],
        prompt: str,
        negative_prompt: str | None = None,
        template: str | None = None,
        reference_attachment_ids: list[str] | None = None,
        width: int | None = None,
        height: int | None = None,
        batch_size: int | None = None,
        steps: int | None = None,
        cfg: float | None = None,
        denoise: float | None = None,
        seed: int | None = None,
        sampler_name: str | None = None,
        scheduler: str | None = None,
        ref_resolution: int | None = None,
    ) -> ToolReturn:
        """Generate images with the configured ComfyUI workflow templates. 用外部 ComfyUI 服务生成图片并直接返回图像本身；支持参考图（image-to-image/编辑）、negative prompt 与采样参数。宽高尽量取 256 的倍数（512/768/1024…），对生成模型更友好。模板可能通过 fixed 钉死部分采样参数（此时模型传入的同名参数会被忽略）；参考图经 conditioning 生效，编辑类模板通常要求 denoise 保持 1.0。生成结果会存入附件库，可用 attachment_id 引用（例如 reply_shuiyuan 携带发帖）。

        Args:
            prompt: What to generate or how to edit the reference images.
            negative_prompt: What to avoid. Omit to keep the template default.
                (Ineffective when the template pins cfg to 1.0.)
            template: Template name from config/comfyui.json; omit for the default.
            reference_attachment_ids: Attachment ids of input images (2-5 typical).
                When provided, edit/img2img mode is used and output size follows the
                first reference; width/height may then be ignored by the template.
                References work through conditioning - keep denoise at 1.0.
            width: Output width in pixels (txt2img only; prefer multiples of 256
                such as 512/768/1024 - generation-friendly; must be a multiple
                of 8, >= 16).
            height: Output height in pixels (txt2img only; prefer multiples of
                256 such as 512/768/1024; must be a multiple of 8, >= 16).
            batch_size: How many images to generate in one run (template may cap).
            steps: Sampling steps. Omit to keep the template default.
            cfg: Classifier-free guidance scale. Omit to keep the template default.
                Note: cfg=1.0 disables the negative prompt entirely.
            denoise: Leave at the template default unless the template documents
                otherwise. Edit-style templates (Qwen-Image-Edit) require 1.0 -
                lower values partially preserve the init latent and corrupt
                sampling. Templates may pin this value.
            seed: Reproducibility seed; omit or negative for random.
            sampler_name: e.g. euler. Omit to keep the template default.
            scheduler: e.g. simple/normal/karras. Omit to keep the template default.
            ref_resolution: Resize bound for reference images (0 keeps their size).
        """
        client = _client(ctx)
        config = client.config
        template_config = config.template(template)
        if template_config is None:
            raise ToolFailed(
                f"未找到 ComfyUI 模板 {template!r}；可用模板: {sorted(config.templates)}"
            )
        try:
            loaded = loadTemplate(template_config)
        except ComfyUITemplateError as error:
            raise ToolFailed(str(error)) from error

        service = _service(ctx)
        owner_id = ctx.deps.owner_id
        reference_filenames: list[str] = []
        reference_ids = [str(x).strip() for x in (reference_attachment_ids or []) if str(x).strip()]
        if len(reference_ids) > config.max_reference_images:
            raise ToolFailed(
                f"参考图最多 {config.max_reference_images} 张（收到 {len(reference_ids)} 张）"
            )
        for attachment_id in reference_ids:
            try:
                attachment = await asyncio.to_thread(service.get, owner_id, attachment_id)
            except Exception as error:
                raise ToolFailed(f"参考图附件 {attachment_id} 不存在: {error}") from error
            mime_type = str(getattr(attachment, "mime_type", ""))
            if not mime_type.startswith("image/"):
                raise ToolFailed(f"附件 {attachment_id} 不是图片（{mime_type or '未知类型'}）")
            content = await asyncio.to_thread(service.loadContent, owner_id, attachment_id)
            upload_name = f"claw_{attachment_id}{_safe_suffix(attachment.filename, mime_type)}"
            reference_filenames.append(
                await asyncio.to_thread(client.uploadImage, content, upload_name, mime_type)
            )

        actual_seed = int(seed) if seed is not None and int(seed) >= 0 else random.randrange(_KSEED_MAX + 1)
        try:
            graph = buildGraph(
                loaded,
                prompt=prompt,
                negative_prompt=negative_prompt,
                reference_filenames=reference_filenames,
                steps=steps, cfg=cfg, seed=actual_seed,
                sampler_name=sampler_name, scheduler=scheduler, denoise=denoise,
                width=width, height=height, batch_size=batch_size,
                ref_resolution=ref_resolution,
            )
            client_id, prompt_id = str(uuid.uuid4()), str(uuid.uuid4())
            await asyncio.to_thread(client.submit, graph, client_id, prompt_id)
            entry = await asyncio.to_thread(client.waitCompletion, prompt_id)
            output_node = loaded.config.bindings["output"]["node"]
            produced = client.outputImages(entry, output_node)
            if not produced:
                raise ToolFailed(
                    "ComfyUI 执行完成但没有产出图片；请检查模板的 output 绑定"
                )
        except ComfyUIApiError as error:
            raise ToolFailed(str(error)) from error
        except ComfyUITemplateError as error:
            raise ToolFailed(str(error)) from error

        stored: list[dict[str, Any]] = []
        binary_content: list[BinaryContent] = []
        for index, image in enumerate(produced, start=1):
            data = await asyncio.to_thread(
                client.downloadImage,
                str(image.get("filename", "")),
                str(image.get("subfolder") or ""),
                str(image.get("type") or "output"),
            )
            mime_type = _sniff_mime(data)
            if mime_type == "application/octet-stream":
                mime_type = "image/png"
            filename = f"comfyui_{prompt_id[:8]}_{index}{_safe_suffix(image.get('filename', ''), mime_type)}"
            attachment = await asyncio.to_thread(
                service.createAttachment,
                session_id=owner_id,
                content=data,
                filename=filename,
                mime_type=mime_type,
                source=SOURCE_DIFFUSION,
                original_path=None,
            )
            stored.append({
                "attachment_id": attachment.attachment_id,
                "filename": filename,
                "mime_type": mime_type,
                "size": len(data),
            })
            binary_content.append(BinaryContent(data=data, media_type=mime_type))

        return ToolReturn(
            return_value=_truncate({
                "template": template_config.name,
                "images": stored,
                "seed": actual_seed,
                "reference_images": len(reference_filenames),
                "note": "图片已存入附件库并随本结果直接注入：你现在就能看到图片；"
                        "下一轮用户发言时仍会重新注入一次，之后仅保留引用。"
                        "跨轮引用用 attachment_id（如 reply_shuiyuan 发帖携带）。",
            }, _charLimit(ctx)),
            content=binary_content,
            # ``return_value`` is char-truncated for the model, so the runner reads
            # the image list from metadata instead: it never reaches the model and
            # is persisted inside the tool-return part, which is what lets the GUI
            # re-render the card when the conversation is reloaded.
            metadata={"images": stored},
        )

    return toolset
