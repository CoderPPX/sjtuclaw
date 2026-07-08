# Goal：实现独立 WebServer

目前项目已有 Runtime、Gateway、WebGUI（React）。现在需要在 `app/webserver/` 实现一个独立的 WebServer。WebServer 的职责是托管 WebGUI 静态资源、提供浏览器访问入口、与 Runtime/Gateway 对接、。最终目标是浏览器访问 `http://localhost:<port>` 即可直接打开完整 WebGUI。

## 要求

- 所有 WebServer 代码放在 `app/webserver/`
- 不修改 Runtime 的业务逻辑
- 不重复实现 Gateway
- WebServer 负责静态资源服务与前端入口
- 所有业务请求仍通过已有 Runtime/Gateway
- WebServer 可以独立启动
- WebGUI 在浏览器中的行为必须与未来 PyQt6 WebView 中完全一致
- 支持前端路由（SPA History Route）
- 支持开发模式与生产模式

## 验收标准

启动 `python -m app.webserver` 或 `python app/webserver/main.py` 后，浏览器访问 `http://localhost:<port>` 能够正常打开完整 WebGUI。页面布局、交互、Session、Streaming、文件上传等行为均与设计一致。



### UI 设计
settings窗口包含Models,Runtime,Personalize和UI三个栏目。Models栏目包括可用模型的列表信息，列表支持添加模型(apikey,baseurl,model
  name,provider(anthropic/openai))和删除模型.Runtime栏目包括config/runtime.json的配置.Personalize栏目包括soul和system 
  prompt.GUI包括界面风格等等.请你调用先生成dark/light风格的不同主题,添加到网页中.然后设计settings的UI然后修改对应代码.注意settings的设置要能影响models.json
  和runtime.json和soul.md以及system_prompt.md

## 修改
- 网页端每次创建新session,都会自动创建一个名为Default的Session.修改代码删除这个行为   


-------------------------------------
# Goal：Session 创建时必须绑定 Workspace，且不可修改

## 背景

SJTUClaw 采用 **Workspace First** 工作模式。每个 Session 必须绑定一个 Workspace。Workspace 是 Session 的一部分，而不是用户设置。因此：**一个 Session 的 Workspace 在创建时确定，此后永久保持不变。**如果需要使用其他 Workspace，应创建新的 Session，而不是修改已有 Session。
请你阅读下面的要求，使用 `frontend-design` 的 skill 设计相应界面然后修改代码
---

# Session 生命周期

新的 Session 创建流程：Start a Session → Select Workspace → Create Session(workspace) → Session Ready → Conversation。只有成功选择 Workspace 后，才能真正创建 Session。不要先创建 Session 再绑定 Workspace，不要存在没有 Workspace 的 Session。

---

# WebUI

点击 Start a Session 后立即打开 Select Workspace。要求：必须选择一个文件夹，不允许跳过，不允许输入不存在的路径，不允许直接进入聊天。选择成功则 Workspace → Create Session → 进入聊天页面。如果取消则本次 Session 不创建，返回首页。

---

# Workspace

每个 Session 永远绑定一个 Workspace。例如 Session A 绑定 /project/backend，Session B 绑定 /project/frontend，二者完全独立。Conversation、Memory、Tool、Workspace Context 全部基于各自 Workspace。

---

# Header

在网页顶端状态栏（已含有'Session'和'idle'字样）中间位置显示 Workspace 的路径，例如 `/project/backend`，用于提示当前 Session 所属 Workspace。

---

# Sidebar

Session List 可以显示 "Backend Project  /project/backend" 或 "Backend Project  📁 backend"，方便区分不同 Workspace。

---

# 禁止修改 Workspace

创建完成后整个 WebUI 不允许提供 Change Workspace、Switch Workspace、Edit Workspace、Reset Workspace 等入口。Settings 中也不要增加相关选项，右键菜单中也不要出现。Session 生命周期内 Workspace 永远保持不变。

---


---

# Tool

所有 Tool 默认作用于 Current Session Workspace。例如 read_file()、create_file()、overwrite_file()、edit_file()、search_file()、run_command() 均只访问当前 Session 的 Workspace。Tool 不允许跨 Workspace 工作。

---

# 已存在 Session

打开历史 Session 时直接加载其绑定的 Workspace，不要再次询问，不要允许重新选择。

---

# 如果需要其他 Workspace

正确流程：Start a Session → Select Another Workspace → Create New Session。而不是 Current Session → Change Workspace，后者禁止实现。

---

# 测试

完成后验证：

## 新建 Session
点击 Start a Session 必须首先选择 Workspace，选择完成后创建 Session。

## 取消选择
取消目录选择，确认 Session 不会创建，返回首页，不会进入聊天页面。

## 已创建 Session
重新打开 Session，确认自动加载原 Workspace，不会再次要求选择。

## Workspace 不可修改
检查整个 WebUI，确认不存在 Change Workspace、Switch Workspace、Edit Workspace 任何修改入口。

## Runtime
尝试通过 API 修改 Session.workspace 应返回错误，不得修改成功。

---

# 验收标准

完成后确认：Session 创建前必须选择 Workspace、Workspace 是 Session 的组成部分、创建成功后 Workspace 永久不可修改、不存在未绑定 Workspace 的 Session、历史 Session 自动加载原 Workspace、Tool 始终使用当前 Session 的 Workspace、Runtime 保证 Workspace 不可变、WebUI 不提供任何修改 Workspace 的入口。