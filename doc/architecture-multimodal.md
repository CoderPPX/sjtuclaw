# 多模态接入架构（master 分支）

> 在已完成的 SJTUClaw Runtime 上新增多模态能力：图片输入、PDF 解析与分页预览、模型生成图片。分三期（M1/M2/M3）实现，全部复用现有 `ToolRegistry` / `SkillRegistry` / `AgentRuntime._runLoop` / `AttachmentStore`，不重写 Runtime。方案见 `plans/multimodal-master.md`，需求来源 `prompts/multimodal.md`。

## 模块布局

新增包 `agent/documents/`（领域中立，不绑金融）：
- `DocumentConfig.py` - 解析/预览/视觉/图片配置（`config/documents.json`）
- `DocumentParser.py` - PDF/DOCX/XLSX/文本解析 + PDF 自动路由
- `MultimodalDocumentBackend.py` - 视觉 OCR 后端（Protocol + LLM 实现）
- `DocumentPreviewService.py` - 分页预览缓存服务

新增 `agent/attachments/ImageValidator.py`、`gateway/PreviewRouter.py`。

改动既有模块：`agent/runtime/Messages.py`、`agent/runtime/ChatResponse.py`、`agent/runtime/StreamEvents.py`、`agent/runtime/AgentRuntime.py`、`agent/context/ContextBuilder.py`、`agent/providers/{Anthropic,OpenAI}Adapter.py`、`agent/providers/LLMClient.py`、`agent/attachments/Attachment.py`、`gateway/GatewayServer.py`、`app/runtime/__init__.py`、`app/webgui/app.jsx`。

## M1：图片输入链路

```
Web 上传图片 -> AttachmentStore 存字节 + AttachmentIndex 存元数据
  -> AgentRuntime._prepare：把未绑定到任何 UserMessage 的图片附件绑到当前 UserMessage.attachment_ids
  -> ContextBuilder.build：按 attachment_ids 临时 hydration 图片字节到 UserMessage.images（ImageValidator 校验 MIME/大小/magic-byte）
  -> AnthropicAdapter / OpenAIAdapter：images -> 供应商原生图片 block
  -> 多模态模型
```

关键设计：
- `UserMessage.attachment_ids`（持久化到 session JSON）记录图片与用户轮次的绑定；`images: list[ImageContent]`（mime+bytes）**只在构建请求时临时存在，绝不写入 session JSON**（避免会话膨胀、base64 泄漏、重复编码）。
- 绑定关系持久化后不再重复迁移（`_unboundImageAttachmentIds` 扫描已有 UserMessage 的 attachment_ids，只绑未绑的图片）。工具循环再次 build 时由 ContextBuilder 重新 hydration，模型不丢视觉上下文。
- 协议序列化由 Adapter 负责：Anthropic `{type:image, source:{type:base64, media_type, data}}`，OpenAI `{type:image_url, image_url:{url:"data:<mime>;base64,..."}}`。Runtime 不依赖具体供应商。
- MIME 白名单（jpeg/png/gif/webp）+ 大小上限 + magic-byte 校验，防止 SVG/PDF/任意二进制伪装成图片 block。

## M2：PDF 解析与分页预览

```
PDF -> DocumentParser._parsePdf
  -> 按 config.parse.method 路由（local / multimodal / auto）
     -> auto：抽样前 3 页文本层质量（空白率/有效字符/乱码率/多栏）判定
        -> 质量好：pdfplumber 本地提取文本+表格
        -> 扫描件/复杂版：pypdfium2 逐页渲染 PNG -> MultimodalDocumentBackend.convertPage -> 视觉模型 OCR-to-Markdown
  -> ParsedDocument（text/pages/tables/warnings）
```

- `LLMClient.visionMarkdown(image, prompt, mime, max_tokens)`：Anthropic 走 `messages.stream()` 聚合 `text_stream`（避开 SDK 对非流式请求的 10 分钟检查），OpenAI 兼容走 `image_url` data URL。返回完整 Markdown，流式只作内部传输策略，调用接口保持同步。
- OCR Prompt 约束「忠实转换」：保留标题/段落/表格/脚注/单位/小数位，不总结不推断，不确定字符标 `[unclear]`。
- 单页 OCR 失败只记 warning，继续其它页；全部失败才整体报错。`max_pages` 截断给 warning。
- `DocumentPreviewService` 在后台有界 executor 里解析，按 `sha256(content)+config_fingerprint` 去重缓存 manifest/pages/tables 到 `data/document_previews/`。返回小 manifest + 按页 payload。
- `PreviewRouter` 暴露 `GET /attachments/{id}/preview`（manifest）、`POST /preview/prepare`、`GET /preview/pages/{n}`、`GET /preview/tables/{n}`，与 AttachmentRouter 同前缀 `/attachments` 但路径不冲突。
- 前端 `ParsedPreview`：拉 manifest -> 若 pending 调 prepare -> 轮询到 ready -> 分页渲染 Markdown（marked）+ warnings；`PreviewModal` 对 PDF 提供「原文件(iframe)/解析」页签。

## M3：模型生成图片

```
模型响应含生成图片（OpenAI 兼容 message.images: [{b64_json|url, mime_type}]）
  -> OpenAIAdapter.parseResponse._extractImages -> list[GeneratedImage]
  -> ChatResponse.images
  -> AgentRuntime._persistGeneratedImages：每张图经 AttachmentIndex.createAttachment(source="model_generated") 存为会话附件 + 发 ImageEvent
  -> 前端 SSE 收 "image" 事件 -> Step 内联 <img> + 入附件列表（可点预览）
```

- `GeneratedImage(mime_type, data|url)`；`ChatResponse.images`；`StreamDelta.type="image"`（流式钩子，非流式 parseResponse 为主路径）。
- 仅 b64 字节图持久化为附件（可下载/复用/再预览）；URL-only 图由 M1 的 Markdown 图片渲染处理，不重复存。
- `Attachment.SOURCE_MODEL_GENERATED` 加入 SOURCES，使生成图成为合法来源。
- Anthropic 协议下 Claude 不产生图片，parseResponse 不提取（images 默认空）。
- **依赖模型**：`message.images` 字段是部分图像生成模型的自定义返回；若目标模型（豆包等）字段不同，`_extractImages` 需按实际字段微调。模型回复 `![](url)` 的 Markdown 图片由 M1 直接渲染，是更常见的路径。

## 配置

`config/documents.json`（gitignore，模板 `documents.example.json`）：
```json
{
  "parse": {"method": "auto", "max_pages": 200, "max_chars": 200000, "max_table_rows": 200},
  "vision": {"max_tokens": 65536, "scale": 2.0},
  "preview": {"cache_dir": "data/document_previews", "max_workers": 2},
  "image": {"max_bytes": 8388608, "allowed_mime": ["image/jpeg","image/png","image/gif","image/webp"]}
}
```
`loadDocumentConfig()` 缺失/非法抛 `DocumentConfigError`。`buildRuntime` 加载后 `cb.setImageConfig(doc_config.image)`，并构造 `LLMMultimodalDocumentBackend` + `DocumentParser` + `DocumentPreviewService`。

## 复用与边界

- 三入口（CLI/WebGUI/Scheduler）自动获得多模态能力，不绕底层。
- 图片 bytes 不进 session JSON；OCR 会把页面图发云端模型，UI/日志区分「本地解析」vs「云端多模态」。
- 预览缓存按内容 digest 隔离，不按 session（同一文件跨 session 复用缓存）；附件本身按 session 隔离。
