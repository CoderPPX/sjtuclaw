# SJTUClaw 多模态输入与 PDF 解析方案

## 1. 目标与结论

SJTUClaw 需要同时处理两类输入：

1. 用户在对话中上传的 JPEG、PNG、GIF、WebP 图片。
2. 文本型、扫描型或排版复杂的 PDF、DOCX、XLSX 等研究资料。

推荐方案不是把所有文件原样塞给聊天接口，而是分两条路径：

- 图片：绑定到对应的 `UserMessage`，在发起请求时编码为供应商原生多模态 block。
- PDF：先检查文本层；普通 PDF 本地提取，扫描版或复杂版逐页渲染为 PNG，再调用视觉模型转换为保真 Markdown。

火山引擎的 PDF 智能解析也采用“PDF 页面渲染 + 视觉模型解析 + Markdown 输出”的思路。模型具备视觉能力，不等于当前聊天兼容接口可以直接接收任意 PDF 二进制。

finance 分支的参考实现提交：`b3774a7 fix(multimodal): pass images and stream PDF OCR`。

## 2. 图片输入链路

```text
Web/CLI 上传
    -> AttachmentStore 保存原始字节
    -> AttachmentIndex 保存 MIME、文件名、来源等元数据
    -> AgentRuntime 将 attachment_id 绑定到当前 UserMessage
    -> ContextBuilder 在构建请求时临时加载图片字节
    -> ProviderAdapter 转成供应商原生图片 block
    -> 多模态模型
```

### 2.1 消息模型

`UserMessage` 应包含两类字段：

- `attachment_ids`：持久化到 session JSON，用来恢复图片与用户轮次的对应关系。
- `images`：仅在构建 LLM 请求时存在的临时载荷，包含 MIME 和 bytes。

不要把图片 bytes 或 base64 写入 session JSON。这样可以避免：

- 会话文件急剧膨胀；
- 每次保存历史都重复编码大文件；
- API 响应和会话列表意外泄露图片内容；
- 原始文件与消息副本产生一致性问题。

### 2.2 Anthropic 兼容协议

用户消息应转换为：

```json
{
  "role": "user",
  "content": [
    {
      "type": "image",
      "source": {
        "type": "base64",
        "media_type": "image/webp",
        "data": "..."
      }
    },
    {
      "type": "text",
      "text": "请描述这张图片"
    }
  ]
}
```

### 2.3 OpenAI 兼容协议

用户消息应转换为：

```json
{
  "role": "user",
  "content": [
    {
      "type": "text",
      "text": "请描述这张图片"
    },
    {
      "type": "image_url",
      "image_url": {
        "url": "data:image/webp;base64,..."
      }
    }
  ]
}
```

协议格式必须由 Provider Adapter 负责，Agent Runtime 不应依赖具体供应商。

## 3. PDF 与复杂文档链路

```text
PDF
  -> 抽样检查文本层
      -> 文本质量足够：pdfplumber 提取文本和表格
      -> 空白、乱码、扫描件或复杂多栏：进入多模态路径
          -> pypdfium2 逐页渲染 PNG
          -> 视觉模型逐页转换 Markdown
          -> 保留页码、表格、单位、脚注和图注
          -> 合并为 ParsedDocument
```

### 3.1 自动路由建议

`auto` 模式抽样检查前 3 页，可综合以下指标：

- 页面有效字符数过少；
- 半数以上页面近似空白；
- 控制字符或替换字符比例过高；
- 明显的复杂多栏布局；
- 本地文本提取异常。

普通文本 PDF 应优先本地解析，原因是速度快、成本低、结果稳定。扫描版和复杂排版再进入视觉 OCR，避免每份 PDF 都产生昂贵的逐页模型调用。

### 3.2 页面渲染

- 使用 `pypdfium2`，推荐初始 `scale=2.0`。
- 每页渲染为 PNG 后再发送给视觉模型。
- 设置 `max_pages`，对截断给出明确 warning。
- 单页失败不应丢弃整份文档；记录 warning，继续处理后续页。
- 如果所有页面都失败，再返回整体解析错误。

