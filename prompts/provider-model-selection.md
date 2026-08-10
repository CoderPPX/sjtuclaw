# Provider、Model 与对话 Effort

## 目标

模型配置采用三层关系：

```text
Provider(name + protocol + base_url + api_key)
  -> Model Name(max_tokens + capabilities + reasoning transport)
    -> Chat / Session(provider_id + model_name + effort)
```

设计原则：

1. Model Name 同时是 Provider 内的唯一键和发送给上游 API 的模型名称。
2. 不再分别维护 display name、内部 model ID 和 upstream model ID。
3. `effort` 是 Chat/Session 状态，不是模型属性；不同对话可以并行选择不同 effort。
4. Provider/Model 配置只描述连接、能力和 effort 的传输方式，不保存 effort 列表或默认 effort。
5. 每次运行绑定不可变的 Provider、Model、effort 快照，运行过程中不能切换。

## 配置格式

`config/models.json` 使用 version 3：

```json
{
  "version": 3,
  "default": {
    "provider_id": "openai",
    "model_name": "gpt-5.2"
  },
  "providers": {
    "openai": {
      "name": "OpenAI",
      "protocol": "openai_chat",
      "base_url": "https://api.openai.com/v1",
      "api_key": "",
      "models": {
        "gpt-5.2": {
          "max_tokens": 32768,
          "capabilities": {
            "tools": true,
            "vision": true
          },
          "reasoning": {
            "wire_format": "reasoning_effort",
            "budgets": {}
          }
        }
      }
    }
  }
}
```

`default` 只选择 Provider 和 Model。新对话的默认 effort 为 `medium`，随后独立持久化到 Chat/Session：

```json
{
  "model_selection": {
    "provider_id": "openai",
    "model_name": "gpt-5.2",
    "effort": "high"
  }
}
```

可选 effort 固定为：

```text
low -> medium -> high -> xhigh
```

## Reasoning transport

模型的 `reasoning` 只描述如何把对话 effort 编码到上游请求：

| wire_format | 行为 |
|---|---|
| `none` | 不发送 reasoning 参数，但仍保留对话 effort |
| `reasoning_effort` | 发送 `reasoning_effort` |
| `openrouter_reasoning` | 发送 `reasoning: {effort}` |
| `anthropic_thinking` | 将 effort 映射到 `budget_tokens` |
| `enable_thinking` | 发送 `enable_thinking=true`，有预算时附带预算 |

`anthropic_thinking` 必须为四档 effort 配置正数 token budget。

## 兼容迁移

- v1 扁平模型配置会按连接归并为 Provider，并以旧 `model` 字段作为 Model Name。
- v2 配置会删除模型的 `name`、`model_id`、`reasoning.efforts` 和 `reasoning.default`。
- v2 的 upstream `model_id` 会成为 v3 Model Name。
- 已有 Chat/Session 的 `model_id` 会读取为 `model_name`；旧 `effort=none` 会迁移为 `medium`。
- Catalog 保留 v2 旧键到新 Model Name 的运行时别名，避免已有对话立刻失效。
- Settings 第一次保存后写回规范化的 v3 格式。

## Web UI

Settings → Providers：

- 每个模型只显示一个可编辑的 Model Name。
- 删除 Display name 和 Upstream model ID。
- 删除模型级 Efforts 和 Default effort。
- 保留 Max tokens、Reasoning format、Tools、Vision。
- Anthropic thinking 显示四档 budget 输入。

Composer：

- 左侧：Attach a file、附件预览、Permission。
- 右侧：`Model Name · effort`、Send/Abort。
- 点击模型按钮向上展开模型列表；面板底部提供四档 effort 滑动条。
- Chat/Session 初始界面也能预选模型和 effort，创建后随对话保存。
- 运行期间禁止修改模型或 effort。
- 不显示 Responding 文本；发送按钮本身切换为 Abort 状态。

## 测试方法

后端：

```bash
python -m pytest -q tests/test_model_catalog.py tests/test_model_selection_persistence.py tests/test_chat.py
```

覆盖：

1. v1/v2/v3 配置读取和规范化。
2. Model Name 同时用于选择与上游请求。
3. Chat/Session 独立持久化 effort。
4. 并发运行使用请求局部的模型与 effort。
5. 非 reasoning 模型忽略请求参数但保留对话 effort。
6. Anthropic budget、OpenAI/OpenRouter 参数映射。
7. Catalog API 不泄露 API key。

Web UI：

```bash
npm run test:webgui
npm run build:webgui
npm run check:webgui
```

手工检查：

1. Settings 中只有 Model Name，没有 display/upstream ID 和模型级 effort。
2. 重命名 Model Name 后默认模型引用同步更新。
3. 模型菜单向上展开，底部滑动条可选择四档 effort。
4. 切换 Chat/Session 后显示各自保存的 effort。
5. Composer 左右按钮分组、窄屏布局及深浅主题表现正常。
