# PushCat 🐱

> 可扩展的三段式多平台消息推送服务（收信 → 消息处理 → 发信）

![Status](https://img.shields.io/badge/status-Alpha-orange)
![Python](https://img.shields.io/badge/python-3.14-blue)
![License](https://img.shields.io/badge/license-AGPL_v3-red)

**PushCat** 是一个轻量级、插件化设计的消息中转服务。外部系统通过收信插件（如 Webhook）将通知送入统一管道，经消息处理器过滤或格式规范化后，再异步分发到各个目标平台。

> ⚠️ 本项目遵循 AGPL-3.0 开源协议，详见 [LICENSE](LICENSE)。

---

## 🏗 架构概览

```text
外部请求 ──▶ [收信插件 Receiver] ──▶ PushMessage ──▶ [消息处理器 Processor 链] ──▶ [发信插件 Sender]
```

| 目录 | 职责 |
|------|------|
| `core/` | 核心契约与调度：`PushMessage` / `SendResult` 模型、三类插件基类、`PluginManager`、`MessagePipeline` |
| `httpServer/` | FastAPI 工厂 `create_app()`、`/healthz` 探活与 **收信插件**（`receivers/`） |
| `msgedit/` | **消息处理器插件**（默认含 `NormalizeMessageProcessor`，负责清洗空白、去重平台与拦截空消息） |
| `pushWork/` | **发信插件**（如 `DingTalkSender`，全异步 `httpx` + 超时保护） |
| `ConfigRead/` | 集中式配置加载、校验与环境变量覆盖（最小权限切片注入给各插件） |
| `app_logging/` | 日志初始化与核心凭证脱敏过滤器（`input_access_token`、`DingTalk` 凭证自动打码） |
| `main.py` | 命令行启动入口（含 `debug_mode` / `api_docs` 二次确认） |

---

## 📡 平台支持状态

| 平台 | 状态 | 说明 |
|------|------|------|
| 钉钉（DingTalk） | ✅ 已支持 | 异步推送、HMAC-SHA256 加签、`text`/`markdown`、超时与错误码回传 |
| 企业微信 / 飞书 / Telegram / Email | ⬜ 计划中 | 实现 `SenderPlugin` 即可接入 |

---

## 🚀 快速开始

### 1. 环境准备（Python 3.14）

```bash
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# Linux / macOS
# source .venv/bin/activate

pip install -r requirements.txt
```

### 2. 首次启动并生成配置

```bash
python main.py
```

首次运行若不存在 `configs/config.toml`，程序会根据 [config_template.toml](ConfigRead/config_template.toml) 自动生成并随机填充 `input_access_token` 与 `url_access_token`。

若要启用钉钉推送，编辑 `configs/config.toml` 的 `[DingTalk]` 段，或通过环境变量注入（支持 12-factor）：
- `PUSHCAT_INPUT_ACCESS_TOKEN`
- `PUSHCAT_URL_ACCESS_TOKEN`
- `PUSHCAT_REQUIRE_INPUT_TOKEN`（`true` / `false`）
- `PUSHCAT_DINGTALK_ENABLED`（`true` / `false`）
- `PUSHCAT_DINGTALK_ACCESS_TOKEN`
- `PUSHCAT_DINGTALK_SECRET`
- `PUSHCAT_SERVER_HOST` / `PUSHCAT_SERVER_PORT`

---

## 🔐 接口与鉴权说明

### 1. 健康检查

- `GET /healthz`：返回服务状态与各插件加载/启用情况（不含任何密钥）。

### 2. Webhook 收信接口

- **防扫描路径门禁**：
  - 当 `url_access_token` 非空时，路由为 `POST /v1/webhook/{url_access_token}`；路径不匹配会在解析 JSON Body 前直接返回 `404`。
  - 当 `url_access_token = ""` 时，路由为固定路径 `POST /v1/webhook`（适合外层反向代理已做路径隔离的场景）。
  - *提示*：`FastAPI` 配有 `root_path="/api"` 用于反向代理（如 Nginx 剥离 `/api` 前缀）；本地直连 Uvicorn（默认端口 `5000`）请直接请求 `/v1/webhook/...`。
- **凭证校验（`require_input_token = true` 时启用）**：
  - 优先读取请求头 `Authorization: Bearer <input_access_token>`，兼容 JSON Body 中的 `token` 字段。
  - 若需要对接无法配置 Header/Body 密钥的第三方回调，可将 `require_input_token` 设为 `false` 退化为单 URL Token 模式。

### 调用示例

```bash
curl -X POST "http://127.0.0.1:5000/v1/webhook/<url_access_token>" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <input_access_token>" \
  -d '{
    "sender": "ci-bot",
    "time": "2026-12-01T12:00:00Z",
    "platform": ["DingTalk"],
    "message": {
      "type": "text",
      "content": [
        {
          "type": "text",
          "title": "部署通知",
          "body": "PushCat 服务已成功发布。"
        }
      ]
    }
  }'
```

---

## 🧩 如何扩展新插件

1. **新增发信平台**：在 `pushWork/` 下继承 `core.plugins.SenderPlugin`，实现 `name`、`is_enabled()` 和 `async def send(message: PushMessage) -> SendResult`，并在 `create_default_plugins()` 中注册。
2. **新增消息处理器**：在 `msgedit/` 下继承 `core.plugins.ProcessorPlugin`，设置优先级 `order` 并实现 `async def process(message: PushMessage) -> PushMessage | None`（返回 `None` 即可拦截消息）。
3. **新增收信通道**：在 `httpServer/receivers/` 下继承 `core.plugins.ReceiverPlugin`，在 `build_router(pipeline)` 中完成专属鉴权与格式转换后调用 `await pipeline.dispatch(push_msg)`。

---

## 🧪 测试与代码检查

```bash
flake8 .
pytest -v
```
