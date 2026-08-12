# API Reference: Markdown Rendering Performance (Phase 0 — Harness)

本文记录 markdown 渲染性能工作新增/修改的公开 API。Phase 0 只加了性能
harness 相关接口；生产渲染 API（`renderAssistantMarkdown` 等）签名不变。

## 生产代码（app/webgui/lib/markdown.js）

### `perfHooks` (object)

性能回调注册表，默认全 `null`（生产零开销，调用点仅一次 truthy 判断）。

| 字段 | 签名 | 触发时机 |
| --- | --- | --- |
| `onMarkdownRender` | `(sourceLen: number, ms: number, mode: "stream"\|"cache-miss") => void` | 每次实际调用 `markdown.render` 之后 |
| `onCacheHit` | `() => void` | 命中 `assistantCache`/`previewCache` |
| `onKatex` | `(latex: string, ms: number, displayMode: boolean) => void` | 预留：Phase 3 包装 math rule 后触发 |
| `onIncompleteMath` | `(latex: string) => void` | 预留：Phase 3 未闭合公式判定 |
| `onMathReady` | `() => void` | 预留：Phase 1 懒加载 KaTeX 就绪 |

### `setPerfHooks(hooks: Partial<PerfHooks>) => void`

合并写入回调（只覆盖给定键）。返回 `void`。

## 浏览器 harness（perf/browser/perf-page.html 上的 window.perfHarness）

由 `perf-entry.js` 暴露，供 `runner/browser.mjs` 经 `page.evaluate` 调用。

| 方法 | 参数 | 返回 |
| --- | --- | --- |
| `reset()` | — | 清空两个 markdown 缓存并重置计数器 |
| `runSingle(source: string)` | markdown 源码 | `{ markdown_render_ms:{count,mean,p50,p95,p99,max}, input_chars, long_task_count, max_long_task_ms, long_animation_frame_count, max_frame_duration_ms }` |
| `runStream(chunks: {chunk:string,delayMs?:number}[])` | 流式 chunk 数组 | `{ stream_update_ms:{...}, render_count, parsed_chars, input_chars, parse_amplification, math_render_count, incomplete_math_render_count, long_task_count, max_long_task_ms, ... }` |
| `render(source: string)` | markdown 源码 | 渲染后的 HTML 字符串（正确性快照用） |
| `renderStreamSteps(chunks)` | chunk 数组 | `{ steps: string[], final: string }`（malformed-stream 逐步断言） |

## Node runner（CLI）

### `node perf/runner/browser.mjs [--baseline] [--load]`

- 默认：跑全部 fixtures + stream workloads + 正确性，写 `perf/latest.json`。
- `--baseline`：同时写 `perf/baseline/baseline.json`（提交物）。
- `--load`：额外拉起 `python -m app.webserver` 测冷/热加载（`npm run perf` 已默认带）。
- 环境变量：`PERF_CHROME` 覆盖 Chrome 路径（默认 `/usr/bin/google-chrome`）。
- 退出码：0 成功；1 失败。

### `node perf/runner/compare.mjs`

对比 baseline vs latest，按 §36 阈值输出 PASS/WARN/FAIL；任一 FAIL 时退出码 1。

### `node perf/runner/report.mjs`

输出 §35 性能 dashboard（Before/After 表格）。

## 构建脚本

- `scripts/build-perf.sh`：esbuild 打包 `perf/browser/perf-entry.js` →
  `perf/browser/perf-bundle.js`（IIFE/minify/es2020，gitignored，运行前自动重建）。

## package.json scripts

| script | 命令 |
| --- | --- |
| `build:perf` | `bash scripts/build-perf.sh` |
| `perf` | `node perf/runner/browser.mjs --load` |
| `perf:baseline` | `node perf/runner/browser.mjs --baseline --load` |
| `perf:compare` | `node perf/runner/compare.mjs` |
| `perf:report` | `node perf/runner/report.mjs` |

## 生产代码改动清单（Phase 0，零行为变化）

- `app/webgui/lib/markdown.js`：`renderWithCache`/`renderAssistantMarkdown` 内增加
  `perfHooks` 调用点；新增 `perfHooks` + `setPerfHooks` 导出。
- `app/webgui/app.jsx`：App 挂载 effect 增加 `performance.mark("app-mounted")`。
- 渲染输出与既有行为完全一致（13 个 webgui 单元测试全绿）。

---

# Phase 1 新增 API（KaTeX 懒加载）

## app/webgui/lib/markdown.js

### `whenMathReady(callback: () => void) => void`

注册回调，KaTeX 插件就绪后立即触发；若已就绪则同步调用。WebGUI 用它 bump
`mathTick` 重渲染已完成公式消息。

### `activateMathPlugin() => Promise<void>`

浏览器懒加载路径：注入 katex.css，动态 `import("/static/katex-chunk.js?v=…")`，
将 `@mdit/plugin-katex` 安装到共享 markdown-it 实例。幂等（已就绪直接 resolve）。

### `activateMathWithModule(mod: { markdownItKatex: object }) => void`

