# 桌宠托盘后端状态

已实现：
- **KDE Plasma** (`KdeTrayBackend.py`)：`QSystemTrayIcon`，KDE 上走 StatusNotifierItem (SNI)。X11/Wayland 通用。
- **GNOME** (`GnomeTrayBackend.py`)：复用 `QSystemTrayBackendBase`（QSystemTrayIcon/SNI）。GNOME 移除了传统托盘，需安装并启用 `AppIndicator and KStatusNotifierItem Support` 扩展（`appindicatorsupport@rgcjonas.gmail.com`）；该扩展提供 SNI host，`QSystemTrayIcon` 即可显示。扩展未启用时 `isAvailable()` 返回 False，控制器打印提示并回退到宠物窗口右键菜单。
  - 备注：若装了 `gir1.2-ayatana-appindicator3-0.1` typelib，也可改用 `gi.repository.AppIndicator3` 原生实现（需混合 GLib 主循环），但当前不需要——扩展已让 QSystemTrayIcon 生效。

未实现（`isAvailable()` 返回 False，`start()` 抛 `NotImplementedError`；控制器回退到宠物窗口右键菜单）：

## Win32 (`Win32TrayBackend.py`)
- 方案 A：复用 `QSystemTrayBackendBase`（`QSystemTrayIcon` 在 Windows 走 `Shell_NotifyIcon`）——与 KDE/GNOME 同基类。
- 方案 B：`ctypes` 原生 `Shell_NotifyIconW` + 气泡通知（`NIF_INFO`），脱离 Qt。
- 注意图标需 `.ico` 或多尺寸 PNG。

## macOS (`MacosTrayBackend.py`)
- `QSystemTrayIcon` 在 macOS 是菜单栏项（menu bar item）。
- 图标需 template image（单色，随深浅色主题反转）；高 DPI @2x。
- 适配 macOS 通知中心（`UNUserNotificationCenter`）做消息。

实现任一后端时：`factory.selectTrayBackend` 已按 `sys.platform`/`XDG_CURRENT_DESKTOP` 路由，补全对应 stub 方法即可。
