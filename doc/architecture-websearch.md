# Web Search 架构(prompts/WebSearch.md 落地)

## 总览

Web search 是一个**普通 tool**(`web_search`),不是 runtime 的特殊能力:LLM 只能
通过 tool calling 搜索,流程为 `LLM → Tool Call → web_search → Cache → SearchProvider
→ HTTP → Parser → Observation → LLM`,runtime(agent loop / context / approval /
persistence)零改动。

```
agent/integrations/search/
    SearchConfig.py     # config/search.json 加载(缺失→禁用;畸形→SearchConfigError)
    SearchProvider.py   # SearchResult 模型 + SearchError + SearchProvider 抽象接口
    SearchFactory.py    # createSearchProvider(config): provider 名 → 客户端
    TavilyClient.py     # 默认 provider(POST {base_url}/search,Bearer key)
    BraveClient.py      # Brave Search(GET /res/v1/web/search,X-Subscription-Token)
    SearchCache.py      # 10 分钟 TTL 查询缓存(线程安全,client 内持有)
    SearchParser.py     # SearchResult → 可引用 Observation 文本;错误 Observation
    __init__.py         # 公开面 re-export
agent/tools/AsyncWebSearchToolset.py   # buildAsyncWebSearchToolset() → web_search 工具
```

## 数据流

1. 模型调用 `web_search(query, max_results=5, time_range=None, language=None)`。
2. Tool 读取 `ctx.deps.web_search_client`(由 runner 注入,支持热替换),在
   worker 线程执行(`asyncio.to_thread`,锁在 worker 线程竞争,不阻塞事件循环)。
3. 客户端先查 10 分钟 TTL 缓存(键:query/max_results/time_range/language),
   命中直接返回;未命中发 `POST {base_url}/search`。
4. 响应解析为 `SearchResult(title, url, snippet, published_date)` 列表。
5. `SearchParser.formatSearchObservation()` 渲染为带 `[1]/[2]` 编号的可引用
   observation;**provider JSON 永不直接给模型**。

## 错误即 Observation(不抛异常)

`SearchError.code` → 观察 headline(WebSearch.md 要求):

| code | headline | 触发 |
|---|---|---|
| `invalid_token` | Authentication Failed | Tavily 401/403 |
| `timeout` | Search Timeout | `httpx.TimeoutException` |
| `http_error` | Search Failed | 其它 ≥400 或网络错误 |
| `invalid_json` | Search Failed | 200 但响应非 JSON/结构异常 |
| `invalid_param` | Search Failed | 空 query / 非法 time_range |
| `unknown_provider` | Search Failed | factory 查无此 provider |

Tool 捕获 `SearchError` 渲染成错误 observation 后返回文本,由 LLM 继续回答,
agent 不崩溃。唯一例外:deps 里 client 为 None(未配置)→ `ToolFailed`(镜像
SJTU 工具的“未配置”提示,指引 config/search.json)。

## 配置:`config/search.json`

```json
{
  "provider": "tavily",
  "base_url": "https://api.tavily.com",
  "api_key": "",
  "timeout": 15,
  "max_results": 5
}
```

- 文件缺失或 `api_key` 为空/`YOUR_` 前缀 → 搜索整体禁用(不注册工具),启动时
  打印 `[runtime] web_search not configured; set 'api_key' in config/search.json`。
- 文件存在但非法 → `SearchConfigError`(启动失败,明确报错)。
- 真实 key 只存在于本地 `config/search.json`(已被 .gitignore 忽略);
  提交 `config/search.example.json`。
- `timeout`/`max_results` 类型非法也抛 `SearchConfigError`。

## Harness 暴露策略

- **Chat**:`ConversationRunner` 中 eager 注册(every run 全量可见),
  并通过 `gateway/GatewayServer.py` 的 `CHAT_TOOL_NAMES` 白名单双重放行。
- **Session**:同一个工厂 `buildAsyncWebSearchToolset()` 以
  `defer_loading()` 注册 —— 工具默认对模型隐藏,经 `ToolSearch(strategy="keywords")`
  (runner Agent 上的 capability)由模型按需发现后加载。

## 并发模型

- `TavilyClient` 进程级单例,公开方法在 `threading.Lock` 内整体执行(私有方法
  假设已持锁,不重入);缓存读写在锁外(缓存自身有独立锁)。
- 缓存返回列表的浅拷贝,避免调用方改动污染缓存条目。

## 扩展新 provider(Serper/Bing/…)

实现 `SearchProvider.search()` 并在 `SearchFactory` 注册一行 —— tool、runner、
runtime 接线零改动。`language` 参数属于可移植接口的一部分:Tavily 自动检测
query 语言故不下发;Brave 映射为 `search_lang`。

已支持 provider:
- `tavily`(默认):`base_url` 留空用 `https://api.tavily.com`;`time_range` 原样下发
- `brave`:`base_url` 留空用 `https://api.search.brave.com`;`time_range` →
  `freshness`(pd/pw/pm/py),429 映射为 `Search Failed`(限流提示),结果摘要
  中的 `<strong>` 高亮会被剥离
