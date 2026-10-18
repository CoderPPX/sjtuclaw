# 开发指南

[返回 README](../README.md)

当前维护 Agent 核心、PC WebGUI 和 WebServer。CLI 已移除；pet/feishu 源码保留，兼容性测试不在当前支持范围内。架构边界见 [CLAUDE.md](../CLAUDE.md) 与[当前架构](architecture-current.md)。

## 准备环境

先按 README 安装 Python 环境。下文 `python` 指同一个解释器；可以激活环境，也可以使用 `.venv/bin/python` 或 `.\.venv\Scripts\python.exe` 的完整路径。

```bash
python -m pip install -r requirements-dev.txt
```

修改前端时再安装 Node.js 24+ 和 npm 依赖：

```bash
npm ci
```

## 前端构建

修改 `app/webgui/app.jsx` 或前端 JS 后，重新构建提交的 bundle：

```bash
npm run build:webgui
```

构建脚本需要 Bash；Windows 可使用 Git Bash。`app.js` 已提交，普通使用者无需安装 Node.js。

开发时启动：

```bash
python -m app.webserver --dev
```

刷新页面可读取新的前端文件；修改后端 Python 代码需要重启服务。`--dev` 不提供后端热重载。

## 验证

后端测试在临时目录隔离配置和数据，不连接真实账号：

```bash
python scripts/test-backend.py -q
python -m compileall -q agent gateway app/runtime app/webgui app/webserver tests
```

前端单元、浏览器流程和导航验证：

```bash
npm run test:webgui
npm run test:webgui:flows
npm run test:webgui:navigation
```

浏览器测试使用隔离的浏览器上下文与模拟 API。可通过 `SJTUCLAW_TEST_BROWSER` 指定 Chrome/Chromium 可执行文件路径；没有本机浏览器时，可先执行 `npx playwright install chromium`，再将该变量指向安装的 Chromium。导航测试的默认路径是 `/opt/google/chrome/chrome`，其他路径需显式指定。

构建一致性和提交检查：

```bash
npm run check:webgui
git diff --check
git status --short
```

## 项目结构

```text
agent/       对话执行、上下文、工具、记忆、Skills 和定时任务
app/         PC 桌面壳、WebGUI、WebServer，以及保留的旧入口
gateway/     HTTP API、附件、审批和任务路由
config/      版本化示例与本地设置
skills/      SKILL.md 扩展
tests/       Python 和前端回归
```

生产入口复用同一个 PydanticAI runner；原生消息历史是持久化依据，UI 只做单向展示。实现和调试时不读取、提交真实账号配置或对话数据。

## 桌面图标

README、窗口和托盘复用 `app/webgui/openclaw.svg`。桌面启动时先设置 Windows AppUserModelID，再创建 Qt 应用并设置全局图标。图标包含 16–1024px 的表示，支持任务栏和高分辨率 Dock；macOS 由 Qt 更新原生 Dock 图标。

Linux 同时设置稳定的窗口类和桌面应用 ID，在用户数据目录注册 `applications/org.sjtuclaw.SJTUClaw.desktop` 及对应 SVG。默认目录为 `~/.local/share/`，遵循 `XDG_DATA_HOME`。启动器保留当前解释器和数据目录，只在内容变化时更新；移动项目后，从新目录启动一次即可更新入口。

实现见 [Identity.py](../app/desktop/Identity.py)。平台依据：[Qt 桌面文件标识](https://doc.qt.io/qt-6/qguiapplication.html#desktopFileName-prop)、[Qt 原生图标](https://doc.qt.io/qt-6/appicon.html)、[Windows AppUserModelID](https://learn.microsoft.com/en-us/windows/win32/api/shobjidl_core/nf-shobjidl_core-setcurrentprocessexplicitappusermodelid)。这些设置用于运行中的应用；发布安装包时，仍需为可执行文件或应用包配置静态图标。

## 贡献

1. 创建功能分支，保持改动范围明确。
2. 按行为变化调整测试；涉及前端时重新构建。
3. 执行相关验证，并在提交或 Pull Request 中说明结果。
4. 保留用户数据，不提交 API Key、本地配置实例、`data/`、日志、虚拟环境或个人工作区文件。

## 旧版本迁移排查

旧版界面生成的 glob 规则和数字星期任务可能需要人工核对，可执行只读检查：

```bash
python scripts/audit_legacy_settings.py
```

输出只列位置，不输出命令正文、任务提示词或凭据，也不修改配置。手写通配规则不一定有误；确认后再调整。周任务优先使用界面中的星期选择，高级 cron 的数字星期沿用 APScheduler 的周一为 0 语义。

历史 Step 文档、`prompts/` 中的架构和迁移方案作为演进记录；当前实现以[当前架构](architecture-current.md)、源码与最新约定为准。
