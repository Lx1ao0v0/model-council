# Model Council · 模型议事厅

一个可自托管的多模型圆桌会议应用：多个 AI 席位分别提出方案、交叉质询、收敛争议并形成可执行结论。

前端是游戏化的魔法议会场景，包含角色席位、主持人、流式发言动画、骨架屏、暗/亮主题、自定义角色与结算卷轴。后端使用独立 SQLite 数据库，支持 OpenAI Chat Completions 和 Anthropic Messages 兼容接口。

> 本项目与各模型厂商无隶属、合作或代言关系。代码采用 MIT；社区角色美术位于独立仓库，采用 CC BY-NC-SA 4.0。

## 功能

- **独立链路**：每个席位使用独立 API 槽口和会话上下文，`chain_id + speech_id` 隔离事件。
- **同轮不可见**：同轮独立立论互不可见，下一轮才进入公共历史。
- **推进义务**：每次发言必须包含推进动作；质询必须给出验证办法，无证据时记录缺失证据。
- **阶段状态机**：开场、独立立论、交叉质询、收敛、裁定，支持暂停、继续、跳过和结束。
- **SSE 持久化重放**：事件与快照同事务落库，断线后按 `Last-Event-ID` 重放。
- **成本控制**：单次会议预算、每用户每日预算、全站每日总闸、调用前原子预留与调用后结算。
- **安全默认值**：API Key 加密存储且不回传明文；属主隔离；写接口 CSRF 校验；请求体和模型输出长度限制。
- **可扩展 Provider**：新增协议只需实现 `BaseProvider.generate_json()` 并注册。

## 快速开始

### 本地 Python

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

打开：

- 议事厅：http://127.0.0.1:8787/roundtable/
- 管理配置：http://127.0.0.1:8787/admin/roundtable

首次启动会生成 `config/roundtable.db` 和 `config/roundtable.key`。这两个文件以及 `config/session.key` 都不应提交或公开。

### Docker

```bash
cp .env.example .env
# 编辑 .env，设置 COUNCIL_ADMIN_PASSWORD
docker compose up --build -d
```

默认只绑定 `127.0.0.1:8787`。公网部署请配置 HTTPS 反向代理，并设置：

```dotenv
COUNCIL_ADMIN_PASSWORD=replace-with-a-long-random-password
COUNCIL_SECRET_KEY=replace-with-a-long-random-secret
COUNCIL_COOKIE_SECURE=1
```

## 配置模型

1. 打开管理页，新增 API 槽口。
2. 填写服务地址、模型 ID 和 API Key。
3. 为至少两个启用席位绑定槽口。
4. 可选：绑定一个主持人槽口；不绑定时由第一位参会席位完成裁定。
5. 返回议事厅，选择议题并创建会议。

支持地址形式：

```text
https://api.example.com
https://api.example.com/v1
https://api.example.com/v1/chat/completions
```

Anthropic Messages 兼容接口支持根域名、`/v1` 或完整 `/v1/messages`。

## 架构

```text
frontend/roundtable       原生 HTML/CSS/JS，IIFE + Roundtable 命名空间
backend/roundtable/
  routes.py               REST、管理接口、SSE
  engine.py              阶段状态机、独立链路、预算结算
  db.py                  加密密钥、会议快照、事件与 Token 账本
  prompts.py             人格提示词、推进义务、输出校验
  providers/             OpenAI / Anthropic 兼容协议
contracts/                OpenAPI 与事件 JSON Schema（位于前端目录）
tests/test_roundtable.py  单元与路由回归测试
```

单进程部署使用线程锁和 SQLite 事务保证预算与事件一致性。当前 Docker 配置固定为 1 个 worker；多 worker 部署前应把预算账本迁移到支持行锁的数据库，并增加跨进程会议协调。

## 开发

```bash
pip install -r requirements.txt
pytest -q
```

写接口需要 `X-Roundtable-CSRF: 1` 自定义头，前端请求层会自动添加。直接调用 API 的脚本也应添加该头。

## 社区美术包

主仓库不包含第三方社区立绘。可选美术包：

https://github.com/Lx1ao0v0/model-council-art

美术包采用 **CC BY-NC-SA 4.0**，不是 MIT，不允许商业使用。安装后可在管理页把席位立绘路径改为：

```text
assets/characters/claude.webp
```

也可直接在议事厅的“自定义席位”中上传自己的图片。上传图片仅保存在当前浏览器的 localStorage 中。

## 安全说明

- 不要公开 `config/` 目录、`.env`、API Key 或会议数据库。
- 不要在没有管理员密码的情况下将服务暴露到公网。
- Provider 服务地址由管理员配置；只配置可信地址。
- 模型输出被视为不可信输入，字段会按长度截断，前端渲染会做 HTML 转义。
- 服务崩溃后未结算的 Token 预留保守保留至次日，避免远端计费与本地预算不一致。

## 许可

代码与文档：[MIT](LICENSE)。第三方依赖保留各自许可。

社区美术包：[CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/)，详见美术仓库的 `NOTICE.md`。
