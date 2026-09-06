# SJTU 相关网站接入资料

> 本文件收录 SJTU 周边网站的认证机制与 API 接口清单,供 sjtuclaw 集成参考。
> 探测方法:前端 bundle 静态提取 + HTTP 探针验证,或源码逆向(sjtu-agent 实现)。
> **未经有效会话实测的项均在"未确认项"中标注。**

---

## course.sjtu.plus(选课社区 / 交大课程评价)

> 探测日期:2026-08-18。方法:抓取 SPA 全部 JS chunk(rolldown-vite 构建,入口 `/assets/index-DpYLLP4t.js`
> + 26 个懒加载页面 chunk + 共享 hook 模块)静态提取接口;无认证 HTTP 探针验证 401 行为;
> 参考 `.pytest_cache/sjtu-agent`(v0.20.0)`_core.py` 中已实测的调用参数。

### 1. 架构概览

| 项 | 值 |
|---|---|
| 形态 | React SPA(PWA)+ 同域 REST API |
| API base | `https://course.sjtu.plus/api`(同源,`credentials: include`) |
| 前端 CDN/WAF | 阿里云 ESA;响应注入 `acw_tc` / `cdn_sec_tc` 反爬挑战 cookie(HttpOnly,1 小时) |
| 数据格式 | JSON;错误统一 `{"error":"..."}`,未认证返回 401 `{"error":"unauthorized"}` |

### 2. 认证机制(三层)

1. **WAF 层**:`acw_tc`/`cdn_sec_tc`。纯 HTTP 客户端首次 GET `/` 即可获得并回带;勿手工伪造。
2. **会话层**:
   - 登录:`POST /api/auth/login`,字段 `{"email": "<前缀>@sjtu.edu.cn", "password": "..."}`。
     前端用 email-prefix-input(邮箱前缀 + 固定域名后缀);经验上用户名 = jAccount 用户名,
     **站内密码可能 ≠ jAccount 密码**(sjtu-agent `tool_setup_course_community` 实测)。
   - 会话凭证:cookie `jcourse_session`——Flask 风格签名会话(base64 解码为
     `时间戳|payload|签名` 三段),HttpOnly + Secure + SameSite=Lax,**服务端有状态**。
   - CSRF:非 GET 请求前先 `GET /api/auth/csrf`,从**响应头 `X-CSRF-Token`** 取 token,
     之后所有写请求带 `X-CSRF-Token` 请求头(前端请求封装内置此逻辑)。
   - ⚠️ 会话不可跨上下文复放:从登录过的 Edge 复制 cookie(即使完整)在别的浏览器/纯 HTTP
     中实测均 401;cookie 为 v11 加密 + keyring 密钥,headless 副本 profile 无法解密。
     要拿有效会话只能用真实浏览器 profile 或现场登录。
3. **API Key 层(程序化访问的官方通道)**:
   - `POST /api/api-key/` 创建(明文**仅显示一次**);`GET /api/api-key/` 列表;
     `DELETE /api/api-key/glm-5.3_common` 删除("删除后使用该 key 的请求会立即失效")。
   - UI 文案明确用途:"例如:本地脚本" —— 即为程序化访问设计,与水源 User-Api-Key 同构。
   - ⚠️ **认证头格式已实测确认(2026-08-18)**:`Authorization: Bearer jc_...`
     (标准 Bearer;`X-Api-Key` / `Api-Key` / 裸 `Authorization` 均返回 unauthorized)。
     Bearer key 可直接调 `/api/auth/me`(返回 `{id, username, email, role}`)与全部数据端点,
     **无需会话 cookie、无需 CSRF**(CSRF 仅浏览器会话写操作需要);key 明文以 `jc_` 前缀。

### 3. 接口清单

#### 3.1 认证 `/api/auth/*`

| 端点 | 方法 | 说明 |
|---|---|---|
| `/api/auth/csrf` | GET | 取 CSRF token(响应头 `X-CSRF-Token`) |
| `/api/auth/login` | POST | 登录 `{email, password}` -> 签发 `jcourse_session` |
| `/api/auth/logout` | POST | 登出 |
| `/api/auth/me` | GET | 当前用户信息(探针验证:未认证 401) |
| `/api/auth/register` | POST | 注册 |
| `/api/auth/register/code` | POST | 发送注册验证码 |
| `/api/auth/password-reset` | POST | 重置密码 |
| `/api/auth/password-reset/code` | POST | 发送重置验证码 |

