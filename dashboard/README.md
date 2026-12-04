# Desk Dashboard

本地环境看板源码，面向 ESP32 Desk Copilot 的脱敏公开版本（Python 标准库 HTTP + SQLite + 单文件深色 Web UI + 可选 macOS 菜单栏）。

## 快速启动

```bash
cd dashboard
cp config.example.json config.json
python3 server.py
```

浏览器打开 <http://127.0.0.1:8765>。默认只监听 `127.0.0.1`；如需局域网访问，可通过 `ENV_DASHBOARD_HOST=0.0.0.0` 覆盖，并确保本机防火墙与访问控制已配置。

## HTTP API

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/health` | 健康检查，返回 `{"ok": true}` |
| `POST` | `/api/ingest` | 上报遥测：`{"temp":24.6,"humi":51.2,"pres":1012.4,"presence":true,"distance_cm":68.5}`（`presence` / `distance_cm` 可选） |
| `GET` | `/api/latest` | 最新样本、校准偏移、估算海拔、雷达状态与在线标志 |
| `GET` | `/api/history?minutes=60` | 时间序列历史（最长保留 24 小时） |
| `GET` | `/api/config` | 当前校准与海平面气压配置 |
| `POST` | `/api/calibrate` | 设置温湿度偏移（`temp_offset` / `humi_offset`）、手动海平面气压或已知海拔反算 |

## macOS `launchd` 常驻开发流

仓库提供脱敏模板 `com.example.esp32-desk-copilot.plist.example`：

```bash
cp dashboard/com.example.esp32-desk-copilot.plist.example \
   ~/Library/LaunchAgents/com.example.esp32-desk-copilot.dashboard.plist
# 将 plist 中的 /path/to/esp32-desk-copilot 替换为你的实际仓库路径
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.example.esp32-desk-copilot.dashboard.plist
```

停止与卸载：

```bash
launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/com.example.esp32-desk-copilot.dashboard.plist
```

编译可选的 macOS 菜单栏小组件：

```bash
swiftc -O dashboard/EnvMenu.swift -o /tmp/env_menubar
/tmp/env_menubar &
```

## 组成与隐私

- `server.py`：零第三方依赖的 HTTP + SQLite 后端；
- `web/index.html`：单文件响应式 Web UI；
- `EnvMenu.swift`：macOS 状态栏源码；
- `config.example.json`：无个人信息的公开配置模板；
- `com.example.esp32-desk-copilot.plist.example`：脱敏的 `launchd` 示例；
- `start.sh` / `stop.sh`：本地前台启动与停止辅助脚本。

数据库、日志、`config.json` 和编译出的二进制文件均在 `.gitignore` 中，并由 `tests/test_privacy.py` 强制校验不进入仓库。
