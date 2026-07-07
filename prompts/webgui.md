# Task：WebGUI & Session 功能完善（Task X）

## 执行要求

在开始本任务之前：1. 阅读 `docs/progress.md`，了解项目当前进度。2. 完成本任务后，必须更新 `docs/progress.md`。3. 所有功能完成后自行进行基本测试，修复发现的问题，提交 Git Commit。以后所有任务都必须遵循：开始前阅读 `docs/progress.md`，结束后更新 `docs/progress.md`，完成后提交 Git。

---

# Task 1：Session Rename

目前 Runtime 已支持 Session，现在需要增加 **Session Rename**。

## Runtime

SessionManager 增加 `rename_session(session_id, new_name)`。要求：保持 Session ID 不变，仅修改名称，自动持久化，更新索引，更新当前 Session，已打开 Session 不需要重新创建，不影响历史消息。如果名称重复返回错误，不要自动添加 "(1)"。

## CLI

实现 `/session rename`，例如 `/session rename old_name new_name`。支持 Slash Command 自动补全，例如 `/session rename` 自动补全已有 Session。Rename 成功后 Sidebar 自动刷新，Conversation 保持不变。

## WebGUI

左侧 Session List 每一个 Session 右侧增加圆形 More Button。点击弹出 Context Menu，菜单包含 Rename 和 Delete。点击 Rename 弹出 Rename Session 对话框，包含 Session Name 输入框、Cancel 和 Confirm 按钮。Rename 成功立即刷新 Session List，如果当前 Session 正在打开则 Header 同步更新。

---

# Task 2：解决中文输入（KDE Plasma + Fcitx5）

目前 React 输入框无法输入中文，需要彻底解决。要求：支持 Fcitx5、KDE Plasma、拼音输入、候选词、Enter 上屏，不影响 Enter 发送消息，输入法预编辑（composition）期间禁止发送消息。重点检查 React KeyboardEvent、compositionstart、compositionupdate、compositionend、IME Compatibility。不要使用 Hack，不要关闭 Enter，必须正确处理 IME Composition。

---

# Task 3：WebGUI 文件上传

目前 Runtime 已支持附件，WebGUI 增加 Upload 按钮。支持点击上传和拖拽上传（Drag & Drop）。上传流程：Browser → React → FastAPI Gateway → Runtime → Attachment Manager → Current Session。上传完成后 Conversation 显示 "Uploaded: README.pdf"。支持 PDF、Image、Text。不要直接保存到前端，所有文件交给 Runtime。上传期间显示进度条，上传失败显示 Error。

---

# Task 4：Streaming Output

目前 WebGUI 回复一次性显示，改为逐 Token Streaming。流程：Runtime → Gateway (Streaming) → React → Message Component。Message 必须实时追加字符，不要不停重新 Render 整个 Conversation。推荐只更新当前 Assistant Message。Streaming 结束自动滚动到底部，不要影响历史消息。

---

# Task 5：Sidebar Layout

重新设计左侧 Sidebar。最终布局：Settings 永远位于顶部，Start a Session 位于第二项，下面才是 Session List。不要改变其它布局。

## Settings

点击弹出 Settings 新窗口。目前为空页面，仅实现 Dialog 和 Close。不要实现设置功能，以后扩展。

---

# UI 要求

整个 WebGUI 风格保持一致。Context Menu 采用现代风格，不要使用浏览器默认菜单。Rename Dialog 居中。Settings 为 Modal Dialog。Drag Upload 拖入窗口时显示 "Drop Files Here"。

---

# 测试

完成后测试：

## Session
创建 Session、Rename Session、Delete Session、重启程序、Rename 是否持久化。

## CLI
测试 `/session rename` 自动补全。

## 中文输入
KDE Plasma + Fcitx5 测试拼音输入、候选词、Enter 上屏、Enter 发送、长句输入。不能出现 Enter 提前发送、拼音丢失、候选框消失。

## 文件上传
测试 PDF、PNG、TXT 上传成功。Conversation 正确显示。Runtime 能读取附件。

## Streaming
连续生成长回复，确认逐 Token 输出，不是一次性显示。

## Sidebar
确认 Settings → Start a Session → Session List 布局正确。Settings 可正常打开关闭。

---

# 更新文档

任务完成后更新 `docs/progress.md`。至少包括本次新增功能、修改模块、修复的问题、已知问题、下一步计划。不要覆盖历史记录，采用追加方式记录。

---

# Git

所有功能完成后执行 `git add .` 和 `git commit -m "feat: add session rename and improve webgui"`。提交前确保所有测试通过、无调试代码、无临时代码、无多余日志输出、无 API Key 泄漏。

-----------------------------------

## 注意
- Web GUI需要支持中文输入法
- 网页端每次创建新session,都会自动创建一个名为Default的Session.修改代码删除这个行为