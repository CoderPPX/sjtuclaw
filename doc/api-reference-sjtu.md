# API Reference: SJTU 校园网站集成(只读)

Public surface for the SJTU integration (`agent/integrations/sjtu/`).
All clients are **read-only**; every public method serializes on an internal
`threading.Lock`(concurrency-safe across runs).

## `agent.integrations.sjtu.SjtuConfig`

### 凭据 dataclass
```python
@dataclass
class JCourseCredential:
    base_url: str = "https://course.sjtu.plus"
    api_key: str = ""
    @property hasKey -> bool   # False for empty / YOUR_-prefixed

@dataclass
class JwxtCredential:
    base_url: str = "https://i.sjtu.edu.cn"
    cookies: dict[str, str]
    @property hasCookies -> bool

@dataclass
class IcourseCredential:
    cookies: dict[str, str]
    @property hasCookies -> bool   # needs NTESSTUDYSI + >=1 STUDY_*

@dataclass
class MySjtuSetting:
    enabled: bool = False
```

### `SjtuConfig` (dataclass)
```python
@dataclass
class SjtuConfig:
    jcourse: JCourseCredential
    jwxt: JwxtCredential
    icourse: IcourseCredential
    my_sjtu: MySjtuSetting
    @property hasJCourse/hasJwxt/hasIcourse/hasMysjtu/hasAny -> bool
```

### `loadSjtuConfig() -> SjtuConfig`
Read `config/sjtu.json`. Missing → defaults (all sites disabled). Present but
malformed JSON / non-object / wrong-typed subsection → `SjtuConfigError`.

### `saveSjtuConfig(config: SjtuConfig) -> None`
### `SjtuConfigError(Exception)`

## `agent.integrations.sjtu.JCourseClient`

### `JCourseError(Exception)` — `code`(`missing_key|invalid_token|http_error|invalid_json|timeout`), `message`, `status_code`

### `JCourseClient(api_key, base_url=DEFAULT_JCOURSE_BASE_URL, timeout=15.0, transport=None)`
Raises `JCourseError("missing_key", ...)` for empty/placeholder keys.

```python
def close(self) -> None
def warmUp(self) -> None            # lazy GET / (WAF cookies acw_tc/cdn_sec_tc)
def getCurrentUser(self) -> dict    # GET /api/auth/me -> {id,username,email,role}
def searchCourses(self, query, page_size=20, page=1) -> list[dict]
def getCourseDetail(self, course_id: int) -> dict          # + offered_courses[]
def listReviews(self, course_id, order_by="updated_at", page_size=10, page=1) -> dict
def searchCourseFacets(self, query) -> dict
def listHotCourses(self, page_size=10) -> dict
def searchTeachers(self, query) -> dict
```
Auth header `Authorization: Bearer jc_...`; 401/403 → `invalid_token`(含重认证
指引);≥400 → `http_error`(取 `{"error":...}`);非 JSON → `invalid_json`。

## `agent.integrations.sjtu.JwxtClient`

### `JwxtError(Exception)` — `code`(`missing_cookies|session_expired|http_error|invalid_json|invalid_response|incomplete_grades|timeout`), `message`, `status_code`

### `SEMESTER_CODES = {"fall": 3, "spring": 12, "summer": 16}`
### `extractHiddenFields(html: str) -> dict[str, str]`
Tolerant of name-then-value / value-then-name attribute orders.

### `JwxtClient(cookies, base_url=DEFAULT_JWXT_BASE_URL, timeout=15.0, transport=None)`
Raises `JwxtError("missing_cookies", ...)` for empty cookies.

```python
def close(self) -> None
def getTimetable(self, xnm: int, xqm: int) -> list[dict]  # POST kbcx/xskbcx_cxXsKb.html
def getGrades(self, xnm: int, xqm: int) -> list[dict]     # 两步 jqGrid(隐藏字段 + POST)
```
Any response containing `"jAccount"` → `JwxtError("session_expired", ...)`(含
"设置→认证"指引)。

