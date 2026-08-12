# Architecture: Markdown Rendering Performance (Phase 0 — Harness)

本文描述按 `prompts/markdown.md` 实施的 WebGUI markdown 渲染性能优化。范围按
规格第 41 节限定为 **Phase 0-3**，本文件先记录 Phase 0（Performance Harness），
后续 Phase 实现时在同一体系下追加。

## 目标

用可复现的测量取代主观感受。Harness 必须回答（markdown.md §3.1）：
- markdown parse / KaTeX render / 一次 streaming update 各花多久；
- 一条回答期间 render 多少次、累计 re-parse 多少字符（parse amplification）；
- 是否出现 >50ms 的 Main Thread long task；
- 首屏加载了多少 JS/CSS/font（冷/热两种）。

## 关键决策

1. **测量真实渲染代码**。harness 的浏览器 bundle（`perf/browser/perf-bundle.js`）
   由 esbuild 从 `perf/browser/perf-entry.js` 构建，直接 `import` 生产模块
   `app/webgui/lib/markdown.js`——不是重新实现，也不是拷贝。这样测到的就是
   UI 实际跑的那份代码。
2. **零生产开销埋点**。`markdown.js` 暴露 `perfHooks`（回调默认 null），调用点
   只有一个 truthy 判断。`perf-entry.js` 注入计数器，产出 render_count /
   parsed_chars / parse_amplification。
3. **Playwright + 系统 Chrome，不下载浏览器**。`perf/runner/browser.mjs` 用
   `chromium.launch({ executablePath: "/usr/bin/google-chrome" })`（可用
   `PERF_CHROME` 覆盖）。所有 CPU/stream 基准走 `file://` 加载 perf-page.html，
   通过 `page.evaluate()` 驱动 `window.perfHarness`，无需起服务、结果确定。
4. **Load 指标走真实 SPA**。`--load` 时子进程拉起 `python -m app.webserver`，
   用 Resource Timing API 读 `app.js`/`katex.css` 字节数与 `first_ui_render_ms`；
   `app.jsx` 挂载时打一个 `performance.mark("app-mounted")`（一行，零开销）。
5. **正确性 = final HTML sha256 快照**（markdown.md §10）。intermediate streaming
   状态允许随优化变化，但最终 HTML 必须逐字节一致；`malformed-stream` 额外要求
   中间态不抛异常且 final 与快照一致。

## 数据流

```
perf/fixtures/*.md ──┐
perf/stream/*.json ──┤
                     ▼
          perf/browser/perf-page.html  (file://)
                     │  window.perfHarness.runSingle / runStream / render
                     ▼
          perf/runner/browser.mjs  (Playwright, page.evaluate)
                     ▼
          perf/latest.json  ──compare──▶  perf/baseline/baseline.json (committed)
                     │
                     └─report──▶  §35 dashboard
```

## 关键文件

| 文件 | 职责 |
| --- | --- |
| `perf/fixtures/*.md` | 8 个 workload：plain-short / markdown-medium(10KB) / markdown-large(50KB) / code-heavy / math-heavy(70 公式) / mixed-heavy(真实风格) / links-heavy / malformed-stream，外加 `conversation.json`(240 条消息) |
| `perf/stream/*.json` | 10-tps / 30-tps / burst 三种 token 节奏，chunk 刻意切分单词与公式 |
| `perf/browser/perf-page.html` | 加载 `perf-bundle.js`，状态回显 |
| `perf/browser/perf-entry.js` | esbuild 入口：import 真实 `markdown.js`、注入 `perfHooks` 计数器、注册 longtask/LoAF 观察器、暴露 `window.perfHarness` |
| `perf/runner/browser.mjs` | Playwright 运行器：单次渲染 + 流式回放 + 正确性哈希 + 冷/热 load；`--baseline` 写 baseline |
| `perf/runner/compare.mjs` | baseline vs latest，§36 阈值 + §7 预算，FAIL 时 exit 1 |
| `perf/runner/report.mjs` | §35 dashboard（Before/After） |
| `scripts/build-perf.sh` | esbuild 打包 perf-entry → perf-bundle（gitignored，每次运行自动重建） |
| `app/webgui/lib/markdown.js` | 新增 `perfHooks` / `setPerfHooks`（唯一生产代码改动） |
| `app/webgui/app.jsx` | 新增 `performance.mark("app-mounted")`（唯一生产代码改动） |