Node/测试路径：接受已导入的插件模块并安装（浏览器 chunk URL 在 Node 不可解析）。
测试文件 `webgui_lib.test.mjs` 在 `test.before` 用它激活。

### `window.__MD_BENCH__`（可选，仅 benchmark）

`markdown.js` 模块加载时读取 `window.__MD_BENCH__.linkify`（boolean）覆盖
linkify 开关。生产不设置该全局，行为不变。`perf-page.html?linkify=0` 触发关闭。

## app/webgui/lib/katex-entry.js

### `export { katex as markdownItKatex }`

KaTeX chunk 的唯一导出。`scripts/build-katex-chunk.sh` 打包为
`app/webgui/katex-chunk.js`（ESM，271KB），由 markdown.js 动态 import。

## 构建 / 守卫

- `scripts/build-katex-chunk.sh`：katex-entry → katex-chunk.js（ESM/minify/es2020）。
- `scripts/check-webgui-bundle.sh`：新增 `katex-chunk.js` cmp 守卫。
- package.json：`build:katex-chunk`、`perf:linkify` 脚本。
- `app/webserver/Server.py`：`_assetVersion()` 资产元组加入 `katex-chunk.js`。

## CLI

### `npm run perf:linkify`

§12 linkify on/off 对比（links-heavy + markdown-medium 单次 p95），输出
KEEP/DISABLE 判定（改进阈值 15%）。

---

# Phase 2 新增 API（streaming batching）

## app/webgui/app.jsx

### `STREAM_RENDER_INTERVAL_MS`（模块常量 = 32）

Streaming 渲染合并间隔。`scheduleFlush`（RAF + 间隔 coalesce）负责常规 token
渲染；`flushTextNow` 供 tool_call / tool_result / done / 循环收尾 / finally 使用
（terminal 事件即时渲染，不节流）。值由 `npm run perf:batch` 数据选定
（burst render_count -73%）。

## perf/browser/perf-entry.js

### `runStream(chunks, { renderIntervalMs = 0 })`

新增第二个参数 `{renderIntervalMs}`：按模拟时钟（`clock += delayMs`）在
`clock - lastRenderAt >= interval` 时才渲染并更新 `lastRenderAt`，末尾补一次
terminal flush。`renderIntervalMs=0` 为逐 chunk 基线（backward compatible）。

## CLI

### `npm run perf:batch`

§16 interval sweep：对 10-tps / 30-tps / burst 三个 workload 各跑
0/16/32/50ms，输出 render_count / parse_amplification / p95 表；按 burst
render_count 降幅 ≥50% 的**最小 interval** 推荐 `STREAM_RENDER_INTERVAL_MS`。

## perf/runner/compare.mjs

### 噪声地板

baseline 与 latest 的**绝对差 <1ms** 时跳过百分比门控（标记 `noise band <1ms`）。
§36 明确测量噪声主导：亚毫秒 fixture 的 0.1ms 摆动即 +50%，2.5ms 量级
mixed-heavy 的 0.8ms run 间摆动即 +32%，均非回归。

---

# Phase 3 新增 API（complete-math + KaTeX cache）

## app/webgui/lib/math-cache.js（新模块）

### `scanMath(source) => { hasMath, incompleteBlock, blockOpenIdx }`

§19.1 源码级状态机（TEXT / INLINE_MATH / BLOCK_MATH / CODE / INLINE_CODE）。
保守判定：未闭合 `` ` `` 按字面量（同行无闭合反引号）、``` fence 感知。
`incompleteBlock=true` 表示存在未闭合 `$$...$$` 至 EOF（唯一会产生
katex-error 的不完整情况）。

### `neutralizeIncompleteMath(source, openIdx) => string`

把 `openIdx` 处的起始 `$$` 转义为 `\$\$`，使插件渲染原始 latex。

### `createKatexCache(limit = KATEX_CACHE_LIMIT) => { get, set, clear, size }`

有界 LRU（get 触摸置 MRU，超限淘汰最旧）。`KATEX_CACHE_LIMIT = 300`。

### `installMathRendererWrappers(md, hooks, cache) => void`

包装 `math_block` / `math_inline` renderer rules：缓存键 `d|latex` / `i|latex`
（§21），命中返回缓存 HTML；未命中调原 rule（katex.renderToString）并写缓存。
hooks：`onKatex(latex,ms,displayMode)`、`onMathCacheHit`、`onMathCacheMiss`。

## markdown.js

### `perfHooks.onMathCacheHit` / `onMathCacheMiss`（新字段）

KaTeX 缓存命中/未命中计数（区别于消息 HTML 缓存的 `onCacheHit`）。

### renderAssistantMarkdown / renderPreviewMarkdown（行为变化）

存在未闭合 `$$` 时先中性化再渲染（原始 latex、不缓存、触发
`onIncompleteMath`），不再产生 katex-error span。

### clearMarkdownCaches

同时清空 KaTeX LRU 缓存。

## perf/browser/perf-entry.js — runStream 新增输出

`math_render_count`、`incomplete_math_render_count`、`math_cache_hit_rate`、
`katex_total_ms`、`katex_p95`。