## `agent.integrations.sjtu.IcourseClient`

### `IcourseError(Exception)` — `code`(`missing_cookies|session_expired|invalid_session|http_error|invalid_json|timeout`), `message`, `status_code`

### `extractDeadlines(course_id, term_id, chapters, now_ms=None) -> list[dict]`
纯函数:跳过已得分(`userScore/testScore>0`)、已提交(`usedTryCount>0`)、已过期;
兼容新格式 `quizs[].test` 与旧格式 `lessons[].units[](contentType==5)`。
`now_ms` 可注入(确定性测试)。

### `IcourseClient(cookies, timeout=15.0, transport=None)`
Raises `IcourseError("missing_cookies", ...)` without `NTESSTUDYSI`.

```python
def close(self) -> None
def csrfKey(self) -> str                    # NTESSTUDYSI
def warmUp(self) -> bool                    # GET 首页;未下发 STUDY_INFO -> session_expired
def listCourses(self, course_type=1, page=1, page_size=20) -> dict   # {items, total_pages}
def getCourseTermDetail(self, course_id, term_id, school_short_name) -> dict  # {chapters}
```
每次公开 RPC 前强制 warm-up;term-detail 需 learn 页 Referer。

## `agent.integrations.sjtu.MysjtuBridge`

### `MysjtuBridgeError(Exception)`
### `MysjtuBridge()`
```python
def validateUrl(self, url: str) -> bool   # 白名单 *.sjtu.edu.cn
async def browse(self, url, extract_js=None, timeout=30.0) -> str  # Phase 1 stub 报错
```

## `agent.integrations.sjtu.CaptureRecipes`

### `CaptureRecipe` (frozen dataclass)
`site / label / login_url / capture_domain_suffix / required_cookies / min_cookies`

### `CAPTURE_RECIPES: dict[str, CaptureRecipe]` — `jwxt`、`icourse`
### `recipeForSite(site: str) -> CaptureRecipe | None`

## `agent.tools`(PydanticAI FunctionToolset)

### `buildAsyncSjtuToolsets(*, jcourse_client=None, jwxt_client=None, icourse_client=None, mysjtu_browser=None) -> list[FunctionToolset]`
只返回已启用站点(对应 client 非 None)。全部工具只读。

| Toolset | 工具 |
|---|---|
| `jcourse-async` | `jcourse_whoami()`、`jcourse_search_courses(query,page_size=20,page=1)`、`jcourse_get_course_detail(course_id)`、`jcourse_list_reviews(course_id,order_by="updated_at",page_size=10,page=1)`、`jcourse_search_facets(query)`、`jcourse_list_hot_courses(page_size=10)`、`jcourse_search_teachers(query)` |
| `jwxt-async` | `get_class_schedule(academic_year,semester)`、`get_course_grades(academic_year,semester)`（`semester`: `fall`/`spring`/`summer`） |
| `icourse-async` | `icourse_list_courses(course_type=1,page=1)`、`icourse_get_quiz_deadlines(course_id,term_id,school_short_name)`、`icourse_aggregate_deadlines(course_types="[1,2]")` |
| `mysjtu-async` | `mysjtu_browse(url)`(stub 报错)、`mysjtu_status()` |

JWXT 工具只返回字段白名单，`academic_year=2025` 指 2025—2026 学年；
工具不接受上游学期数字码。

- `get_course_grades` 返回数组，每条仅包含 `course_code`、`course_name`、
  `credits`、`grade`、`gpa`。`grade` 始终为字符串，合入 `cjbz` 中的缺考、退课等
  成绩说明；`gpa` 为上游 `jd` 单科绩点，不计算总体 GPA。缺失数值为 `null`。