## 指标（对应 markdown.md §6-§8）

- `markdown_render_ms`：单次 `renderAssistantMarkdown`（每次迭代前清缓存，测冷渲染真实成本），warmup×5 + measure×30，输出 p50/p95/p99/max。
- `stream_update_ms`：流式回放中每一步 `renderAssistantMarkdown(buffer,{streaming:true})` 的耗时分布。
- `render_count` / `parsed_chars` / `parse_amplification`：由 `perfHooks.onMarkdownRender` 累计。
- `long_task_count` / `max_long_task_ms`：`PerformanceObserver("longtask")`。
- long-animation-frame 计数/最大时长：`PerformanceObserver("long-animation-frame")`（Chrome 144 支持）。
- load：`initial_js_bytes` / `initial_css_bytes` / `katex_css_bytes` / `katex_font_requests` / `initial_request_count` / `first_ui_render_ms`（冷 = 新 context，热 = 二次导航）。

## 基线（baseline.json，2026-08-11 捕获，git 931d836）

- COLD：initial_js **721KB**、katex_css **360KB**、2 font requests、52 请求、first_ui_render **290ms**；WARM：74ms。
- stream：p95 ≈ 0.6-0.9ms / flush，**parse_amplification ≈ 48.1x**（86 次 render 累计解析 ~22KB / 输入 ~465 字符）。
- 单次渲染 p95：math-heavy **26.7ms**（KaTeX 主导，超 §7 预算 10ms）、markdown-large 13.5ms、code-heavy ~10ms、plain-short 0.2ms。
- 正确性：8 fixtures final-HTML sha256 已入 baseline；malformed-stream 中间态不抛且 final 一致。

## 预算与阈值（compare 门控）

- §7 预算：stream p95<16ms、p99<30ms、单次 parse<10ms、单次 math<10ms、long task≈0。
- §36 阈值：stream p95 +15% warn / +25% fail；parse_amplification +20% fail；initial_js +30KB warn；正确性任何不一致 fail。

## 阶段门控结论（供后续 Phase）

- **stream 放大 48.1x**：Phase 2（render batching）有明确的数据理由。
- **math-heavy p95 26.7ms 超预算**：Phase 3（仅完整公式渲染 + KaTeX cache）有明确目标。
- **KaTeX JS/CSS 全在首屏**：Phase 1 的 lazy 目标有明确 baseline。

---

# Phase 1 — Bundle / Load Optimization + KaTeX 懒加载

## 目标（markdown.md §11-§14）

降低首屏 JS/CSS/font 成本，不改变 renderer architecture。规格 §11.1（固定
instance）在 Phase 0 已满足；本阶段核心是 **KaTeX code-splitting（§13）** +
规则测量（§12）。

## 架构决策

1. **KaTeX 独立 chunk**。`app/webgui/lib/katex-chunk.js`（271KB ESM）由
   `app/webgui/lib/katex-entry.js` + `scripts/build-katex-chunk.sh` 构建并提交。
   `markdown.js` 不再静态 import `@mdit/plugin-katex`，改为检测到公式时
   动态 `import("/static/katex-chunk.js?v=<版本>")`。

   esbuild 关键约束（已实证）：**IIFE 下动态 import 字面量会报解析错误**，
   运行时派生的 URL 表达式则被保留为浏览器原生 `import()`。版本号从
   `document.querySelector('script[src*="app.js"]').src` 的 `?v=` 解析——
   Server.py 已对 app.js 打版本号，因此 chunk 的 cache-busting 与 HTML 资源一致，
   且 `_assetVersion()` mtime 元组加入 katex-chunk.js 保证 chunk 变更时版本 bump。