#### 3.2 课程 `/api/course/*`(核心只读面)

| 端点 | 方法 | 说明 |
|---|---|---|
| `/api/course/?q=&page_size=&page=` | GET | 课程搜索(已验证参数;见 §4 响应结构) |
| `/api/course/filter?...` | GET | 课程筛选(前端搜索页主用) |
| `/api/course/glm-5.3_common` | GET | 课程详情 |
| `/api/course/glm-5.3_common/review?order_by=&page_size=&page=` | GET | 某课评价列表(已验证参数) |
| `/api/course/glm-5.3_common/review/filter` | POST | 评价筛选(分页/排序/条件) |
| `/api/course/glm-5.3_common/review/trend` | POST | 评分趋势(课程详情页图表) |
| `/api/course/hot?...` | GET | 热门课程 |
| `/api/course/enrolled` | GET | 我修读的课程 |
| `/api/course/followed?...` | GET | 我关注的课程 |
| `/api/course/ignored?...` | GET | 我屏蔽的课程 |
| `/api/course/enrollment/glm-5.3_common` | POST/DELETE | 添加/删除选课记录 |
| `/api/course/enrollment-sync/start?...` | GET | 课表同步(对接教务,回调路由 `/course/mine/sync-callback`) |
| `/api/course/glm-5.3_common/notification` | POST | 课程相关通知设置 |
| `/api/course/glm-5.3_common/moderator-remark` | PUT | 版主备注(管理员) |

#### 3.3 评价 `/api/review/*`

| 端点 | 方法 | 说明 |
|---|---|---|
| `/api/review?...` | GET | 最新评价流(分页) |
| `/api/review/followed?...` | GET | 关注的评价流 |
| `/api/review/` | POST | 发布评价 |
| `/api/review/glm-5.3_common` | GET/PUT/DELETE | 评价详情/编辑/删除 |
| `/api/review/glm-5.3_common/vote` | POST | 评价投票(有用/无用) |
| `/api/review/glm-5.3_common/revision` | POST | 提交修订建议 |
| `/api/review/glm-5.3_common/moderator-remark` | PUT | 版主备注(管理员) |

#### 3.4 教师 `/api/teacher/*`

| 端点 | 方法 | 说明 |
|---|---|---|
| `/api/teacher/filter?...` | GET | 教师搜索/筛选 |
| `/api/teacher/glm-5.3_common` | GET | 教师详情 |
| `/api/teacher/glm-5.3_common/course?...` | GET | 某教师授课列表 |

#### 3.5 用户 `/api/user/*`

| 端点 | 方法 | 说明 |
|---|---|---|
| `/api/user/glm-5.3_common/point?...` | GET | 用户积分记录 |
| `/api/user/glm-5.3_common/review?...` | GET | 用户发布的评价 |

#### 3.6 API Key `/api/api-key/*`

| 端点 | 方法 | 说明 |
|---|---|---|
| `/api/api-key/` | GET/POST | 列表 / 创建(明文仅显示一次) |
| `/api/api-key/glm-5.3_common` | DELETE | 删除(立即失效) |
| `/api/admin/api-key/system` | GET/POST | 系统 key 列表/创建(管理员) |
| `/api/admin/api-key/system/glm-5.3_common` | DELETE | 删除系统 key(管理员) |

#### 3.7 站点与公告

| 端点 | 方法 | 说明 |
|---|---|---|
| `/api/system-settings` | GET | 站点设置(公开信息,含 `current_semester`) |
| `/api/announcement/` | GET/POST | 公告列表/发布 |
| `/api/site-stat/daily?...` | GET | 每日站点统计 |
| `/api/site-stat/daily/glm-5.3_common` | GET | 某日统计 |

#### 3.8 管理端 `/api/admin/*`(仅管理员)

| 端点 | 方法 | 说明 |
|---|---|---|
| `/api/admin/user?...` | GET | 用户列表 |
| `/api/admin/user/glm-5.3_common/admin` | PUT/DELETE | 授予/撤销管理员 |
| `/api/admin/user/glm-5.3_common/password` | PUT | 重置用户密码 |
| `/api/admin/user/glm-5.3_common/suspension` | PUT/DELETE | 封禁/解封 |
| `/api/admin/announcement` | POST | 发公告 |
| `/api/admin/announcement/glm-5.3_common` | PUT/DELETE | 编辑/删除公告 |
| `/api/admin/system-settings` | GET/PUT | 站点设置读写 |
| `/api/admin/audit-log?...` | GET | 审计日志 |

