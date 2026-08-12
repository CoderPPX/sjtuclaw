# Agent Markdown 渲染性能优化方案

## 1. 背景

当前 Agent 前端使用：

```text
LLM Stream
    ↓
Markdown
    ↓
markdown-it
    ↓
KaTeX
    ↓
HTML / DOM
```

当前优化目标不是替换 `markdown-it` 或 KaTeX，而是减少以下开销：

1. 首屏加载 `markdown-it + KaTeX + CSS + fonts` 的成本。
2. LLM streaming 过程中对完整 Markdown 的重复解析。
3. KaTeX 对未完成公式和重复公式的重复渲染。
4. 已完成消息被无意义地重新 render。
5. 长回复导致的 Main Thread blocking。
6. 长会话积累大量 DOM 后产生的布局、绘制和内存压力。

`markdown-it` 本身已经针对高性能解析设计，并提供 token stream、独立 block/inline parser 和可关闭的 rules，因此第一优先级不应该是手写 parser，而应该减少调用次数与输入规模。

KaTeX 同样已经针对同步快速排版设计，并支持直接 `render()` 或 `renderToString()`；因此重点应该是避免不必要的 KaTeX 调用，而不是替换 KaTeX。

---

# 2. 总体原则

优化按照以下顺序进行：

```text
Phase 0
Performance Harness
        ↓
Phase 1
Bundle / Load Optimization
        ↓
Phase 2
Streaming Render Batching
        ↓
Phase 3
KaTeX Optimization
        ↓
Phase 4
Incremental Markdown Rendering
        ↓
Phase 5
Worker / Virtualization
```

每个 Phase 必须满足：

```text
Baseline
   ↓
Implement
   ↓
Benchmark
   ↓
Correctness Test
   ↓
Compare
   ↓
Keep / Revert
```

禁止仅凭 DevTools 主观感受判断优化效果。

---

# 3. Phase 0：Performance Harness

这是整个优化工作的前置条件。

## 3.1 Harness 目标

Harness 必须回答：

```text
Markdown parse 花多久？

KaTeX render 花多久？

一次 streaming update 花多久？

一条完整回答期间 render 多少次？

总共重新 parse 了多少字符？

是否出现 >50ms Main Thread task？

首屏到底加载了多少 JS/CSS/font？

长会话 DOM 是否成为瓶颈？
```

浏览器原生 `performance.mark()` / `performance.measure()` 可以记录高精度阶段耗时，而 `PerformanceObserver` 可以统一收集 measurement 和性能事件。

Chrome 中还可以通过 `longtask` 或 Long Animation Frames 检测明显阻塞 UI 的工作；Long Task 的定义阈值为 50ms。

---

## 3.2 Harness 目录

建议：

```text
perf/
├── fixtures/
│   ├── plain-short.md
│   ├── markdown-medium.md
│   ├── markdown-large.md
│   ├── code-heavy.md
│   ├── math-heavy.md
│   ├── mixed-heavy.md
│   ├── malformed-stream.md
│   └── conversation.json
│
├── stream/
│   ├── 10-tps.json
│   ├── 30-tps.json
│   └── burst.json
│
├── browser/
│   ├── perf-page.html
│   └── perf-runtime.ts
│
├── runner/
│   ├── playwright.ts
│   ├── compare.ts
│   └── report.ts
│
├── baseline/
│   └── baseline.json
│
└── README.md
```

---

# 4. Benchmark Fixtures

至少维护以下 workload。

| Fixture            | 内容                     | 主要测试                 |
| ------------------ | ---------------------- | -------------------- |
| `plain-short`      | 1~2 KB 普通文本            | 基础开销                 |
| `markdown-medium`  | 10 KB Markdown         | markdown-it          |
| `markdown-large`   | 50 KB Markdown         | 长回复                  |
| `code-heavy`       | 多个大型 code fence        | parser + highlighter |
| `math-heavy`       | 50~100 个公式             | KaTeX                |
| `mixed-heavy`      | Markdown + code + math | Agent 真实 workload    |
| `malformed-stream` | 未闭合 fence/math         | streaming            |
| `conversation`     | 100+ messages          | 长会话                  |