2. **懒加载期间的降级渲染**。`renderAssistantMarkdown` / `renderPreviewMarkdown`
   在 `!mathReady && detectMath(source)` 时：
   - fire-and-forget 触发 `activateMathPlugin()`；
   - 本帧用无插件实例渲染（`$...$` 显示为字面量），**不入缓存**（避免降级
     HTML 永久驻留）；
   - `whenMathReady(cb)` 在插件就绪后触发，app.jsx 用它 bump `mathTick` 状态，
     一次性重渲染已完成消息（`MemoizedStep` 因 `mathTick` prop 变化而重渲染一次）。

3. **KaTeX CSS 懒注入**。`index.html` 删除 eager `<link katex.css>`；首次公式检测
   时 JS 注入带版本号的 `<link rel="stylesheet" href="/static/katex.css?v=...">`。

4. **Node/测试路径解耦**。浏览器 chunk URL 在 Node 不可解析，因此暴露
   `activateMathWithModule(mod)` 接受已导入的插件模块；测试与 perf harness
   直接传真实 `@mdit/plugin-katex`。生产路径完全不用它。

5. **§12 linkify 测量**。`markdown.js` 模块加载时读可选的
   `window.__MD_BENCH__.linkify`（默认 true，生产无影响）；`perf-page.html?linkify=0`
   触发关闭，`npm run perf:linkify` 对比 links-heavy + markdown-medium。

## 收益（vs Phase 0 baseline）

| 指标 | Phase 0 | Phase 1 | Δ |
| --- | --- | --- | --- |
| initial_js_bytes | 721KB | **455KB** | -37% |
| initial_css_bytes | 538KB | **178KB** | -67% |
| first_ui_render_ms | 290ms | **215ms** | -26% |
| 请求数 | 52 | **11** | -79% |
| correctness | 8 快照 | 全部一致 | PASS |

## linkify 决策

两轮测量矛盾（off: +13.6% 慢 / -21.0% 快），噪声主导（§36 警告）。
**KEEP linkify:true**——无明确收益 + 功能价值（裸 URL 可点击）。

## 端到端验证

Playwright + 真实 webserver：
- 无公式页面：head 无 katex.css、不请求 chunk/CSS；
- 懒路径：字面量 → CSS 注入 → chunk 就绪 → 真实 KaTeX。


---

# Phase 2 — Streaming Render Batching + Completed-Message Freeze

## 目标（markdown.md §15-§18）

降低 render_count 与 parse_amplification。dispatch 层 RAF 批处理（app.jsx
queueText/flushText）在 Phase 0 已存在；本阶段在**渲染调度**上加间隔节流，
并由 harness 决定 interval（§16"不要提前决定最佳值，让 Harness 决定"）。

## 实现

`app.jsx` streaming 循环内：

```
token → queueText → scheduleFlush(RAF)
                        │
                  距上次渲染 < STREAM_RENDER_INTERVAL_MS?
                        │
                   ┌────┴────┐
                  yes       no
                   │         │
              coalesce   实际 render
              到下一帧    (lastFlushMs=now)
```

- `STREAM_RENDER_INTERVAL_MS = 32`（模块常量，由 `npm run perf:batch` 数据选定）。
- **terminal 事件不节流**：tool_call / tool_result / done / 循环收尾 / finally
  走 `flushTextNow()` 同步渲染。
- 注意：`requestAnimationFrame(flushText)` 会把时间戳作为首参传入，因此不能用
  位置参数区分 force——改为 `scheduleFlush` / `flushTextNow` 两个函数。

## harness 建模

`runStream(chunks, {renderIntervalMs})` 用模拟时钟：`clock += delayMs`，仅当
`clock - lastRenderAt >= interval` 才渲染，末尾补一次 terminal flush——镜像
app.jsx 的真实调度。`npm run perf:batch` sweep 0/16/32/50ms。

## 数据决策

| interval | burst render_count | burst amplification |
| --- | --- | --- |
| 0 | 86 | 48.1x |
| 16 | 44（-49%） | 24.3x |
| **32** | **23（-73%）** | **12.8x** |
| 50 | 23（-73%） | 12.8x |

选 32ms：burst -73%、amplification -73%（§18 成功标准），延迟仅 +16ms 最坏。

## 停止条件（§40）

