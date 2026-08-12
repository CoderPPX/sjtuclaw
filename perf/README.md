# Renderer Performance Harness

Browser benchmark + correctness harness for the WebGUI markdown renderer,
following `prompts/markdown.md` §0-§10. It drives the **real**
`app/webgui/lib/markdown.js` (bundled by esbuild into `perf/browser/perf-bundle.js`)
inside headless Chrome via Playwright + the Performance API.

## Requirements

- Node + npm (`node_modules` installed).
- A Chrome binary at `/usr/bin/google-chrome` (Playwright uses it via
  `executablePath`; no browser download needed). Override with the
  `PERF_CHROME` env var.

## Commands

```bash
npm run perf:baseline   # capture the committed reference snapshot (baseline.json)
npm run perf            # run benchmarks + cold/warm load -> perf/latest.json
npm run perf:compare    # baseline vs latest, PASS/WARN/FAIL, exit 1 on regression
npm run perf:report     # §35 dashboard: Before/After table
npm run perf:linkify    # §12 linkify on/off comparison
npm run perf:batch      # §16 render-interval sweep (picks STREAM_RENDER_INTERVAL_MS)
npm run perf:conversation  # §32 long-conversation DOM scroll gate (240/480/960 msgs)
```

Every `npm run perf*` rebuilds `perf-bundle.js` when `perf-entry.js` changes.

## What it measures

| Metric | Fixture / source |
| --- | --- |
| `markdown_render_ms` (p50/p95/p99/max) | each `perf/fixtures/*.md` (single-pass, cold cache) |
| `stream_update_ms` per flush | replay `perf/stream/*.json` via `renderAssistantMarkdown(buf,{streaming:true})` |
| `render_count` / `parsed_chars` | from `perfHooks` in `app/webgui/lib/markdown.js` |
| `parse_amplification` | `parsed_chars / input_chars` (spec §6.2) |
| `long_task_count` / `max_long_task_ms` | `PerformanceObserver("longtask")` |
| long-animation-frame count / max | `PerformanceObserver("long-animation-frame")` |
| cold/warm load bytes & timing | `--load`: spawns `python -m app.webserver`, reads Resource Timing |
| correctness hashes | sha256 of final HTML per fixture; malformed-stream must not throw mid-stream |

## Budgets (prompts/markdown.md §7)

```
stream update p95 < 16 ms
stream update p99 < 30 ms
single markdown parse < 10 ms
single math render < 10 ms
long task (>50 ms) ≈ 0
```

## Regression thresholds (prompts/markdown.md §36)

```
stream p95  +15% -> warning   +25% -> fail
parse amplification +20% -> fail
initial JS +30 KB -> warning
correctness any mismatch -> fail
```

## Instrumentation

`app/webgui/lib/markdown.js` exposes a `perfHooks` object (callbacks default to
null — zero production cost). `perf/browser/perf-entry.js` wires counters and
exposes `window.perfHarness` (`runSingle`, `runStream`, `render`,
`renderStreamSteps`).

The WebGUI app adds `performance.mark("app-mounted")` on mount (one line in
`app/webgui/app.jsx`) so `first_ui_render_ms` is measurable against the real SPA.

## Notes

- `perf-bundle.js` and `perf/latest.json` are gitignored generated artifacts;
  `perf/baseline/baseline.json` is committed.
- Correctness enforces **final** HTML equality only. Intermediate streaming
  states may legitimately differ between optimization versions (spec §10, §19.1).