### 3.3 OCR Prompt

视觉模型的任务应是“忠实转换”，不是总结。Prompt 至少约束：

- 保留标题层级、段落、列表、脚注和图注；
- 可辨识表格转换为 Markdown 表格；
- 保留币种、单位、正负号、小数位和百分号；
- 不翻译、不推断、不补写缺失内容；
- 不确定字符标记为 `[unclear]`；
- 只返回页面 Markdown。

对研报和财报，数值忠实度比语言流畅度更重要。

## 4. 已遇到的关键问题

### 4.1 只传了附件元数据，没有传图片

旧链路只向模型提供文件名、MIME、大小和 attachment ID，并提示调用 `read_attachment`。但 `read_attachment` 对二进制文件只能返回元数据，模型始终看不到像素。

修复：图片必须成为用户消息中的原生多模态 block；附件 manifest 只用于告知文件存在，不能替代图像输入。

### 4.2 `BaseMessage.content` 只有字符串

仅支持字符串的内部消息协议无法表达图片。直接在 Adapter 中查询附件存储又会破坏分层。

修复：为 `UserMessage` 增加持久化的 `attachment_ids` 和临时的 `ImageContent`；由 `ContextBuilder` 负责 hydration，由 Adapter 负责协议序列化。

### 4.3 历史会话已经把图片标记为 presented

旧版本虽然没有发送图片，却已经把附件 ID 写入 `presented_attachment_ids`。升级后如果只处理“新附件”，历史图片仍不会进入模型。

修复：扫描尚未绑定到任何 `UserMessage` 的图片 ID，将其一次性绑定到下一条用户消息。绑定关系持久化后不再重复迁移。

### 4.4 扫描 PDF 不是文本 PDF

`pdfplumber.extract_text()` 对纯图片 PDF 通常返回空字符串。继续重试本地文本提取不会产生 OCR 结果。

修复：自动识别低质量文本层，逐页渲染后交给视觉模型。无需用一个传统 `DocumentParser` 覆盖所有场景，应保留“本地解析 + 多模态 fallback”的混合架构。

### 4.5 `max_tokens` 被误认为上下文大小

`max_tokens` 是单次最大输出量，不是模型上下文窗口。当前 Doubao 配置为 `65536`，代表允许非常长的回答。

Anthropic Python SDK 会根据潜在生成时长检查非流式请求。`visionMarkdown()` 原先调用 `messages.create()`，在真正上传 PDF 页面前就收到：

```text
Streaming is required for operations that may take longer than 10 minutes.
```

修复：Anthropic 多模态 OCR 使用 `messages.stream()`，消费 `text_stream` 后再向 `DocumentParser` 返回完整 Markdown。不要仅为绕过 SDK 检查而盲目降低模型的通用输出上限；如果需要限制 OCR 输出，应单独设计 `vision_max_tokens`。

### 4.6 Streaming 仍要返回完整页面结果

上层 PDF 解析器需要一个完整字符串，而不是 SSE 事件。

修复：流式只属于 LLMClient 内部传输策略。`visionMarkdown()` 聚合文本增量，保持原有同步返回值和调用接口不变。

### 4.7 不要混用不同 API 产品族

火山方舟在线推理和 Coding Plan 可能使用不同 base URL、模型标识和兼容协议。常见错误是把在线推理的 endpoint ID、`/api/v3` 地址与 Coding Plan 模型别名、`/api/coding` 地址交叉组合。

配置必须作为一个整体验证：

- provider type；
- base URL；
- model name/endpoint ID；
- API key 所属产品；
- 该接口是否支持图片和 streaming。

### 4.8 工具调用之后仍需保留图片

Agent 可能先看图，再调用工具，然后再次请求模型。如果图片只附加在第一次 HTTP 请求而没有绑定到消息，后续循环会失去视觉上下文。

