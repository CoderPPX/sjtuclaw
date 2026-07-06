# SJTUClaw Step 1 —— CLI 多轮对话

> 本任务必须严格遵循 README.md。
> README.md 是唯一需求来源。
> **Step0 已全部完成并通过验收。**
> 本任务仅完成 Step1，不允许实现 Step2 及之后任何内容。

---

# Goal

在 Step0 的基础上，实现最小 CLI 多轮对话能力。
程序能够：
- 持续读取用户输入
- 保存本次运行期间的历史消息
- 每轮请求都发送完整历史
- 保存 assistant 回复
- 支持 `/exit`
注意：
**所有历史均存在内存中。**
程序退出后历史丢失。
不要实现持久化。

---

# 全局约束（必须遵守）

## 不允许实现 Step2+

禁止实现：
- Session ID
- Session Store
- JSON 持久化
- 多 Session
- Context Builder
- Memory
- Soul
- System Prompt 文件
- Tool Calling
- Gateway
- Scheduler
- Workspace
- Approval
- Skill
- Compaction
发现后立即删除。

---

## 保持 Step0 所有接口稳定

不要修改：
```
ModelConfig
ModelLoader
LLMClient.chat()
```
如确需修改，只允许增加参数，不允许改变已有行为。

---

## 单一职责

CLI 负责：输入、输出。
Conversation 负责：历史管理。
LLMClient 负责：请求模型。
不要互相越界。

---

# 当前工程假设

Step0 已完成：
```
agent/
    providers/
        model_config.py
        model_loader.py
        llm_client.py
main.py
```

---

# 本 Step 最终允许新增

```
agent/
    runtime/
        __init__.py
        conversation.py
        chat_service.py
main.py
```
除此之外不要新增业务模块。

---

# ==========================
# Atomic Task 1
# ==========================

## Goal

实现 Conversation。
新增：`conversation.py`
职责：维护 `messages`，仅存在内存。

---

提供：`append_user()`、`append_assistant()`、`messages()`、`clear()`
messages 顺序必须保持：user、assistant、user、assistant
不要修改历史。不要压缩。不要保存磁盘。

---

## Test

创建 Conversation，依次加入 user、assistant、user。
检查：messages 长度正确，role 顺序正确。
删除测试代码。

---

# ==========================
# Atomic Task 2
# ==========================

## Goal

实现 ChatService。
新增：`chat_service.py`
职责：协调 Conversation + LLMClient。
流程：用户输入 → 加入历史 → 调用LLM → 保存assistant → 返回assistant

---

提供：`send(user_text)->assistant_text`

---

不要：读取stdin、打印、循环。

---

## Test

Mock 一个 LLMClient，调用 `send("hello")`。
检查 Conversation 中 user、assistant 都存在。

---

# ==========================
# Atomic Task 3
# ==========================

## Goal

修改 main.py。
main 仅负责：初始化 → while True → 读取输入 → 判断命令 → 调用ChatService → 输出结果
不要把业务逻辑写进 main。

---

支持 `User>` `Assistant>` 格式。

---

# Test

运行 `python main.py`，能够 `User>` `Assistant>` 连续出现。

---

# ==========================
# Atomic Task 4
# ==========================

## Goal

实现退出命令。
仅支持 `/exit`。
行为：退出程序，打印 `bye.`

---

不要支持 `/session`、`/memory`、`/tool`，这些属于后续 Step。

---

## Test

输入 `/exit`，程序正常退出，退出码 0。

---

# ==========================
# Atomic Task 5
# ==========================

## Goal

验证历史真正发送给模型。
ChatService 调用 LLMClient.chat() 之前，必须发送 Conversation 全部 messages，不要只发送最后一句。

---

例如：
用户："你好"，assistant："你好"，用户："我刚刚说了什么？"
发送给LLM的messages应包含：user、assistant、user

---

## Test

使用Mock Client，断言 chat() 收到完整 messages，不是最后一条。

---

# ==========================
# Atomic Task 6
# ==========================

## Goal

错误处理。
LLM失败：Conversation 不能追加空 assistant。历史必须保持 user，等待下一轮。不要出现 user + assistant(None)。

---

打印 `LLM request failed: xxx`，继续循环，程序不能退出。

---

## Test

Mock LLM抛异常。检查 Conversation 只有 user。下一轮仍可聊天。

---

# ==========================
# Atomic Task 7
# ==========================

## Goal

整理代码。
依赖关系必须：main → ChatService → Conversation → LLMClient，不能反向依赖。
Conversation 不知道 LLM、CLI、main。

---

# 最终验收

## CLI
✔ 可以持续聊天
✔ assistant 连续回复
✔ 不退出

---

## History
✔ 保留全部历史
✔ 顺序正确
✔ 每轮发送全部messages
✔ assistant历史一起发送

---

## Exit
✔ /exit 退出

---

## Error
✔ 网络失败继续聊天
✔ assistant失败不污染历史

---

## Code
✔ main没有业务逻辑
✔ Conversation只负责历史
✔ ChatService负责流程
✔ LLMClient保持独立

---

## README 对照

确认 Step1 全部完成。不要实现 Step2。

---

# Forbidden

禁止新增：SessionStore、SessionId、JSON、SQLite、Context Builder、Memory、Soul、Prompt Loader、Tool、Runtime、Gateway、Scheduler、Workspace、Approval、Skill、Compaction。全部禁止。

---

完成所有验收后，仅输出：
```
Step1 completed successfully.
```