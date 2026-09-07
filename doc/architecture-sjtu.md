# Architecture: SJTU 校园网站集成(只读)

## Overview

把 `prompts/sjtu/websites.md` 中逆向/实测的 SJTU 校园网站接入 sjtuclaw,作为
**只读**的伞形集成(`agent/integrations/sjtu/`)。当前接入:

| 站点 | 认证 | 工具面 | 合规 |
|---|---|---|---|
| course.sjtu.plus(选课社区) | `Authorization: Bearer jc_...`(官方 API Key) | 课程搜索/详情/评价/教师/热门 | 干净 |
| i.sjtu.edu.cn(教务) | `jwxt_cookies` 会话(SSO 捕获后纯 HTTP) | 课表/成绩 | 灰(内部接口) |
| icourse163.org(MOOC) | 独立账号 cookies(`NTESSTUDYSI`+`STUDY_*`) | 我的课程/测验 DDL | 灰(内部 RPC) |
| my.sjtu.edu.cn(门户) | 无(无 API) | stub(桌面浏览器桥延后) | 灰 |

share.dyweb(JWT)**暂不实现**(用户决定),机制已记录在 websites.md。

## 核心设计决策

### 1. 伞形包 + 单一凭证注册表
一个 `config/sjtu.json` 存全部站点凭证,一个 `"sjtu"` IntegrationManifest,
运行时只加一处接线。每站一个 client + 一个 `FunctionToolset`,由
`buildAsyncSjtuToolsets()` 汇总,站间独立 lazy loading。

### 2. 只读硬保障
任何 SJTU 工具集**不含写工具**、不调 `_authorize(..., "external_write", ...)`、
无 `include_writes` 参数;manifest capabilities 仅 `{"sjtu.read"}`。
jwxt/icourse 的 POST 是**查询**(课表/成绩/列表 RPC),非写操作。
只读工具永不触发审批(PermissionPolicy `read_only` 短路 allow)。

### 3. 暴露范围:双 harness 全暴露(用户确认)
全部 SJTU 只读工具在 **Chat + Session 双 harness 暴露**(镜像 Canvas/Shuiyuan 现状)。
- **Chat 是双闸**:① `agent/runtime/ConversationRunner.py` 给 chat 装配 SJTU toolset
  (eager);② 全部工具名加入 `gateway/GatewayServer.py` 的 `CHAT_TOOL_NAMES` 白名单
  (Gateway filter 才放行)。`ToolDefinition.contexts` 在生产路径是元数据,不生效。
- **Session**:全量 + `deferred=owner_type=="session"`(懒加载)。

### 4. Agent 与认证完全解耦
agent 只调用读取内容的工具,**不负责获取/检查凭证**,也无 `auth_status` 类工具。
凭证缺失/过期 → 工具抛 `ToolFailed`,错误文案统一含
"请打开 设置→认证 完成认证",agent 转述用户。

### 5. 认证 = Settings 栏目 + 独立登录窗口 + Qt 被动捕获(零桥、零 Playwright)
- 认证 UI 是 webgui Settings 的 **"认证"栏目**(JS,`app/webgui/app.jsx` 的 `AuthTab`)。
- **登录 = 独立窗口**(桌面模式):Settings "Sign in" → `POST /auth/sjtu/{site}/begin`
  → `AuthRouter` 进程内调用 `login_opener` 回调(经 `app.runtime.setSjtuLoginOpener`
  迟绑定注册,模式同 `sjtu_reloader`;回调 = Qt 信号 emit,从 gateway 线程安全
  投递到主线程)→ `SJTULoginDialog` 弹出**共享同一持久 profile** 的 QWebEngineView
  加载登录页。first-party 登录 cookie 必然生效(iframe 第三方 cookie 在 Qt 6 无
  开放 API、实测无法保持会话,已弃用);主界面不再被导航走,无菜单栏逃生门。
- cookie 捕获只能在 Qt 侧(`QWebEngineProfile.cookieStore()`,HttpOnly cookie 页面
  JS 读不到)→ `app/webgui/SJTUAuthCapture.py` 探针门控被动监听(启动即装,**非桥**):
  - **cookie 累积触发**(自动):`cookieAdded` 按 `CaptureRecipes` 域累积(登录窗口
    与主视图共享 profile,事件同源);会话完整(全部 `required_cookies` 且
    ≥`min_cookies`)→ **`recipe.probe` 服务端校验通过才保存**(jwxt 用
    `probeJwxtSession`:未登录 GET `/` 会 302 到 `xtgl/login_slogin.html`;
    cookie 形态前后完全相同,数量无法判别)→ 通过后 `onSaved(site)` 回调:
    关闭登录窗口 + 主视图导航 `auth=complete&site=<site>`(toast + 设置页刷新)。
    jwxt 真实 cookie 形态 = `keepalive` + `JSESSIONID` 两个(min_cookies=2)。
  - **完成 URL 触发**(兜底):导航到 `/?entry=webgui&auth=complete&site=<site|auto>`
    → 快照 → 探针 → 保存(`site=auto` 遍历全部配方)。
  - **启动自愈**:桌面壳用**命名持久 profile**(`QWebEngineProfile("sjtuclaw")` +
    `ForcePersistentCookies`,会话 cookie 落盘);首屏加载完成后从 profile 的
    Chromium cookie 库(**SQLite,`value` 明文列**)播种累积器并跑探针 → **重启免登录
    自动重新捕获**。Qt 6.4 的 `QWebEngineCookieStore.loadAllCookies()` 对本 run
    未重新下发的持久 cookie 是 no-op(实测 11 次尝试零事件),必须读库。