stream p95 0.7ms（<8ms）、long tasks = 0 → **Phase 4 增量解析器不实施**。
后续瓶颈是 KaTeX 单次渲染（math-heavy p95 26.7ms）→ Phase 3。

---

# Phase 3 — Only-Complete-Math Rendering + KaTeX LRU Cache

## 目标（markdown.md §19-§22）

- §19.1：未闭合公式不得反复执行 KaTeX parse → error → fallback；
- §21：KaTeX `renderToString` 结果做有界 LRU 缓存（key = latex + displayMode + options）；
- §22：`incomplete_math_render_count = 0`（目标），`math_cache_hit_rate` 观察。

## 关键实证（推翻规划假设）

Plan 阶段假设"完整 block math token 以 \n 结尾"——**实测被击穿**：流式内容末尾
带 \n 时，未闭合 `$$` 的 token content 也以 \n 结尾。权威判定改为**源码级状态机**
（§19.1），在 markdown-it 解析**之前**判断。

另一实证：唯一产生 katex-error 的不完整情况是**未闭合 `$$` block**；未闭合
`$` / `\(` / `\[` 不产生 math token，无错误。

## 数据流

```
source ──▶ scanMath() ── 有未闭合 $$ ──▶ neutralizeIncompleteMath(起始 $$ → \$\$)
              │                                   │
              │ 无                               markdown.render（原始 latex，不缓存）
              ▼
        markdown.render
              │
        math_block / math_inline token
              │
        installMathRendererWrappers: cache.get(d|latex / i|latex)
              │  miss
              ▼
        katex.renderToString → cache.set
```

## 实现要点

1. **scanMath 状态机**：TEXT / INLINE_MATH / BLOCK_MATH / CODE(fence) /
   INLINE_CODE。反引号仅在同行有闭合反引号时进入 INLINE_CODE——未闭合 `` ` ``
   是字面量（与 markdown-it 一致），否则会吞掉后续 ``` 围栏（malformed-stream
   实测 bug）。
2. **中性化只动起始 $$**：完整公式照常；结果不入缓存，block 闭合后下个 flush
   渲染真公式。
3. **包装器在 .use() 之后安装**：继承 @mdit/plugin-katex 的宏/选项/错误处理，
   不重实现 KaTeX。缓存键 `d|latex` / `i|latex`（block content 含尾 \n，键自洽）。
4. **harness 指标**：runStream 报告 math_render_count / incomplete count /
   math_cache_hit_rate / katex_total_ms / katex_p95。

## 数据

| 指标 | Phase 2 | Phase 3 |
| --- | --- | --- |
| stream p95 | 0.7ms | **0.2ms** |
| incomplete_math_render_count | —（每次 flush 都 error） | **7（全中性化，未调 KaTeX）** |
| math_cache_hit_rate | — | 100%（warm） |
| 正确性 | 8 快照 | 8/8 一致 |

## 工具修复

- compare：绝对差 <1ms 视为噪声（mixed-heavy 2.5ms 量级 ±30% run 摆动）。
- bundleStale：纳入 markdown.js / math-cache.js 依赖（否则陈旧 perf-bundle）。

---

# Phase 4-6 重新评估（数据门控，不实施）

规格 §40/§41 要求"优化被测量到的瓶颈，而非假设的瓶颈"。重新度量三项：

| Phase | 门控依据 | 实测 | 结论 |
| --- | --- | --- | --- |
| 4 增量解析 | §40: p95<8ms 则不要做 | stream p95 0.2ms，parse CPU 极低 | **不做** |
| 5 Worker | §30: 仅当主线程阻塞 | streaming long tasks = 0 | **不做** |
| 6 虚拟化 | §32: 100+ 消息掉帧 | scroll p95 0.5ms @960msgs，平缓 | **不做** |

Phase 6 新测量（`perf:conversation`）：240/480/960 条消息真实 DOM 滚动，
scroll p95 0.5/0.1/0.1ms（预算 16ms），long task 固定 1 个（首次布局，
不随规模增长）。附带发现一次性渲染全会话约 67-114ms，但非逐帧、真实 SPA
按需渲染不会整体急切渲染。