`mixed-heavy` 应尽可能来自真实 Agent 输出，而不是完全人工生成。

---

# 5. Streaming Workload

不能只 benchmark：

```ts
md.render(fullText);
```

Agent 最重要的是模拟真实 token stream。

例如：

```text
10 token/s
30 token/s
100 token/s burst
```

测试数据：

```text
chunk 1: "## Att"
chunk 2: "ention"
chunk 3: "\n\nThe formula"
chunk 4: " is $$"
chunk 5: "\\frac{QK"
chunk 6: "^T}{"
chunk 7: "\\sqrt d}"
chunk 8: "$$"
```

特别覆盖：

````markdown
**unfinished

`unfinished

```cpp
unfinished

$$
\frac{x

| table |
| ---
````

因为最终 Markdown 正确不代表 streaming 中间状态正确。

---

# 6. Harness Metrics

## 6.1 核心 CPU Metrics

记录：

```text
markdown_parse_ms
markdown_render_ms
katex_render_ms

stream_update_ms_p50
stream_update_ms_p95
stream_update_ms_p99

total_parse_ms
total_katex_ms
total_render_ms
```

Instrumentation：

```ts
performance.mark("markdown-start");

const html = md.render(source);

performance.mark("markdown-end");

performance.measure(
  "markdown-render",
  "markdown-start",
  "markdown-end"
);
```

---

## 6.2 Streaming Amplification

这是非常重要的指标。

记录：

```text
input_chars
parsed_chars
render_count
```

计算：

```text
parse_amplification =
    parsed_chars / input_chars
```

例如最终回答：

```text
20 KB
```

但 streaming 过程中累计：

```text
1 KB
2 KB
3 KB
...
20 KB
```

实际 parse：

```text
210 KB
```

则：

```text
parse_amplification = 10.5x
```

Phase 2/4 的核心目标就是降低这个值。

---

# 7. UI Responsiveness Metrics

Harness 同时记录：

```text
long_task_count
max_long_task_ms

long_animation_frame_count
max_frame_duration_ms
```

初始建议预算：

```text
stream update p95 < 16 ms

stream update p99 < 30 ms

single markdown parse < 10 ms

single math render < 10 ms

long task (>50 ms) ≈ 0
```

这些值是项目初始 performance budget，不是 Web 标准要求，后续应该根据目标设备调整。

---

# 8. Load Metrics

记录：

```text
initial_js_bytes
initial_css_bytes

markdown_chunk_bytes
katex_chunk_bytes

katex_font_requests

initial_request_count

first_ui_render_ms
renderer_ready_ms
```

必须分别测试：

```text
Cold Load
Warm Load
```

避免浏览器缓存掩盖 KaTeX/font 加载成本。

---

# 9. Browser Harness

建议使用：

```text
Playwright
+
Chromium
+
Performance API
```

Playwright 的 `page.evaluate()` 可以直接在浏览器上下文执行代码并取得测量结果，因此非常适合自动运行 renderer benchmark。

基本结构：

```ts
const result = await page.evaluate(async fixture => {
  return window.perfHarness.run(fixture);
}, fixture);
```

每个 workload：

```text
warmup × 5

measure × 30
```

输出：

```json
{
  "fixture": "mixed-heavy",
  "markdown": {
    "p50": 3.1,
    "p95": 4.8,
    "p99": 6.2
  },
  "stream": {
    "p50": 2.9,
    "p95": 9.4,
    "p99": 18.1
  },
  "longTasks": 2,
  "renderCount": 1834,
  "parseAmplification": 37.2
}
```

不要只保存平均值。

至少保存：

```text
median
p95
p99
max
```

---

# 10. Correctness Harness

性能优化必须同时维护：

```text
performance tests
+
correctness tests
```

建立：

```text
fixtures
   ↓
baseline renderer
   ↓
normalized HTML
   ↓
snapshot
```

然后每个优化版本验证：

```text
optimized_final_html
        ==
baseline_final_html
```

需要重点测试：

```text
nested list
blockquote
table
link
inline code
code fence
inline math
block math
escaped $
escaped `
unfinished math
unfinished code fence
math inside list
code containing $
```

---

# 11. Phase 1：低风险 Load Optimization

目标：

```text
降低首屏 JS/CSS/font 成本
```

不改变 renderer architecture。

---

## 11.1 固定 markdown-it Instance

不要：

```ts
function renderMarkdown(src) {
  const md = new MarkdownIt(options);
  return md.render(src);
}
```

改成：

```ts
const md = new MarkdownIt(options);

function renderMarkdown(src) {
  return md.render(src);
}
```

另外不要在运行期间不断修改 markdown-it configuration。官方文档明确建议，为获得最佳性能，不要动态修改同一个实例的 options；不同配置应创建不同实例。

---

# 12. 裁剪 markdown-it Rules

只开启 Agent 实际需要的功能。

例如：

```ts
const md = new MarkdownIt({
  html: false,
  linkify: false,
  typographer: false,
});
```

如果不需要：

```text
HTML
smartquotes
linkify
```

就不要打开。

markdown-it 的 block、inline、core rules 都可以独立 enable/disable。

必须通过 Harness 判断收益，不要假设 rule 越少一定产生显著改善。

---

# 13. KaTeX Code Splitting

如果当前：

```ts
import katex from "katex";
import "katex/dist/katex.css";
```

意味着没有公式的用户也需要承担相关资源成本。

目标改为：

```text
Normal conversation
      ↓
no KaTeX

first math block
      ↓
load KaTeX chunk
```

KaTeX 官方 Browser 文档本身也建议延迟脚本执行来改善页面加载，并明确指出字体文件属于额外资源。

实现方式由 bundler 决定，例如：

```ts
let katexPromise: Promise<typeof import("katex")> | null = null;

function loadKatex() {
  return katexPromise ??= import("katex");
}
```

注意：

```text
markdown-it renderer 是同步的
```

因此不要直接尝试：

```ts
md.renderer.rules.math = async ...
```

更合理的是：

```text
Markdown
   ↓
Math placeholder
   ↓
MathBlock
   ↓
lazy KaTeX
```

或者在确认消息存在数学内容时提前 preload KaTeX。

---

# 14. Phase 1 Gate

完成 Phase 1 后必须重新运行：

```text
cold-load
warm-load
plain-short
markdown-medium
mixed-heavy
```

目标：

```text
initial_js_bytes ↓

first_ui_render_ms ↓

无公式页面：
katex JS 不进入 initial critical path
```

如果 bundle 明显下降但首屏指标没有变化，记录结果，但不要继续为 bundle size 本身投入大量复杂度。

---

# 15. Phase 2：Streaming Render Batching

这一阶段通常是第一项高收益优化。

当前可能是：

```text
token
 ↓
setState
 ↓
markdown-it.render(full message)
 ↓
DOM
```

例如 2000 个 chunks：

```text
2000 × full markdown parse
```

应改成：

```text
token stream
     ↓
buffer
     ↓
render scheduler
     ↓
Markdown renderer
```

---

# 16. Token != Render

不要：

```ts
onToken(token) {
  text += token;
  render(text);
}
```

改：

```ts
onToken(token) {
  buffer += token;
  scheduleRender();
}
```

例如：

```ts
function scheduleRender() {
  if (scheduled) return;

  scheduled = true;

  requestAnimationFrame(() => {
    scheduled = false;
    render(buffer);
  });
}
```

也可以测试：

```text
16 ms
32 ms
50 ms
```

三个 batching interval。

不要提前决定最佳值。

让 Harness 决定。

---

# 17. Completed Message Freeze

结构改成：

```text
Conversation
│
├── UserMessage        immutable
├── AssistantMessage   immutable
├── UserMessage        immutable
└── AssistantMessage   streaming
```

只有：

```text
last streaming message
```

允许高频更新。

已经完成的 message：

```text
Markdown → HTML
```

结果应保持稳定，不应该随着下一条 token 重新 parse。

---

# 18. Phase 2 Metrics

重点观察：

```text
render_count

parse_amplification

stream_update_p95

stream_update_p99

long_task_count
```

建议成功标准：

```text
render_count ↓ 50%+

parse_amplification ↓ 50%+

stream_update_p95 明显下降
```

如果仅 batching 就已经解决问题，可以暂缓后续复杂优化。

---

# 19. Phase 3：KaTeX Optimization

## 19.1 不处理未闭合公式

stream：

```markdown
$$
\frac{x
```

不应该反复执行：

```text
KaTeX parse
KaTeX error
fallback
```

维护简单状态：

```text
TEXT
INLINE_MATH
BLOCK_MATH
CODE
```

只有：

```text
complete math expression
```

才进入 KaTeX。

---

# 20. 避免全 DOM Auto-render

KaTeX 的 `auto-render` 扩展会递归扫描给定 DOM element 中的文本节点，寻找数学 delimiter。

对于 Agent：

```text
Markdown parser
```

本身已经知道：

```text
哪些 token 是 math
```

因此更合理：

```text
Markdown math token
        ↓
KaTeX
```

而不是：

```text
Entire message DOM
       ↓
search every text node
       ↓
find math
       ↓
KaTeX
```

如果当前使用：

```ts
renderMathInElement(messageElement)
```

应重点 benchmark 替换成定向 math renderer。

---

# 21. KaTeX Cache

缓存 key：

```text
latex
+
displayMode
+
relevant KaTeX options
```

例如：

```ts
const cache = new Map<string, string>();
```

流程：

```text
MathBlock
   ↓
cache hit?
 ┌──────┴──────┐
yes            no
 ↓              ↓
HTML        KaTeX
                ↓
              cache
```

KaTeX 官方提供 `renderToString()`，因此缓存最终 HTML 是直接可行的实现路径。

例如：

```ts
function renderMath(
  latex: string,
  displayMode: boolean
) {
  const key = `${displayMode}:${latex}`;

  let html = cache.get(key);

  if (!html) {
    html = katex.renderToString(latex, {
      displayMode,
      throwOnError: false,
    });

    cache.set(key, html);
  }

  return html;
}
```

建议使用：

```text
bounded LRU cache
```

而不是无限 `Map`。

---

# 22. Phase 3 Metrics

新增：

```text
math_render_count

math_cache_hit_rate

katex_total_ms

katex_p95

incomplete_math_render_count
```

理想结果：

```text
incomplete_math_render_count = 0
```

同时：

```text
math_cache_hit_rate
```

只作为观察指标，不设置硬性目标，因为不同 Agent workload 重复公式比例差异很大。

---

# 23. Phase 4：Incremental Markdown Rendering

只有 Phase 0~3 后仍存在明显 Markdown 开销，才进入这一阶段。

这是架构变化最大的阶段。

---

# 24. Stable Blocks + Streaming Tail

当前：

```text
full markdown
      ↓
markdown-it
```

目标：

```text
completed blocks
      +
streaming tail
```

例如：

````markdown
## Attention

Attention computes relationships between tokens.

```cpp
void attention() {
````

内部表示：

```text
[
  Heading        STABLE,
  Paragraph      STABLE,
  CodeFence      STREAMING
]
```

下一批 token 到达时：

```text
Heading      不 parse
Paragraph    不 parse
CodeFence    更新
```

---

# 25. 为什么优先基于 Block

markdown-it 内部首先执行 block parsing，再执行 inline parsing，并以 top-level token stream 表示段落、heading、list、fence 等结构。

因此 Agent streaming layer 可以围绕：

```text
stable block prefix
+
mutable tail
```

设计，而没有必要重新实现完整 CommonMark parser。

---

# 26. Incremental State

建议：

```ts
interface StreamingDocument {
  stableSource: string;
  tailSource: string;

  stableHtml: string;
  tailHtml: string;

  version: number;
}
```

过程：

```text
new chunks
    ↓
append tail
    ↓
detect completed block boundary
    ↓
parse tail
    ↓
freeze completed blocks
```

---

# 27. 必须注意 Markdown Context

不能简单认为：

```text
空行 = block 永远结束
```

以下结构可能跨多个 block/context：

```markdown
- list
  continuation

> quote
> continuation

1. item

    nested block
```

所以 Phase 4 必须依赖 correctness harness。

如果 incremental parser 无法证明 stable boundary：

```text
宁可继续放在 tail
```

而不是错误 freeze。

策略：

```text
conservative stabilization
```

优先保证 correctness。

---

# 28. Parse Amplification Target

假设最终回答：

```text
30 KB
```

当前 full reparse：

```text
parse amplification = 50x
```

Phase 4 的目标应该逐渐逼近：

```text
1~5x
```

而不是追求绝对：

```text
1.00x
```

如果为了最后几个百分点引入大量 parser complexity，则停止优化。

---

# 29. Phase 4 Gate

必须满足：

```text
final HTML snapshot = baseline

stream intermediate tests pass

parse amplification 显著下降

stream p95 显著下降
```

建议：

```text
p95 improvement >= 15%
```

否则不接受复杂架构变化。

---

# 30. Phase 5：Web Worker

只有 Harness 显示：

```text
Markdown parse
```

仍导致 Main Thread blocking 时才考虑 Worker。

结构：

```text
Main Thread
│
├── Stream
├── UI
└── DOM
       ↑
       │ tokens / HTML
       │
Worker
│
└── markdown-it
```

`PerformanceObserver` 本身也可以在 Web Worker 环境使用。

Worker 的问题是增加：

```text
postMessage
structured clone
scheduling
architecture complexity
```

所以 Worker 不是默认优化。

---

# 31. Worker Gate

实验：

```text
A:
main-thread markdown-it

B:
worker markdown-it
```

比较：

```text
stream_update_p95
long_task_count
total_latency
```

如果：

```text
Main Thread blocking ↓

但

end-to-render latency ↑
```

需要判断真实 UX 是否改善。

---

# 32. Phase 6：Conversation Virtualization

如果单条 streaming message 已经足够快，但：

```text
100+
200+
500+
```

messages 后开始掉帧，则瓶颈已经从 Markdown parser 转移到：

```text
DOM
layout
paint
memory
```

此时再优化 markdown-it 收益很低。

改为：

```text
Conversation
│
├── offscreen
├── offscreen
├── viewport
├── viewport
├── viewport
└── offscreen
```

只 mount viewport 附近 message。

---

# 33. 最终目标架构

```text
                    LLM Stream
                        │
                        ▼
                  Stream Buffer
                        │
                        ▼
                 Render Scheduler
                        │
               ┌────────┴────────┐
               │                 │
               ▼                 ▼
        Stable Blocks      Streaming Tail
               │                 │
               │           markdown-it
               │                 │
               └────────┬────────┘
                        │
                 Markdown Tokens
                        │
          ┌─────────────┼─────────────┐
          │             │             │
          ▼             ▼             ▼
       Text           Code           Math
                                      │
                                complete?
                                  │
                           ┌──────┴──────┐
                           │             │
                          no            yes
                           │             │
                         raw          cache
                                         │
                                  ┌──────┴──────┐
                                  │             │
                                 hit           miss
                                  │             │
                                  │           KaTeX
                                  │             │
                                  └──────┬──────┘
                                         │
                                         ▼
                                        DOM
```

---

# 34. 推荐实施顺序

| Phase | 内容                                  |  风险 |  预计收益 |
| ----- | ----------------------------------- | --: | ----: |
| 0     | Performance Harness                 |   低 |    必须 |
| 1     | Bundle / lazy KaTeX / rule cleanup  |   低 |     中 |
| 2     | Streaming batching                  |   低 |    极高 |
| 3     | Closed-math rendering + KaTeX cache | 低~中 |     高 |
| 4     | Stable blocks + incremental tail    | 中~高 |    极高 |
| 5     | Web Worker                          |   高 | 依数据决定 |
| 6     | Conversation virtualization         |   中 |  长会话高 |

---

# 35. Performance Dashboard

每次 benchmark 最终生成：

```text
Renderer Performance
────────────────────────────────────

Bundle
Initial JS              412 KB → 301 KB
KaTeX initial           YES    → NO

Streaming
Render count            1842   → 212
Parse amplification     43.8x  → 4.2x

Latency
Update p50              3.2ms  → 1.4ms
Update p95              18.4ms → 4.8ms
Update p99              42.1ms → 9.7ms

Markdown
Total parse             820ms  → 142ms

KaTeX
Render calls            138    → 42
Cache hit               0%     → 31%

Main Thread
Long tasks              8      → 0

Correctness
Final snapshots         PASS
Streaming fixtures      PASS
```

---

# 36. CI Performance Regression

Harness 稳定后接入 CI。

不要使用：

```text
new < baseline
```

作为硬条件，因为 benchmark 存在噪声。

建议 regression threshold：

```text
stream p95:
+15% → warning

stream p95:
+25% → fail

parse amplification:
+20% → fail

bundle:
+30 KB → warning

correctness:
任何失败 → fail
```

性能 benchmark 最好在固定：

```text
browser version
CPU
runner
build mode
```

运行。

---

# 37. package.json Commands

建议统一：

```json
{
  "scripts": {
    "perf": "playwright test perf",
    "perf:baseline": "node perf/runner/baseline.js",
    "perf:compare": "node perf/runner/compare.js",
    "perf:report": "node perf/runner/report.js"
  }
}
```

日常流程：

```bash
pnpm perf:baseline

# implement optimization

pnpm perf
pnpm perf:compare
```

---

# 38. 每个 Phase 的提交规范

每个性能优化 PR 必须包含：

```markdown
## Hypothesis

Streaming 每个 token 都重新 parse 完整 Markdown，
预计造成高 parse amplification。

## Change

以 requestAnimationFrame 合并 streaming updates。

## Before

render_count: 1832
parse_amplification: 38.2x
stream_p95: 17.2ms

## After

render_count: 281
parse_amplification: 6.4x
stream_p95: 5.1ms

## Correctness

PASS

## Decision

KEEP
```

避免出现：

```text
"感觉快了很多"
```

作为性能优化依据。

---

# 39. 第一轮实际执行计划

```text
Milestone 1
├── 建 perf fixtures
├── 建 Playwright runner
├── instrument markdown-it
├── instrument KaTeX
├── instrument streaming renderer
├── 记录 long tasks
└── 保存 baseline.json

Milestone 2
├── 固定 MarkdownIt instance
├── 检查 unused rules/plugins
├── 测 bundle composition
├── KaTeX code splitting
└── Benchmark

Milestone 3
├── token buffering
├── RAF/time-window batching
├── freeze completed messages
└── Benchmark

Milestone 4
├── incomplete math detection
├── targeted KaTeX rendering
├── math LRU cache
└── Benchmark

Milestone 5
├── stable block model
├── mutable streaming tail
├── correctness stress tests
└── Benchmark

Milestone 6
├── 根据 long-task 数据决定 Worker
└── 根据 conversation 数据决定 virtualization
```

---

# 40. Stop Conditions

优化过程中必须允许“停止”。

如果 Phase 2 后得到：

```text
stream p95 < 8ms
long tasks = 0
parse CPU 很低
```

那么：

```text
不要立即实现 Incremental Markdown Parser。
```

如果 Phase 4 后：

```text
markdown parse < 5%
```

总 runtime，而主要成本来自：

```text
syntax highlighting
DOM
layout
React/Vue rendering
```

则后续优化方向应该改变。

核心原则：

```text
Optimize the measured bottleneck,
not the presumed bottleneck.
```

---

# 41. 最终推荐

对于当前：

```text
markdown-it + KaTeX
```

第一版优化目标建议严格限定为：

```text
Phase 0
Harness

↓

Phase 1
KaTeX lazy load

↓

Phase 2
Streaming batching
+
completed-message freeze

↓

Phase 3
only-complete-math rendering
+
KaTeX cache
```

完成后重新 profiling。

只有数据显示：

```text
markdown parsing
```

仍然占明显 CPU，才进入：

```text
Phase 4
incremental stable-block parser
```

而只有数据显示：

```text
main-thread blocking
```

仍然存在，才进入：

```text
Phase 5
Web Worker
```

这样可以避免为了优化一个本来只有几毫秒的 parser，引入复杂的自定义 streaming parser 和大量 correctness 风险。