修复：图片 ID 绑定到用户轮次；每次构建该轮上下文时重新从 AttachmentStore 临时 hydration。

### 4.9 MIME、大小和格式边界

首批明确支持 JPEG、PNG、GIF、WebP。不要仅凭扩展名把 SVG、PDF 或任意二进制伪装成图片 block。

建议在进入 Adapter 前检查：

- MIME 是否允许；
- bytes 是否存在；
- 文件大小是否超过供应商限制；
- MIME 与实际文件签名是否明显冲突；
- 多图总大小和页面数量是否受控。

### 4.10 外部数据传输

本地渲染不产生外部传输，但视觉 OCR 会把页面图片发送给配置的模型供应商。UI、日志和文档应明确区分“本地文本解析”和“云端多模态解析”，便于部署方按数据要求选择模式。

## 5. 模块职责

| 模块 | 职责 |
| --- | --- |
| `AttachmentStore` | 保存原始附件 bytes |
| `AttachmentIndex` | 保存附件元数据和来源 |
| `UserMessage` | 持久化附件与用户轮次的关系 |
| `ContextBuilder` | 临时加载图片，构造供应商无关的多模态消息 |
| `AnthropicAdapter` | 生成 `image/source/base64` block |
| `OpenAIAdapter` | 生成 `image_url` data URL block |
| `DocumentParser` | 文档类型判断、本地解析、PDF 自动路由和结果合并 |
| `LLMMultimodalDocumentBackend` | 页面 OCR Prompt 与视觉客户端桥接 |
| `LLMClient` | 供应商 SDK 调用、streaming 和错误归一化 |

## 6. 测试清单

实现或修改多模态链路后至少验证：

1. `attachment_ids` 会持久化，图片 bytes/base64 不会写入 session JSON。
2. Anthropic Adapter 生成合法 image block，并能还原原 bytes。
3. OpenAI Adapter 生成合法 data URL，并能还原原 bytes。
4. 新上传图片绑定到当前用户轮次。
5. 历史未绑定图片会迁移一次且不会重复。
6. 工具循环再次 build 时图片仍存在。
7. 文本 PDF 使用本地解析。
8. 空白或扫描 PDF 自动进入多模态路径。
9. PDF 每页均被渲染并携带正确页码。
10. 单页 OCR 失败只产生 warning，其他页仍保留。
11. 所有页面失败时返回可诊断错误。
12. Anthropic `max_tokens=65536` 时 OCR 走 streaming，不再触发十分钟限制。
13. WebServer 重启后真实 session 可以复现完整链路。

真实在线验收应记录模型名、协议类型、页面数、输出是否非空和错误类别，但不要打印 API key 或完整 base64。

## 7. 后续增强

- 为 OCR 单独配置 `vision_max_tokens`、并发数、超时和重试策略。
- 对长 PDF 增加页面并发和速率限制，同时保持结果按页排序。
- 缓存按 PDF 哈希和解析参数生成的页面 Markdown，避免重复计费。
- 增加图片压缩或自适应分辨率，平衡小字识别与请求体积。
- 对表格和公式增加二次校验，保留页面级证据引用。
- 可选接入火山引擎 PDF 智能解析/LAS Skill，但应作为独立 backend，不替换本地快速路径。
- 在 UI 中显示解析方式、进度、失败页和是否发生云端传输。

## 8. 参考资料

- 火山引擎：Doubao Seed 2.0 多模态能力

  <https://developer.volcengine.com/articles/7610285824933445675>

- 火山引擎：PDF 文档解析（豆包）

  <https://www.volcengine.com/docs/6492/2192001?lang=en>

- 火山引擎：PDF 智能解析 Skill

  <https://www.volcengine.com/docs/6492/2301414>

- Anthropic Python SDK streaming 实现

  <https://github.com/anthropics/anthropic-sdk-python/blob/main/src/anthropic/lib/streaming/_messages.py>
