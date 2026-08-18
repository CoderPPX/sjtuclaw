# Chat textarea 在 IME 组合期间换行内容被裁切

状态：已修复（当前工作区，尚未提交）

发现提交：`5a12b37defd98ab81a1fabda57727b414f8ba15e`（`fix webgui IME flicker`）

## 现象

在 Desktop Web UI 的 Chat 页面中使用中文输入法输入较长文本时，输入内容超过一行后，Chat textarea 仍保持紧凑的单行高度。第二行内容可能被 textarea 边界裁切，用户只能看到部分文字或看不到当前输入法候选所在行。

Session 页面通常不明显，因为 Session textarea 默认使用更高的 expanded 布局。

该问题只影响输入显示，不会改变已经提交到 backend 的消息内容。

## 复现步骤

1. 启动 Desktop Web UI，并进入 Chat 页面。
2. 使用 fcitx5/其他中文 IME 开始输入较长中文句子。
3. 让正在组合的候选文本或最终文本换到第二行。
4. 观察 Chat textarea：输入框仍保持约一行高度，换行内容被裁切。

## 根因

`5a12b37d` 为避免 Qt WebEngine 中 IME 候选窗口闪烁，改为在 `compositionstart` 到 `compositionend` 期间暂停 textarea resize：

- `composingRef.current` 设为 `true`。
- 组合期间的 `onChange` 不再触发 resize。
- Chat textarea 默认高度只有 `42px`。
- CSS 同时设置 `overflow-y: hidden`，因此组合文本换行时无法滚动到当前行。

这解决了“每个 IME 临时输入事件都重排导致候选窗口移动”的问题，但遗漏了组合期间换行内容可见性的要求。

## 相关回归：Backspace 时高度抖动

在修复 IME 裁切后，长文本连续按 Backspace 还可能观察到输入框高度一下变高、一下变低。

原因是 Chat 原先在 textarea 高度超过阈值时切换 `.composer-row.is-expanded`。这个切换会同时改变 textarea 的可用宽度，宽度变化又会改变文本换行数和 `scrollHeight`，形成如下反馈：

```text
紧凑布局 → 文本换行 → expanded 布局 → 宽度变大、换行减少 → 紧凑布局 → …
```

修复方式不是取消 expanded 效果，而是在决定是否切换前始终恢复到紧凑布局宽度进行测量。测量结果超过阈值时切换 expanded，删除到紧凑宽度下的一行时再收回。这样保留长文本的底部控制栏效果，同时避免 expanded 宽度反过来影响测量结果。

## 修复

组合期间给 Chat textarea 增加 `is-composing` 状态，并临时允许内部垂直滚动：

```css
.chat-composer textarea.is-composing {
  overflow-y: auto;
}
```

textarea 的高度仍然不会在 IME 组合过程中连续重排；组合结束后执行一次强制测量，并在测量完成后移除临时状态。这样同时满足：

- 不移动 IME 候选窗口。
- 当前组合行始终可见。
- 组合完成后仍能正常自动增高。

## 相关尺寸策略

- Chat textarea：`42px` 起步，最大 `176px`。
- Chat 长文本切换为 expanded 布局，且切换判断基于紧凑布局宽度。
- Session textarea：`112px` 起步，最大 `240px`。
- Chat/Session composer 最大宽度：`768px`。
- Desktop 最小窗口：`1024×640`。
- Chat textarea 的动态尺寸由 `app/webgui/lib/composer.js` 管理。

## 回归验证

- `npm run test:webgui`：21 项通过。
- `npm run check:webgui`：bundle 与 source 同步。
- `python3 -m compileall -q app/webgui`：通过。
- `python3 -m unittest discover -s tests -q`：620 项通过。

## 后续注意事项

如果再次调整 IME 逻辑，必须同时验证：

- 组合期间候选窗口不闪烁、不移动。
- 组合文本换行时当前行可见。
- `compositionend` 后 textarea 能正确收缩和增高。
- 长文本连续 Backspace 时高度单调收缩，不在两种 row layout 之间抖动。
- Enter 不会在 IME 组合期间误提交。