- `get_class_schedule` 返回数组，每条仅包含 `course_code`、`course_name`、
  `teachers`、`time`、`classroom`。`time` 包含 `weekday`（英文星期或 `null`）、
  `periods`（如 `"5-8"`，节次而非钟表时间）、`weeks`（如 `"1-15周(单)"`，保留原文），
  有虚拟排课等说明时增加 `note`。`classroom` 包含 `name`、`campus`。
  教师优先取 `jsxm`；只有存在教师工号且无学生身份时才采用 `xm`，避免把学生姓名当教师返回。
- 成绩请求使用 `queryModel.currentPage/showCount`，自动取齐所有页。
  有顶层或 `queryModel.totalResult`/`records` 时校验总数；没有总数时取到空页。
  重复页、重复记录键、总数变化、提前空页或超过 100 页均报错，不返回部分成绩。
  响应缺少 `items`/`kbList` 数组视为协议错误，而不是空结果。
- 原始学生姓名、学号、学籍字段及页面元数据只在 HTTP/client 内存中处理，
  不进入工具结果或由这些工具产生的新对话历史；教师姓名与排课说明保留。
  这不是自由文本的全局脱敏，不会清理已有历史。
- 工具结果继续受统一 20,000 字符上限约束；`truncated=true` 时不能用于完整 GPA 分析。
- 本次仅使用模拟接口验证。真实部署的分页协议、`kbList` 对不规则课程的覆盖范围，
  以及 `cjsfzf` 等未知标记语义尚未通过真实接口核验；未知标记不猜译。

client 为 None 时工具抛 `ToolFailed`,文案含"设置→认证"。

## `gateway.AuthRouter` — `/auth/sjtu/*`

| 端点 | 说明 |
|---|---|
| `GET /auth/sjtu/status?probe=1` | 各站 configured;`probe=1` 时 jcourse/icourse 活体探针 |
| `POST /auth/sjtu/{site}/begin` | 返回 `{site,label,login_url,capture_domain}`;未知站点 404 |
| `POST /auth/sjtu/jcourse` | body `{api_key}`;校验(auth/me)→ `saveSjtuConfig` → `{saved,user}` |

## `app.webgui.SJTUAuthCapture`

### `SJTUAuthCapture(webview: QWebEngineView, app_url: QUrl)`
构造函数安装被动捕获(桌面模式,零桥):
- profile 开 `ThirdPartyCookiesEnabled`;
- `cookieAdded` → 按 `CAPTURE_RECIPES` 域累积;会话完整(`required_cookies` 全 +
  ≥`min_cookies`)→ `saveSjtuConfig`,顶层 URL 已离开应用则自动返回;
- `urlChanged` → `/?entry=webgui&auth=complete&site=<site>` → 快照该域全部
  cookies 保存。

## 运行时接线点

- `agent/runtime/RunDeps.py` `PydanticRunDeps`:4 新字段(`jcourse_client`/
  `jwxt_client`/`icourse_client`/`mysjtu_browser`)。
- `agent/runtime/ConversationRunner.py` `PydanticConversationRunner`:4 新参数 +
  装配 `buildAsyncSjtuToolsets`(`deferred=owner_type=="session"`)。
- `app/runtime/__init__.py` `_buildRuntime`:manifest `"sjtu"`(capabilities
  `{"sjtu.read"}`)+ 4 client kwargs。
- `gateway/GatewayServer.py`:`CHAT_TOOL_NAMES` 含全部 SJTU 工具;挂载 `AuthRouter`。


Desktop auth: `POST /auth/sjtu/{site}/cancel` closes the matching login window.
`begin` reports `dialog=true` when a native opener is registered; opener failures
return HTTP 503. The browser does not navigate away or fall back to an iframe.
Finish validates the captured session before saving/completing it; validation
runs outside the Qt UI thread. Window close/cancel clears its active reference,
and Show window reuses and raises an existing matching window.


Tool exposure is declared on native functions (`metadata.modes`); all enabled
SJTU tools allow Chat and Session. The shared harness profile loads Chat schemas
eagerly and Session schemas through native ToolSearch. Gateway routes do not
maintain a separate campus-tool allow-list.
