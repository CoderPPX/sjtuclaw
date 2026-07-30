---
name: shuiyuan
description: 搜索和阅读 SJTU 水源社区（Discourse 论坛）帖子与用户信息
---

# 水源社区工具

## 适用场景
用户想搜索、阅读 SJTU 水源社区（shuiyuan.sjtu.edu.cn）的帖子，或查看用户信息时使用。

## 可用工具
- `search_shuiyuan(query)`：按关键词搜索帖子，返回标题、URL、摘要。
- `read_shuiyuan_topic(topic_id, post_number?, visible_floor?, page?)`：读取帖子内容。URL 尾号使用 `post_number`；用户口述的第 N 个可见楼层使用 `visible_floor=N`；用 `page` 翻页。三个可选参数不能混用。
- `read_shuiyuan_posts(topic_id, post_ids)`：按全局 post_id 读取指定帖子（用于精确读取某楼）。
- `get_shuiyuan_user(username)`：查看用户资料。
- `create_shuiyuan_topic(title, raw, category?)`：发新帖（需审批，标题 ≤48 字）。
- `reply_shuiyuan(topic_id, raw)`：回复帖子（需审批）。回复会自动嵌在你最近一次 `read_shuiyuan_topic` / `read_shuiyuan_posts` 读取的那层楼下；翻页浏览后直接回复则追加到主题末尾。无需也不接受 `reply_to_post_number` 参数。

## 三个编号的区别（重要）

| 编号 | 示例 | 含义 |
|---|---|---|
| `topic_id` | 467752 | 主题的全站唯一 ID |
| `post_number` | 917 | 帖子在主题内的稳定编号，也是 URL 尾号（`/t/topic/467752/917`） |
| `post_id` | 9671613 | 帖子的全站唯一 ID |

**post_number ≠ 可见楼层数**：由于删帖/移动，post_number 会有空洞。例如 post_number 917 可能是第 909 个可见帖子。Discourse 不重新编号（保持历史链接稳定）。

## 读取指定楼层的方法

### 方法 1：用户给了 URL
从 URL `/t/topic/{topic_id}/{post_number}` 直接提取 post_number，调用：
```
read_shuiyuan_topic(topic_id=467752, post_number=917)
```
工具会校验响应中是否确实存在 `post_number=917`，并只返回该帖。如果精确
编号未命中，必须停止：不要拿附近帖子代替，不要推断帖子已删除，也不要据此
撰写或发送回复；请用户核对链接或提供原文。

### 方法 2：用户说"第N楼"（可见位置）
直接调用：
```
read_shuiyuan_topic(topic_id=467752, visible_floor=909)
```
工具会在内部用 `post_stream.stream[908]` 定位 post_id，再精确读取该帖。

### 方法 3：翻页浏览
```
read_shuiyuan_topic(topic_id, page=5)  # 第5页（~20楼/页）
```

## 骰子自动回复
当帖子内容匹配 `roll NdM` 或 `投掷 NdM` 时，`read_shuiyuan_topic` / `read_shuiyuan_posts` 的返回中会自动包含 `dice_nums` / `dice_max` 字段。回复时只需把 `dice_nums` / `dice_max` 传给 `reply_shuiyuan`（不传 `raw`），代码会掷骰并回复，结果自动嵌在该帖下方（因为该帖正是你刚读取的）。直接用代码生成的随机数，**不要自己编数字**。

## 回复帖子流程
1. 用户要求回复：用 `read_shuiyuan_topic`（有 URL 用 `post_number`、口述楼层用 `visible_floor`）读取目标帖。
2. 如果返回含 `dice_nums` / `dice_max`：用 `reply_shuiyuan` 传入 `dice_nums`、`dice_max`（不传 `raw`）。
3. 如果用户指定了回复内容：用该内容调用 `reply_shuiyuan`。
4. 如果用户没指定内容：据上下文推断合适的回复，生成并发送。

回复会自动嵌在你刚读取的那层楼下，无需传 `post_number`；翻页浏览后直接回复则追加到主题末尾。

## 语言风格与文化（按需查阅）
水源有大量内部用语、表情梗和高语境说法（如 `533`、`鹊`、`盒`、`坐牢`、`战X`、`cy`、`金课` 等）。出现以下情况时，阅读 `references/culture-guide.md`：

- 帖子或用户消息含你不熟悉的水源用语/表情，需要按语境理解含义而非字面翻译。
- 用户要求用"水源风格"撰写回复，或需要复现自嘲、攻击性吐槽、阴阳怪气等真实语气。
- 需要判断某句是社交信号（占位/起哄/玩梗）还是实质观点，以决定是否认真回应。

不必每次回复都读，仅在需要理解高语境词或模拟风格时按需查阅。该指南允许保留粗口与攻击性表达以还原社区节奏，但仍禁止开盒、冒充真实用户、针对身份群体的攻击——边界以 `references/rules.md` 为准。

## 使用规则
- 引用帖子内容时标注来源（帖子标题 + URL）。
- 不编造水源上不存在的内容；如果搜索无结果，如实告知。
- 遵守水源社区规则（见 references/rules.md）；理解用语或复现风格时参考 references/culture-guide.md。
- 搜索结果可能包含大量帖子，优先关注最相关的 3-5 条。
