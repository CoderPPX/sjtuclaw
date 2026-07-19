# 多模态 API 参考（master 分支）

M1/M2/M3 多模态能力的公开接口。签名按 Qt 风格（PascalCase 类 / camelCase 方法）。

## 消息模型 - `agent/runtime/Messages.py`

```python
@dataclass
class ImageContent:
    mime_type: str
    data: bytes           # 原始图片字节；永不持久化到 session JSON

class UserMessage(BaseMessage):
    def __init__(self, content: str = "",
                 attachment_ids: list[str] | None = None,
                 images: list[ImageContent] | None = None,
                 timestamp: datetime | None = None) -> None
    @property
    def attachment_ids(self) -> list[str]          # 持久化：绑定的图片附件 id
    @property
    def images(self) -> list[ImageContent]          # 临时：请求时 hydration
    def setImages(self, images: list[ImageContent]) -> None
    def toDict(self) -> dict                         # 含 attachment_ids，不含 images/bytes
    @classmethod
    def fromDict(cls, data: dict) -> UserMessage     # 恢复 attachment_ids，images=[]
```

## 响应与流 - `agent/runtime/ChatResponse.py`

```python
@dataclass
class GeneratedImage:
    mime_type: str = "image/png"
    data: bytes | None = None
    url: str | None = None

@dataclass
class ChatResponse:
    assistant_message: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str = "end_turn"
    images: list[GeneratedImage] = field(default_factory=list)

@dataclass
class StreamDelta:
    type: str   # "text" | "tool_call" | "image" | "done"
    text: str = ""
    tool_call_id: str = ""; tool_name: str = ""; arguments: dict = ...
    stop_reason: str = "end_turn"
    image: GeneratedImage | None = None
```

## 事件 - `agent/runtime/StreamEvents.py`

```python
@dataclass
class ImageEvent:
    attachment_id: str
    filename: str
    mime_type: str
# 加入 RuntimeEvent 联合；SSE 序列化为 {"type":"image", attachment_id, filename, mime_type}
```

## 附件来源 - `agent/attachments/Attachment.py`

```python
SOURCE_MODEL_GENERATED = "model_generated"   # 新增，加入 SOURCES
```

## 图片校验 - `agent/attachments/ImageValidator.py`

```python
class ImageValidationError(Exception): ...
def isImageMime(mime_type: str, config: ImageConfig) -> bool
def validateImage(data: bytes, mime_type: str, config: ImageConfig) -> None
    # 校验 MIME 白名单、大小上限、magic-byte 与 MIME 一致；违例抛 ImageValidationError
```

## 配置 - `agent/documents/DocumentConfig.py`

```python
@dataclass class ImageConfig:   max_bytes: int; allowed_mime: tuple[str,...]
@dataclass class ParseConfig:   method: str="auto"; max_pages; max_chars; max_table_rows
@dataclass class VisionConfig:  max_tokens: int=65536; scale: float=2.0
@dataclass class PreviewConfig: cache_dir: str; max_workers: int
@dataclass class DocumentConfig: parse; vision; preview; image
class DocumentConfigError(Exception)
def loadDocumentConfig() -> DocumentConfig   # 读 config/documents.json，缺失/非法抛错
```

## 文档解析 - `agent/documents/DocumentParser.py`

```python
class DocumentParseError(Exception)
@dataclass(frozen=True)
class ParsedDocument:
    text: str; pages: list[str]; tables: list[list[list[str]]]
    source: str; page_count: int; parser: str="local"; warnings: list[str]
class DocumentParser:
    def __init__(self, config: ParseConfig,
                 multimodal_backend: MultimodalDocumentBackend | None = None) -> None
    def parseAttachment(self, content: bytes, mime_type: str, filename: str) -> ParsedDocument
    def parseWorkspaceFile(self, path: Path) -> ParsedDocument
```

## 多模态 OCR 后端 - `agent/documents/MultimodalDocumentBackend.py`

```python
class MultimodalDocumentBackend(Protocol):
    def convertPage(self, image: bytes, page: int, source: str) -> str
class LLMMultimodalDocumentBackend:
    def __init__(self, client: LLMClient, max_tokens: int | None = None) -> None
    def convertPage(self, image: bytes, page: int, source: str) -> str
```

## LLM 客户端 - `agent/providers/LLMClient.py`

```python
class LLMClient:
    def visionMarkdown(self, image: bytes, prompt: str, mime: str,
                       max_tokens: int | None = None) -> str
        # Anthropic: messages.stream() 聚合 text_stream（避 10 分钟限制）
        # OpenAI: image_url data URL。返回完整 Markdown
```

## 预览服务 - `agent/documents/DocumentPreviewService.py`

```python
class DocumentPreviewError(Exception)              # 基类
class DocumentPreviewNotFoundError(DocumentPreviewError)
class DocumentPreviewNotReadyError(DocumentPreviewError)
class DocumentPreviewUnsupportedError(DocumentPreviewError)
class DocumentPreviewLocatorError(DocumentPreviewError)
class DocumentPreviewService:
    def __init__(self, attachment_index: AttachmentService, parser: DocumentParser,
                 parse_config: ParseConfig, cache_dir: Path = Path("data/document_previews"),
                 max_workers: int = 2) -> None
    def getManifest(self, session_id: str, attachment_id: str) -> dict
    def prepare(self, session_id: str, attachment_id: str, force: bool = False) -> dict
    def getPage(self, session_id: str, attachment_id: str, page: int) -> dict
    def getTable(self, session_id: str, attachment_id: str, table_index: int) -> dict
    def waitForPreview(self, session_id: str, attachment_id: str, timeout: float = 10.0) -> dict
```

## 预览路由 - `gateway/PreviewRouter.py`

前缀 `/attachments`（与 AttachmentRouter 同前缀，路径不冲突）：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/{attachment_id}/preview?session_id=` | manifest（status/page_count/table_count/views/warnings） |
| POST | `/{attachment_id}/preview/prepare?session_id=` | 触发后台解析（body `{force:bool}`） |
| GET | `/{attachment_id}/preview/pages/{page}?session_id=` | 该页 Markdown + locator |
| GET | `/{attachment_id}/preview/tables/{table_index}?session_id=` | 表格 rows |

错误码：404 未找到 / 409 未就绪 / 415 不支持 / 422 页码越界 / 500 其它。

## Runtime 扩展点 - `agent/runtime/AgentRuntime.py` / `agent/context/ContextBuilder.py`

```python
class AgentRuntime:
    def _unboundImageAttachmentIds(self, session) -> list[str]   # 未绑图片附件
    def _persistGeneratedImages(self, session_id, images: list[GeneratedImage], on_event) -> None
class ContextBuilder:
    def attachmentService(self) -> AttachmentService | None
    def setImageConfig(self, config: ImageConfig) -> None
    def _hydrateImages(self, messages: list[BaseMessage], session_id: str) -> None
```

## Adapter 扩展 - `agent/providers/{Anthropic,OpenAI}Adapter.py`

- `AnthropicAdapter.buildRequest`：UserMessage 有 images 时 -> `[{type:image, source:{type:base64, media_type, data}}, {type:text, text}]`。
- `OpenAIAdapter.buildRequest`：UserMessage 有 images 时 -> `[{type:text,text}, {type:image_url, image_url:{url:"data:..."}}]`。
- `OpenAIAdapter.parseResponse`：提取 `message.images`（b64_json/url）-> `ChatResponse.images`。模块级 `_extractImages(raw) -> list[GeneratedImage]`、`_imgField(img, name)`。
