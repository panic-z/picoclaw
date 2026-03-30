# PicoClaw

> 从零构建 AI Agent 框架的学习项目　[English](README.en.md)

这是一个**以学习为目的**的个人项目，目标是通过亲手实现一个完整的 AI Agent 框架，深入理解其核心机制。

参考来源：[shareAI-lab/claw0](https://github.com/shareAI-lab/claw0)

## 学什么？

| 模块 | 核心概念 |
|------|----------|
| **Agent Loop** | 工具调用循环、多轮对话管理、安全级别控制 |
| **多通道交付** | CLI / 飞书 / Telegram / Discord / WebSocket |
| **主动行为** | 心跳服务、Cron 调度、Standing Orders |
| **世界感知** | RSS、GitHub、日历、本地 Git、系统状态监控 |
| **记忆系统** | 工作记忆、情节记忆、自动提取与合并、语义搜索 |
| **子 Agent 派生** | 隔离会话、深度限制、结果回传 |
| **弹性机制** | API Key 轮换、模型降级链、上下文截断 |
| **适应性智能** | 交互模式分析、通知预算、自适应语气 |

## 项目结构

```
picoclaw/
├── picoclaw/
│   ├── core/           # Agent 循环与配置
│   ├── providers/      # LLM 接入（Anthropic / OpenAI）
│   ├── tools/          # 工具系统（注册、装饰器、内置工具）
│   ├── agents/         # Agent 生命周期管理
│   ├── channels/       # 多通道接入（CLI / 飞书 / Telegram / Discord / WS）
│   ├── memory/         # 记忆系统（存储、搜索、提取、合并）
│   ├── scheduling/     # 主动调度（心跳、Cron）
│   ├── monitors/       # 世界感知（RSS / GitHub / 日历 / Git / 系统）
│   ├── spawning/       # 子 Agent 派生
│   ├── resilience/     # 弹性机制（Key 轮换、模型降级）
│   ├── adaptive/       # 适应性智能（模式追踪、通知预算、情感信号）
│   ├── cli/            # CLI 入口
│   └── tui/            # 终端 UI 入口
├── tests/              # 测试套件
├── docs/               # 功能文档
└── pyproject.toml
```

## 技术栈

- **语言：** Python 3.11+
- **LLM：** Anthropic SDK、OpenAI SDK
- **Web / WS：** Flask、websockets
- **异步：** asyncio、aiohttp
- **持久化：** JSONL（无 SQLite 依赖）
- **终端 UI：** Rich
- **调度：** croniter、APScheduler
- **配置：** YAML、Pydantic
- **测试：** pytest、pytest-asyncio
- **代码质量：** Ruff

## 安装

**前置要求：** Python 3.11+

```bash
# 克隆项目
git clone <repo-url>
cd picoclaw

# 创建虚拟环境
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

# 安装依赖
pip install -e .

# 开发依赖（测试 + lint）
pip install -e ".[dev]"
```

## 配置

在项目根目录创建 `.env` 文件：

```env
ANTHROPIC_API_KEY=your_key_here
# 或
OPENAI_API_KEY=your_key_here
```

## 使用

```bash
# CLI 模式
picoclaw

# 终端 UI 模式
picoclaw-tui
```

## 开发

```bash
# 运行测试
pytest

# 异步测试
pytest tests/ -v

# 代码 lint
ruff check picoclaw/

# 格式化
ruff format picoclaw/
```

## 内置工具

| 工具 | 说明 |
|------|------|
| `files` | 文件读写、目录操作 |
| `shell` | Shell 命令执行 |
| `web` | HTTP 请求、网页抓取 |
| `scheduling` | 定时任务管理 |
| `spawning` | 子 Agent 派生 |
| `workspace` | 工作区管理 |

## 运行时数据

框架运行时数据保存在 `.picoclaw/` 目录：

```
.picoclaw/
├── agents/     # Agent 配置与状态
├── sessions/   # 会话历史
├── memory/     # 记忆存储（JSONL）
├── logs/       # 运行日志
└── delivery/   # 消息投递记录
```

---

*不追求生产可用，只追求看懂、写懂、改懂。*
