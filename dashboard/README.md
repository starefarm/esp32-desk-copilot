# Desk Dashboard

本地环境看板源码，面向 ESP32 Desk Copilot 的脱敏公开版本（Python 标准库 HTTP + SQLite + 单文件深色 Web UI + 可选 macOS 菜单栏）。

## 快速启动

```bash
cd dashboard
cp config.example.json config.json
python3 server.py
```

浏览器打开 <http://127.0.0.1:8765>。默认只监听 `127.0.0.1`，默认离线超时 `ENV_DASHBOARD_ONLINE_TIMEOUT_S=75.0`（适配固件 30s 采样周期）；如需接收局域网 ESP32 上报，启动时设置 `ENV_DASHBOARD_HOST=0.0.0.0`，并在 `firmware/esphome/secrets.yaml` 中将 `dashboard_ingest_url` 改为本机地址（例如 `http://<host-ip>:8765/api/ingest`）。

### 无硬件快速体验（模拟遥测）

在另一个终端运行内置零依赖模拟脚本，10 秒内即可在 Web UI 与 macOS 菜单栏看到温湿度、气压、海拔与雷达在席/距离变化：

```bash
python3 dashboard/demo_ingest.py           # 每 3 秒推送一次（Ctrl-C 停止）
python3 dashboard/demo_ingest.py --once    # 推送单条样本后退出
```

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

编译可选的 macOS 菜单栏小组件（支持显示温湿度、气压、估算海拔与 LD2410C 雷达在席/距离，可通过 `ENV_DASHBOARD_URL` 覆盖地址）：

```bash
swiftc -O dashboard/EnvMenu.swift -o /tmp/env_menubar
/tmp/env_menubar &
```

## 组成与隐私

- `server.py`：零第三方依赖的 HTTP + SQLite 后端；
- `web/index.html`：单文件响应式 Web UI；
- `demo_ingest.py`：零第三方依赖的模拟传感器数据推送脚本；
- `EnvMenu.swift`：macOS 状态栏源码（含雷达在席状态）；
- `config.example.json`：无个人信息的公开配置模板；
- `com.example.esp32-desk-copilot.plist.example`：脱敏的 `launchd` 示例；
- `start.sh` / `stop.sh`：本地前台启动与停止辅助脚本。

数据库、日志、`config.json` 和编译出的二进制文件均在 `.gitignore` 中，并由 `tests/test_privacy.py` 强制校验不进入仓库。
