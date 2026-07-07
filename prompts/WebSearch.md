# Task：实现 Web Search Tool

## 背景

SJTUClaw 已完成 Step0~Step9。目前 Runtime 已支持 Agent Loop、Tool Registry、Tool Calling、Workspace、Approval、Memory、Session、Provider。现在需要增加 **Web Search Tool**。**注意：Web Search 是普通 Tool，不是 Runtime 的特殊能力。**Runtime 不需要知道什么是 Web Search，LLM 只能通过 Tool Calling 使用网络搜索。

---

# 总体架构

整个流程：User → Agent Loop → LLM → Tool Call → WebSearchTool → Search Provider → Search Result → Observation → LLM → Final Answer。整个 Runtime 不允许因为 Web Search 增加任何特殊逻辑。

---

# 目录结构

在 Tool 目录新增：
```
app/tools/web_search/
    __init__.py
    tool.py
    provider.py
    parser.py
    models.py
```
Provider 建议独立：
```
app/providers/search/
    base.py
    tavily.py
    factory.py
```
允许根据需要增加文件，不要修改已有 Tool。

---

# Tool

新增 Tool `web_search`。要求：Tool Name 为 web_search，描述为 "Search the Internet for recent or external information."。参数包含 query、max_results（可选）、time_range（可选）、language（可选）。例如 `{"query":"latest llama.cpp release","max_results":5}`。Tool 必须注册到已有 Tool Registry，不要修改 Agent Loop。

---

# Search Provider

不要直接在 Tool 中发送 HTTP 请求，必须抽象 Search Provider。架构：WebSearchTool → SearchProvider → Concrete Provider → HTTP Client。定义统一接口 `class SearchProvider: async def search(...)`。以后允许 Tavily、Brave Search、Serper、Bing 自由切换。

---

# 默认 Provider

默认实现 Tavily。Provider 必须支持 API Key、Timeout、Base URL、Max Results，不要写死，全部从配置读取。

---

# 配置

新增 `config/search.example.json`。例如：
```json
{
    "provider":"tavily",
    "base_url":"https://api.tavily.com",
    "api_key":"",
    "timeout":15,
    "max_results":5
}
```
不要提交真实 API Key。

---

# Search Result

不要直接把 Provider 返回 JSON 发送给 LLM，必须转换为统一 Observation。格式建议：
```
Search Results
================================
[1] Title  URL  Summary
----------------------------
[2] Title  URL  Summary
...
```
Observation 应易于 LLM 阅读。

---

# Parser

Provider 返回 JSON，Parser 负责统一转换 SearchResult → Observation Text。不同 Provider 返回不同格式，Parser 屏蔽差异。

---

# Tool Flow

流程：LLM → Tool Call → Search Provider → Search Result → Parser → Observation → LLM。不要 Provider JSON 直接给 LLM。

---

# Citation

Search Result 必须保留 Title、URL、Summary。最终 Assistant 回复允许引用 [1]、[2] 等，后续 WebGUI 可直接点击 URL。

---

# Runtime

不要修改 Agent Loop、Context Builder、Session、Memory、Workspace。Web Search 应像普通 Tool 一样运行。

---

# CLI

Tool 调用期间 Conversation 显示 "🔍 Web Search  Query: latest llama.cpp"，结束显示 "Found 5 Results"，随后显示 "📄 Observation"，再由 Assistant 回复。不要隐藏 Tool。

---

# WebGUI

WebGUI 与 CLI 保持一致。显示 "Searching Web... Query Progress"，完成后显示 "5 Results"，支持折叠。

---

# Error Handling

网络错误返回 "Search Failed"，API Key 错误返回 "Authentication Failed"，超时返回 "Search Timeout"。不要导致 Agent 崩溃，Tool 返回 Error Observation，由 LLM 继续回答。

---

# Cache（建议实现）

增加查询缓存。流程：Query → Cache → Hit? → Return / Miss → Provider。建议 TTL 10 min，避免重复搜索。缓存可以放 SQLite 或本地文件。

---

# Provider Factory

新增 SearchProviderFactory，根据配置 `provider=tavily` 自动创建 TavilyProvider。以后新增 Provider 无需修改 Tool。

---

# 测试

完成后测试：

## 正常搜索
"今天 OpenAI 有什么新闻？" Agent 自动调用 web_search 得到结果，Assistant 正常回答。

## Tool 可见
Conversation 必须显示 🔍 Web Search → Observation → Assistant，不要隐藏 Tool。

## API Key 错误
故意修改 API Key，Tool 返回 "Authentication Failed"，程序继续运行。

## 网络断开
断网，Tool 返回 "Search Timeout"，程序不能崩溃。

## Cache
连续搜索 "latest llama.cpp"，第二次命中缓存，不要再次访问网络。

## 多 Provider
修改配置 `provider=tavily` 能够正常工作。以后新增 Brave、Serper 时无需修改 Tool。

---

# 验收标准

完成后确认：Tool 成功注册到 Tool Registry、Runtime 无新增特殊逻辑、Search Provider 独立实现、Provider 支持配置切换、Observation 格式统一、CLI 正确显示 Tool 调用过程、WebGUI 正确显示搜索过程、Assistant 能引用搜索结果、API Key 不会泄漏、Search 配置独立、Tool 出错不会导致 Agent 崩溃、Cache 正常工作、新增 Provider 不需要修改 Tool、整个实现符合已有 Tool 架构。