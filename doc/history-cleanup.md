# Git history cleanup

本次历史整理只在本地完成，远端 `origin/master` 未被修改。

## 结果

- 原始 `master`：`c41cf0f…`，82 个 commits，包含 1 个 merge commit
- 清理后的逻辑历史：69 个 commits，0 个 merge commit
- 本文档作为清理后的第 70 个 commit 写入
- 最终源码 tree 与原始 `master` 完全一致，除本文档外没有功能代码差异

## 历史清理内容

合并了相邻且明确属于同一逻辑变更的 fixup，包括 TUI、WebGUI、workspace、
Gateway、Shuiyuan、README 和 ignore 规则等后续修复；同时移除了原来的
WebGUI IME merge wrapper。复杂 mixed commits 没有被机械拆分。

以下路径已从本地 `master` 的全部历史中移除：

- `.claude/settings.json`
- `perf/**`
- `logs/midterm-report.md`

这些路径的本地 ignored 文件不会因此被删除。配置 prompt 文件和其他合法
示例文件也没有被清理。

## 验证

- `pytest -q`：618 passed
- `npm run test:webgui`：16 passed
- `npm run check:webgui`：通过
- 清理后的 tree hash 与原始 `master` 相同
- 清理后的 `master` 无 merge commit

本地恢复 bundle 保存在仓库工作区之外的审计恢复点中；远端替换仍需单独
执行并使用 `--force-with-lease`。
