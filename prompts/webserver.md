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