- 消息流:Settings → gateway HTTP(`/auth/sjtu/*`)→ 后端(纯 HTTP,无 Qt 依赖)。
  `gateway/AuthRouter.py`:状态(含 jwxt `probeJwxtSession` 探针)/ begin(登录 URL +
  dialog 触发)/ jcourse key 校验保存。
- **凭证热加载**:`loadSjtuConfig()` 本在 `buildRuntime()` 启动时读一次;若只写
  config 文件,运行中的 runner 仍是启动时的 `None` client,工具要到重启才出现
  (实测的坑)。修复:`app/runtime/__init__.py` 的 `reloadSjtu()` 重建 4 个 client
  并 `PydanticConversationRunner.updateSjtuClients()` 热换;`AuthRouter` 保存
  jcourse key 后与 `SJTUAuthCapture` Qt 捕获落盘后都会调用它。无需重启。
- **认证仅桌面模式**(需嵌入浏览器);webserver-only 只能手改 `config/sjtu.json`。
  `isDesktop` 仅凭 `?entry=webgui` URL 参数判定,浏览器里手动加该参数会看到
  桌面专属控件但捕获不存在(实测的坑)。
- **工具描述含中文站点关键词**("选课社区"/"教务系统"/"中国大学MOOC"),避免模型
  把"选课社区"误解为水源论坛而调 `search_shuiyuan`(实测的坑)。

### 6. 凭证生命周期
捕获(Settings 嵌入浏览器)→ 校验(捕获即保存,Settings 可探针验证)→ 存
`config/sjtu.json`(`.gitignore` 已覆盖,只提交 `.example.json`)→ 运行时每次调用
会话健康检查(jwxt 响应含 `"jAccount"` / icourse warm-up 未下发 `STUDY_INFO`)
→ 过期抛可操作错误(含重认证指引)。

### 7. 并发安全
每 client 内部 `threading.Lock`,公开方法整体持锁、私有 `_request` 助手不重入
(无死锁);多步操作原子化(jwxt 隐藏字段 GET→POST、icourse warmUp→RPC 同锁完成);
无状态设计(隐藏字段每次重抓不缓存,过期只抛错不改状态);工具经 `asyncio.to_thread`
调用 → 锁在 worker 线程竞争,不阻塞事件循环;run 内 runner 已
`parallel_tool_call_execution_mode("sequential")` 串行,跨 run 由锁串行。
httpx.Client 单实例共享对 cookie 型站点语义正确(克隆会断 warm-up 连续性)。

## Module layout

```
agent/integrations/sjtu/SjtuConfig.py       # config/sjtu.json 凭证注册表 + hasX
agent/integrations/sjtu/JCourseClient.py    # course.sjtu.plus Bearer 只读 client
agent/integrations/sjtu/JwxtClient.py       # 教务课表/成绩(两步 jqGrid)
agent/integrations/sjtu/IcourseClient.py    # MOOC RPC + warm-up + DDL 提取
agent/integrations/sjtu/MysjtuBridge.py     # 门户桥(Phase 1 stub)
agent/integrations/sjtu/CaptureRecipes.py   # 认证捕获配方(声明式数据)
agent/tools/AsyncJCourseToolset.py          # jcourse-async
agent/tools/AsyncJwxtToolset.py             # jwxt-async
agent/tools/AsyncIcourseToolset.py          # icourse-async
agent/tools/AsyncMysjtuToolset.py           # mysjtu-async
agent/tools/AsyncSjtuToolset.py             # buildAsyncSjtuToolsets() 伞形工厂
gateway/AuthRouter.py                       # /auth/sjtu/* (status/begin/jcourse)
app/webgui/SJTUAuthCapture.py               # Qt 被动 cookie 捕获(桌面)
app/webgui/app.jsx                          # Settings 认证栏(AuthTab)
config/sjtu.example.json                    # 示例配置(真实文件被 .gitignore 覆盖)
```

## 运行时接线

- `agent/runtime/RunDeps.py`:`PydanticRunDeps` 加 4 字段(jcourse/jwxt/icourse/
  mysjtu)。
- `agent/runtime/ConversationRunner.py`:`__init__` 加 4 参数;装配
  `buildAsyncSjtuToolsets(...)`,`deferred=owner_type=="session"`。
- `app/runtime/__init__.py`:载入 `loadSjtuConfig()` → 各站 client(未配置 = None)
  → 注册 `IntegrationManifest(name="sjtu", capabilities={"sjtu.read"}, ...)`
  → 传入 runner。全部未配置时打印启动提示。
- `gateway/GatewayServer.py`:`CHAT_TOOL_NAMES` 含全部 SJTU 工具;挂载 AuthRouter。

## 风险与注意

- **cookie 寿命**:jwxt 会话 / icourse `STUDY_*` 短命 → 每次调用会话过期检测,
  抛可操作错误,不静默失败。
- **zfsoft 隐藏字段 / icourse anti-bot 漂移**:正则容错;灰区站点;只读无写入面,
  最坏只是报错。
- **jcourse WAF/限流**:warm-up + cookie jar 处理;调用间隔建议 ≥1s(客户端不强制,
  保测试速度)。
- **my.sjtu 桥复杂度**:Phase 2 延期,Phase 1 stub 是确定性交付。
- **认证仅桌面模式**:webserver-only 用户无法浏览器认证,只能手改 config。