### 4. 已验证的参数与响应结构(API Key Bearer 实测,2026-08-18)

以下均用 `Authorization: Bearer jc_...` 纯 HTTP 实测通过(curl,无 cookie/CSRF)。

**搜索** `GET /api/course/?q=数学&page_size=3&page=1`:
```json
{"items": [{"id": 12058, "code": "MATH1201", "name": "高等数学I", "credit": 6,
  "department": "数学科学学院", "language": "中文", "target_years": ["2025"],
  "categories": null, "last_semester": "2025-2026-1",
  "main_teacher": {"id": 5435, "code": "08930", "name": "陈春丽",
    "department": "数学科学学院", "title": "副教授"},
  "rating": {"count": 196, "avg": 4.97, "score": 4.94,
    "distribution": [0, 0, 0, 0, 0]}}]}
```
- `page_size` 范围 1–20;`rating.score` 为加权分,`distribution` 为 1–5 星分布;
  `main_teacher` 含工号(code)与职称(title);`last_semester` 为最近开课学期。

**课程详情** `GET /api/course/12058`:同搜索条目字段,另含:
```json
{"moderator_remark": "",
 "offered_courses": [{"semester": "2025-2026-1", "language": "中文",
   "target_years": ["2025"], "categories": null}, "...历史学期列表"]}
```
- 不存在的 ID 返回 `{"error":"课程不存在"}`。

**评价列表** `GET /api/course/12058/review?order_by=updated_at&page_size=10&page=1`:
```json
{"items": [{"id": 65223, "course_id": 12058, "semester": "2025-2026-1",
  "score": "95", "rating": 5, "content": "...", "moderator_remark": "",
  "vote": {"like_count": 0, "dislike_count": 5},
  "created_at": "2026-08-12T16:42:48.705832+08:00",
  "updated_at": "2026-08-12T17:00:22.539180+08:00"}],
 "total": 196, "page": 1, "page_size": 10}
```
- `score` 为**字符串**成绩(学生自报分数),`rating` 为 1–5 星,`vote` 为有用/无用计数。

**筛选聚合** `GET /api/course/filter?q=数学`:返回各维度的 facet 计数(不分页数据):
```json
{"credits": [{"name": "3", "count": 4155}, ...], "departments": [...], ...}
```
- 前端筛选侧栏数据源;`/api/teacher/filter?q=陈` 同理(返回 `departments` 等聚合)。

**热门课程** `GET /api/course/hot?page_size=2`:
```json
{"period": "week", "period_key": "2026-34",
 "items": [{"course": {"...": "同搜索条目结构"}, "...": "热度统计"}]}
```

**当前用户** `GET /api/auth/me`(Bearer):
```json
{"id": 32463, "username": "<hash>", "email": "", "role": "user"}
```

**错误格式**:未认证 `401 {"error":"unauthorized"}`;业务错误 `{"error":"<中文消息>"}`。

### 5. SPA 路由(供浏览器自动化参考)

`/`(首页) · `/course`(搜索) · `/course/hot` · `/course/glm-5.3_common`(详情) ·
`/course/glm-5.3_common/review/new` · `/course/mine` · `/course/mine/sync-callback` ·
`/review` · `/review/followed` · `/review/mine` · `/review/glm-5.3_common` ·
`/review/glm-5.3_common/edit` · `/teacher` · `/teacher/glm-5.3_common` ·
`/point` · `/api-key` · `/settings` · `/login` · `/register` · `/password-reset` ·
`/about` · `/faq` · `/admin/site-stat` · `/admin/user`

### 6. 集成建议

1. **首选 API Key 通道**:`POST /api/api-key/` 创建 key 后纯 HTTP 调只读端点
   (课程搜索/详情/评价/教师),无需碰 session cookie。待确认认证头格式后即可落地,
   形态与 sjtuclaw 已有的 Canvas Bearer token / 水源 User-Api-Key 完全同构。
2. **会话通道仅作后备**:`jcourse_session` 服务端有状态、不可跨上下文复放,
   只能用真实浏览器现场登录(Playwright 表单填入,同 sjtu-agent
   `tool_setup_course_community`)——脆弱、依赖站点 DOM,不作为 sjtuclaw 运行期依赖。
