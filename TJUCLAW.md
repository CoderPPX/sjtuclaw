# TJUclaw：同济大学日常事务 Agent

`TJUclaw` 是以本地 Runtime 为核心的同济大学适配分支。模型调用使用用户自行配置的 DeepSeek 或其他兼容接口；课程与 Canvas token 只保存于本机被忽略的 `config/` 目录。

## 启动

```powershell
python -m app.webgui
```

Windows 便携版：下载并解压 `TJUclaw-<版本>-windows-portable.zip`，在同一文件夹的 `config/models.json` 填写自己的模型 API Key，然后双击 `TJUclaw.exe`。`config/` 与 `data/` 都是本机私有数据，升级时请备份并不要上传。

在侧栏选择“选课方案”或“Canvas 终端”，即可打开独立工作台。

### 壁纸

在 `Settings → Wallpaper` 选择图片。图片会以自适应裁切方式显示在侧栏与主面板之后，并以 IndexedDB 仅保存在本机；不会上传到模型服务、Canvas 或 GitHub。

## 选课参考

输入专业和年份后，工具会查询同济服务目录所链接的 YOURTJ 公开选课社区，整理课程候选与公开评价。它不会登录、抢课或代替提交选课；请在同济官方系统中复核培养方案、先修课、容量和最终结果。

## Canvas API 教程

1. 登录同济 Canvas，依次打开 `Account` → `Settings`。
2. 在 `Approved Integrations` 中点击 `+ New Access Token`。
3. 复制 token 到“同济工具 → Canvas”。默认地址是 `https://canvas.tongji.edu.cn`；若学校页面给出其他 Canvas 域名，以其为准。
4. 点击“连接并读取概览”查看课程和待办。保存后重启应用，聊天 Agent 也会获得 Canvas 工具。

TJUclaw 只返回“是否已配置”，绝不会把 token 传回网页。读取、总结和下载是常规 Agent 工具；上传或提交作业仍会显示明确的审批请求。

## 网络搜索与网页阅读

Agent 现在具有 `search_web` 和 `read_webpage` 两个只读工具，Chat 与 Session 都可调用：先搜索公开网页，再读取 HTML 主文本用于核验。该能力不需要单独 API Key，且不支持登录、提交表单、自动操作第三方网站，或访问本机/私有网络。

## 本地项目能力

在 `Session` 中选择工作区后，Agent 仍可读取、编辑、搜索本地文件、运行命令并开发项目；写文件、Shell、上传或提交等操作沿用原有审批机制。
