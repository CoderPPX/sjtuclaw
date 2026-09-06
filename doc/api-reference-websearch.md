# Web Search API 参考

## 配置(config/search.json)

| 字段 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `provider` | str | `"tavily"` | provider 名,支持 `tavily` / `brave` |
| `base_url` | str | `""` | API 端点;留空用 provider 默认(tavily: `https://api.tavily.com`,brave: `https://api.search.brave.com`) |
| `api_key` | str | `""` | Tavily key(`tvly-...`);空或 `YOUR_` 前缀 = 禁用 |
| `timeout` | float | `15.0` | HTTP 超时(秒);≤0 或非数值 → `SearchConfigError` |
| `max_results` | int | `5` | 默认返回条数;≤0 → `SearchConfigError` |

## agent/integrations/search

### SearchConfig
- `@dataclass SearchConfig(provider, base_url, api_key, timeout, max_results)`;
  `hasKey: bool`(空或 `YOUR_` 前缀视为未配置)
- `loadSearchConfig() -> SearchConfig` — 文件缺失 → 默认(禁用);存在但畸形 →
  `SearchConfigError`
- `SearchConfigError(Exception)`
- `TAVILY_TIME_RANGES: frozenset[str]` — `day/week/month/year/d/w/m/y`

### SearchProvider(SearchProvider.py)
- `@dataclass(frozen=True) SearchResult(title: str, url: str, snippet: str,
  published_date: str = "")`
- `SearchError(code, message, *, status_code=None)`;`code ∈ {invalid_token,
  timeout, http_error, invalid_json, invalid_param, unknown_provider}`
- `SearchProvider.search(query, *, max_results=5, time_range=None,
  language=None) -> list[SearchResult]`(抽象)

### SearchFactory
- `createSearchProvider(config: SearchConfig) -> SearchProvider` —
  `provider="tavily"` → `TavilyClient`、`provider="brave"` → `BraveClient`
  (`base_url` 为空时各自用默认端点);未知名 → `SearchError("unknown_provider")`

### TavilyClient
- `TavilyClient(api_key, base_url=..., timeout=15.0, max_results=5,
  transport=None, cache=None)` — `transport` 供 `httpx.MockTransport` 测试注入
- `search(query, *, max_results=None, time_range=None, language=None)
  -> list[SearchResult]` — 缓存(TTL 600s,键含 query/max_results/time_range/
  language)→ `POST {base_url}/search`;错误抛 `SearchError`。
  `language` 为接口兼容参数,Tavily 不下发(自动检测)。
- `close() -> None`

### BraveClient
- `BraveClient(api_key, base_url=DEFAULT_BRAVE_BASE_URL, timeout=15.0,
  max_results=5, transport=None, cache=None)` — 头 `X-Subscription-Token`
- `search(query, *, max_results=None, time_range=None, language=None)
  -> list[SearchResult]` — GET `/res/v1/web/search`;`max_results`→`count`
  (上限 20),`time_range`→`freshness`(pd/pw/pm/py),`language`→`search_lang`
  (原生消费);429 → `http_error`(限流提示);结果摘要剥离 `<strong>` 标记;
  缓存键含 `(query, count, freshness, language)`
- `close() -> None`

### SearchCache
- `SearchCache(ttl_seconds=600.0)`;`get(key) -> list | None`(命中返回浅拷贝,
  过期即删除)、`put(key, results)`、`clear()`
- 线程安全(`threading.Lock`,键 `(query, max_results, time_range, language)`)

### SearchParser
- `formatSearchObservation(query, results) -> str` — `Search Results
  (query="...", N results)` + `[i] 标题 / URL: ... / 摘要`;空结果给改写建议
- `formatErrorObservation(error: SearchError) -> str` — `Authentication
  Failed` / `Search Timeout` / `Search Failed: <message>`

## agent/tools/AsyncWebSearchToolset

- `buildAsyncWebSearchToolset() -> FunctionToolset`(id `web-search-async`)

### web_search 工具
```
web_search(query: str, max_results: int = 5, time_range: str | None = None,
           language: str | None = None) -> str
```
- 描述(规范原文):`Search the Internet for recent or external information.`
- 从 `ctx.deps.web_search_client` 取 provider(未配置 → `ToolFailed`,提示
  config/search.json);`max_results` 收敛到 1..10
- 成功 → 编号 observation;`SearchError` → 对应错误 observation(不抛异常)
- `time_range` 校验 ∈ day/week/month/year(d/w/m/y),非法 → `Search Failed`

## Runtime 接线

- `PydanticRunDeps.web_search_client: Any = None`
- `PydanticConversationRunner(..., web_search_client=None)`;runStream 中
  `web_search_client is not None` 时注册 toolset —— **Chat eager,Session
  `defer_loading()`**
- `gateway/GatewayServer.CHAT_TOOL_NAMES` 含 `web_search`(Chat 双闸白名单侧)
- `app/runtime/__init__.py buildRuntime()`:载入 `loadSearchConfig()` →
  `createSearchProvider()`(有 key 时)→ 传入 runner;未配置时启动打印
  `[runtime] web_search not configured; set 'api_key' in config/search.json`
- 集成 manifest:`IntegrationManifest(name="web_search", capabilities={"web.read"})`

## 测试

`python -m unittest tests.test_web_search -v`(25 例)config 缺失/畸形/类型错/
`YOUR_` 前缀、factory 未知 provider、MockTransport 下成功解析/401/500/超时/
非 JSON/time_range 转发与校验/空 query、TTL 缓存命中与过期、parser 引用格式、
工具成功/错误/超时/未配置路径、`web_search ∈ CHAT_TOOL_NAMES`;
`tests/test_pydantic_runner.py` 扩展 3 断言(chat eager 含 web_search、session
defer_loading=True、deps 传递 web_search_client)。