3. **WAF 注意**:纯 HTTP 客户端先用同一会话 GET `/` 获取 `acw_tc`/`cdn_sec_tc`
   再调 API;请求带常规浏览器 UA。
4. **写操作(评价/投票/选课记录)不建议接入**:有真实社区语义与积分体系,
   审批边界复杂,且需 CSRF 流程;只读课程评价数据是最干净的接入面。

### 7. 未确认项(需进一步实测)

- ~~API Key 的认证头格式~~ ✅ 已确认:`Authorization: Bearer jc_...`(2026-08-18 实测)。
- `POST /api/course/glm-5.3_common/review/filter` 与 `/trend` 的请求体字段。
- `POST /api/review/`(发布评价)的完整字段(评分/学期/内容/给分等)。
- `GET /api/course/filter` 与 `GET /api/course/?q=` 的参数差异与排序字段
  (已确认 filter 返回 facet 聚合,推测还接受筛选参数返回分页数据)。
- 限流策略(未观测到,但 WAF 场景下应保守,建议 ≥1s 间隔)。
- `enrollment-sync` 对接教务的完整流程(起点 `/api/course/enrollment-sync/start`)。
- API key 的权限范围(是否仅代表用户身份,能否执行写操作未测;从评价流中
  "apikey-write-test" 条目看,曾有用户用 key 写入过评价)。

### 8. 探测过程备忘(坑与教训)

- 前端为 rolldown-vite 构建:入口 bundle 不含接口路径,藏在懒加载页面 chunk
  (从主 bundle 的 `import(\`./xxx-page-*.js\`)` 清单递归下载)与共享 hook 模块
  (`use-course-*.js` 等);路径以 `` `${a}/course/...` `` 形式拼接(`a` 为导入的 base `/api`),
  grep 时要搜 `` `${单字母}/ `` 模板而非字面 `/api/`。
- 压缩 JS 为单行大文件,`grep -oE '[^}]{0,900}'` 这类宽字符类会灾难性回溯挂死,
  应改用 Python 有界切片提取。
- Edge(Chromium 145)cookie 为 v11 加密,密钥在 keyring(portal);复制 profile 的
  `Default/Cookies` 到 headless 浏览器**解不出密文**(得到空 cookie)。SQLite 在线
  backup API 对运行中 Edge 的 cookie 库会得到 0 行空库,须用普通 `cp` 再验证行数。
- `jcourse_session` 解码:`base64` -> `<签发时间戳>|<payload>|<签名>`;
  未登录访问也会被签发**访客会话**(时间戳 = 访问时刻),勿把访客会话当成登录态。

---

## i.sjtu.edu.cn(教学信息服务网 / 教务系统)

> 来源:sjtu-agent v0.20.0 逆向实现(`ddl_checker.py` 课表 + `_core.py` 成绩),2026-08-18 整理。
> 系统为**正方(ZF)教务风格**,以下为爬出的内部 AJAX 接口,**无官方 API,属灰色接入**。

### 1. 认证(jAccount SSO 会话)

- `GET https://i.sjtu.edu.cn/jaccountlogin`:带 `jaccount_cookies` 访问 -> 自动跳转 ->
  收集 `i.sjtu.edu.cn` 域 session cookies(存 `jwxt_cookies`)。
- **仅此步需要 Playwright**(SSO bounce);之后运行期全部纯 `requests`(带 cookie + UA + Referer)。
- 会话过期检测:响应文本含 `"jAccount"` 字样 = 被重定向到登录页 -> 清 `jwxt_cookies` 缓存,
  下次调用自动重新 SSO bounce。

### 2. 课表查询(最干净 -- 纯 POST,2 参数)

```
POST https://i.sjtu.edu.cn/kbcx/xskbcx_cxXsKb.html
data:  xnm=2025          # 学年起始年
       xqm=3|12|16       # 学期码:第1学期=3, 第2学期=12, 夏季学期=16
headers: Referer: https://i.sjtu.edu.cn/  + 常规 UA
```

响应 JSON `kbList[]`(sjtu-agent 已解析全部字段):

| 字段 | 含义 |
|---|---|
| `kcmc` / `kch` | 课程名 / 课程号 |
| `xm` | 教师姓名 |
| `cdmc` / `xqmc` | 教室 / 校区 |
| `xqj` | 星期几(1–7) |
| `jcs` | 节次,字符串如 `"1-2"` |
| `zcd` | 周次,字符串如 `"1-16周"` |

