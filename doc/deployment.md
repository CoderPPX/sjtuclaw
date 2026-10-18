# 部署指南

[返回 README](../README.md)

以下 `python` 指安装了项目依赖的解释器。按 README 创建环境后，Windows 使用 `.\.venv\Scripts\python.exe`，macOS / Linux 使用 `.venv/bin/python`。所有启动命令均在项目目录执行。

## 本机运行

桌面应用：

```bash
python -m app.webgui
```

浏览器服务：

```bash
python -m app.webserver
```

服务默认监听 `127.0.0.1:8000`，打开 [http://127.0.0.1:8000](http://127.0.0.1:8000)。桌面入口会自己启动同一服务，不需要另外启动 WebServer。

修改浏览器服务端口：

```bash
python -m app.webserver --port 9000
```

保持进程运行，定时任务才会触发。桌面端默认关闭到托盘，可以从托盘菜单退出；没有可用托盘时，关闭主窗口会退出程序。

## 通过 SSH 访问远程实例

在服务器项目目录启动：

```bash
python -m app.webserver --host 127.0.0.1 --port 8000
```

在自己的电脑运行，替换服务器地址和用户名：

```bash
ssh -N -L 127.0.0.1:18000:127.0.0.1:8000 user@server
```

随后打开本机 [http://127.0.0.1:18000](http://127.0.0.1:18000)。页面与 API 共用这个地址，不需要额外配置 CORS。远程服务中的数据和命令执行也位于服务器。

教务系统与 MOOC 的内置登录窗口属于桌面入口，纯浏览器部署不提供这些窗口。水源授权和选课社区 API Key 可以在浏览器设置页完成。

## 反向代理

通过域名访问时，在启动服务的环境中设置精确域名，例如：

```bash
export SJTUCLAW_ALLOWED_HOSTS=agent.example.com
python -m app.webserver --host 127.0.0.1 --port 8000
```

多个域名用逗号分隔，不包含协议、端口或通配符。默认允许 `localhost`、`127.0.0.1` 和 `::1`。

反向代理需要保留请求 Host，并让后端获得正确的 HTTPS scheme。页面与 API 应由同一来源提供；长响应和流式输出需要代理允许持续连接。默认的同源检查不需要为校园登录放宽。

`SJTUCLAW_ALLOWED_HOSTS` 只控制访问主机名，不是登录认证。公网入口应由反向代理提供 HTTPS 与访问认证，并保持后端端口不直接暴露到公网。

## 进程与数据

每个实例使用单个后端进程，不使用多个 Uvicorn worker。不同 Chat/Session 可以并发，同一会话串行；绑定相同工作区的 Session 运行也会串行。

服务以启动时的当前目录读取 `config/`、写入 `data/`。使用进程管理器时，将工作目录设为项目目录，解释器指向已安装依赖的环境。备份与可选配置见[配置说明](configuration.md)。