### 3. 成绩查询(jqGrid 风格 -- 有防爬,需先抓页面隐藏字段)

```
① GET  /cjcx/cjcx_cxDgXscj.html?gnmkdm=N305005
   -> 从返回 HTML 抓全部 <input type=hidden>(含用户身份,每会话不同)
② POST /cjcx/cjcx_cxXsgrcj.html?doType=query&gnmkdm=N305005
   form: {全部隐藏字段, xnm, xqm, page=1, rows=500, sidx=xnm, sord=desc,
          _search=false, nd=<毫秒时间戳>, zd_fzdm=N305005-xs, kcbjdm=""}
   headers: X-Requested-With: XMLHttpRequest
            Referer: https://i.sjtu.edu.cn/cjcx/cjcx_cxDgXscj.html?gnmkdm=N305005
```

- `gnmkdm=N305005` 为功能模块代码(zfsoft 惯例);隐藏字段理论上可纯 HTTP GET 页面后
  正则提取,**不一定需要浏览器**(sjtu-agent 用 Playwright 顺带完成,非硬需求)。
- 响应 JSON `items[]`:`xnm`(学年)/ `xqmmc`(学期名)/ `kch`(课程号)/ `kcmc`(课程名)/
  `cj`(成绩)/ `jd`(绩点)/ `xf`(学分)/ `kcbj`(课程类别)/ `khfsmc`(考核方式)。

### 4. 四站对比(接入优先级参考)

| | i.sjtu.edu.cn(教务) | course.sjtu.plus | share.dyweb | icourse163(MOOC) |
|---|---|---|---|---|
| 接口性质 | 爬出的内部接口(无官方 API) | 官方 API(Bearer key) | 官方 API(JWT) | 爬出的内部 RPC |
| 认证 | `jwxt_cookies` 会话(SSO bounce 获取) | `Authorization: Bearer jc_...` | `Auth: <JWT>` 头 | `STUDY_*` cookies + `csrfKey` |
| 防爬 | 成绩接口需隐藏字段;无 WAF | WAF(`acw_tc`) | 无 | 需 warm-up + 特定 Referer |
| 运行期 | 纯 requests ✅ | 纯 requests ✅ | 纯 requests ✅ | 纯 requests ✅ |
| 获取依赖 | Playwright SSO 一次 | 网页上建 key 即可 | OAuth 一次 | Playwright 登录(独立账号) |
| 合规 | 灰(内部接口) | **干净** | 干净 | 灰(内部 RPC) |

---

## icourse163.org(中国大学MOOC)

> 来源:sjtu-agent v0.20.0 逆向实现(`ddl_checker.py:875-1200`),2026-08-18 整理。
> **独立账号体系**(手机号+密码,非 jAccount);接口为爬出的内部 `.rpc` 端点,无官方 API,灰色接入。

### 1. 认证(独立账号 + cookie 会话)

- **登录**(Playwright,一次性):`www.icourse163.org` 首页 -> 点登录按钮 ->
  等 `reg.icourse163.org` 的 `index_dl2` iframe -> 填**手机号+密码**(`MOOC_USERNAME/PASSWORD`)
  -> 点"登 录" -> 收集 `icourse163.org` 域全部 cookies 存 `icourse_cookies`。
- **关键 cookie**:
  - `NTESSTUDYSI` -- **CSRF key**,每个 RPC 请求都要以 `?csrfKey=<值>` 传递;
  - `STUDY_INFO` / `STUDY_SESS` / `STUDY_PERSIST` -- 登录态(值含引号/特殊字符)。
- **Warm-up(必做,否则全挂)**:调任何受保护 RPC 前,先 `GET https://www.icourse163.org/`
  让服务器把 `STUDY_*` 设到 `.icourse163.org` 域。原因:手动载入 cookie jar 的 `STUDY_*`
  值含特殊字符,不经 warm-up 服务端不下发域级 cookie,requests 就不会带上 -> 服务端判未登录,
  RPC 返回 `result=null`。
- **登录态有效性检测**:warm-up 后检查响应是否下发了 `.icourse163.org` 域的 `STUDY_INFO`;
  没有 = cookie 失效 -> 用账密 Playwright 重登。

### 2. 接口(2 个 RPC,均 POST)

**课程列表** `learnerCourseRpcBean.getMyLearnedCoursePanelList.rpc`:
```
POST https://www.icourse163.org/web/j/learnerCourseRpcBean.getMyLearnedCoursePanelList.rpc?csrfKey=<NTESSTUDYSI>
data:  type=30(全部,与官网"我的课程"一致)  p=<页码从1>  psize=20
       courseType=1(MOOC)| 2(SPOC)   ← 两种类型分别遍历
响应: {code: 0, result: {result: [
         {id: courseId, name, termPanel: {id: termId}, schoolPanel: {shortName}}],
       pagination: {totlePageCount: N}}}
```

**课程章节结构(测验/考试 DDL)** `courseBean.getLastLearnedMocTermDto.rpc`:
```
POST https://www.icourse163.org/web/j/courseBean.getLastLearnedMocTermDto.rpc?csrfKey=<NTESSTUDYSI>
data:   termId=<termId>
headers: Referer: https://www.icourse163.org/learn/<schoolShortName>-<courseId>?tid=<termId>
```
- ⚠️ **Referer 必须指向具体 learn 页**,否则部分账号返回 `result=null`(服务端 anti-bot)。
- 响应 `result -> mocTermDto -> chapters[]`,两级结构:
  - `chapter.quizs[].test`:`{userScore, testScore, deadline(毫秒时间戳), usedTryCount}`;
  - `chapter.lessons[].units[]`(`contentType=5` 为测验单元):`{testScore, deadline, testEndTime}`(旧格式兼容)。
- DDL 提取逻辑:跳过已有分数(`userScore/testScore > 0`)与已过期项,`usedTryCount > 0` 视为已提交。

### 3. 完整调用流程(sjtu-agent `fetch_icourse`)

```
icourse_cookies 建 session(须含 NTESSTUDYSI)
  → warm-up 首页 → 有效? ─否→ Playwright 账密重登 → 再 warm-up
  → 课程列表 RPC(courseType=1/2 分页遍历)
  → 逐课:termId 调章节结构 RPC(带 learn 页 Referer)
  → 解析 quizs/units:过滤已得分/已过期/已提交 → 未完成测验 DDL 列表
```

---

## my.sjtu.edu.cn(jAccount 门户 / 交我办)

> 来源:sjtu-agent v0.20.0(`_core.py` `tool_browse_mysjtu` + `refresh_mysjtu_catalog`),2026-08-18 整理。
> **结论:无直接 API 接口** —— 门户是 Vue SPA,服务内容多为内嵌子系统/iframe,无公开 JSON API,
> sjtu-agent 采用纯 Playwright 浏览器自动化。

### 1. 访问方式(两个工具,均 Playwright)

**服务浏览** `tool_browse_mysjtu`(`_core.py:2971`):
1. 注入 `jaccount_cookies`(域 `.sjtu.edu.cn` + `jaccount.sjtu.edu.cn`)跳过登录;
2. 先查本地**服务目录缓存**,命中则按任务描述直接跳转对应服务 URL,省多级导航;
3. 可选操作 `click:<文本>` / `goto:<url>` / `search:<关键词>`(注入搜索框回车);
4. `page.evaluate` 提取主内容区文本返回模型。
- 防 SSRF:`_validate_mysjtu_url` 只放行 `*.sjtu.edu.cn`。

**服务目录爬取** `refresh_mysjtu_catalog`(`_core.py:1426`):
- 打开 `my.sjtu.edu.cn` 首页 → 点击各分类(`.type-item-text`)→ **从 Vue 组件内部属性
  提取服务数据**(`el.__vue..._props.app` -> `{name, uri, id}`),无需逐页点击;
- 结果(服务名 + URL + 分类)缓存到本地,供 `tool_browse_mysjtu` 快速跳转。

### 2. 与教务(i.sjtu.edu.cn)的差异

| | my.sjtu.edu.cn(门户) | i.sjtu.edu.cn(教务) |
|---|---|---|
| 系统 | Vue SPA 门户(交我办) | 正方教务风格 |
| 接口 | **无**(纯浏览器自动化) | 有内部 AJAX(课表/成绩) |
| 运行期 | 每次都要 Playwright | 拿到 cookie 后纯 requests |
| 可移植性 | 差(DOM 依赖,脆弱) | 较好(固定 URL+参数) |
| 合规 | 灰(自动化操作门户) | 灰(内部接口) |

> 接入建议:my.sjtu.edu.cn 门户**不适合程序化集成**(无接口、DOM 频繁变动);
> 若有门户业务需求,以 i.sjtu.edu.cn 的教务接口 + course.sjtu.plus 官方 API 为主。
