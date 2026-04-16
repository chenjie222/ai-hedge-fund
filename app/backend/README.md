# AI 对冲基金 - 后端 [WIP] 🚧

> 本项目仍在开发中，进展请关注 [Twitter](https://x.com/virattt)。

这是 AI 对冲基金项目的后端服务，基于 FastAPI 提供 REST API，让你通过 Web 界面驱动整套 A 股对冲基金系统。

## 概览

本后端是一个 FastAPI 应用，作为 AI 对冲基金的服务端组件，对外暴露：

- 运行对冲基金分析的接口
- 历史回测接口
- Flows / Flow Runs 管理接口
- Ollama 本地模型管理接口
- API Key 凭据管理接口

后端配合前端应用使用，用户可在浏览器中完整操作 AI 对冲基金系统。

## 安装

### 使用 Poetry

1. 克隆仓库：

```bash
git clone https://github.com/virattt/ai-hedge-fund.git
cd ai-hedge-fund
```

2. 安装 Poetry（如未安装）：

```bash
curl -sSL https://install.python-poetry.org | python3 -
```

3. 安装依赖：

```bash
# 在项目根目录
poetry install
```

4. 配置环境变量：

```bash
# 在项目根目录创建 .env
cp .env.example .env
```

5. 编辑 `.env`，填入 LLM API Key：

```bash
# 推荐 DeepSeek（对 A 股中文财报理解更好、更便宜）
DEEPSEEK_API_KEY=your-deepseek-api-key

# 或者用其他供应商
OPENAI_API_KEY=your-openai-api-key
# GROQ_API_KEY=your-groq-api-key
# ANTHROPIC_API_KEY=your-anthropic-api-key

# 可选：启用 QMT / xtquant 加速层（需本地迅投客户端）
# QMT_ENABLED=true
# QMT_PATH=C:\迅投极速策略交易系统\userdata_mini
# QMT_ACCOUNT=12345678
```

> **说明**：本项目面向 **A 股市场**，行情与财务数据由 [akshare](https://akshare.akfamily.xyz/) 提供（免费、无需账户）。不再需要 `FINANCIAL_DATASETS_API_KEY`。

## 启动服务

启动开发服务器：

```bash
# 进入后端目录
cd app/backend

# 启动 FastAPI（含 hot-reload）
poetry run uvicorn main:app --reload
```

访问地址：

- API 入口：http://localhost:8000
- API 文档（Swagger UI）：http://localhost:8000/docs

## API 接口

| Method | Path | 说明 |
|---|---|---|
| `POST` | `/hedge-fund/run` | 用指定参数运行 AI 对冲基金 |
| `POST` | `/backtest/run` | 运行历史回测 |
| `GET`  | `/flows` | 列出已保存的 flow |
| `POST` | `/flow-runs` | 创建一次 flow 运行 |
| `GET`  | `/ollama/models` | 列出本地 Ollama 模型 |
| `POST` | `/api-keys` | 保存加密后的第三方 Key |
| `GET`  | `/ping` | 健康检查 |

完整接口定义见启动后的 `/docs` Swagger 页面。

## A 股适配说明

后端调用的数据层（`src/tools/api.py`）已完全 A 股化：

- **行情**：`get_prices` 通过 akshare 获取 qfq 前复权日 K，指数代码（`000300` 沪深 300 等）走指数接口
- **财务指标**：`get_financial_metrics` 由三大报表派生 20+ 比率（ROE / 净利率 / 毛利率 / D/E / PE / PB 等）
- **line items**：35+ 逻辑字段（`revenue` / `net_income` / `free_cash_flow` / `total_debt` 等）映射到东财 CAS 报表字段
- **大股东变动**：`get_insider_trades` 从 `stock_ggcg_em` 过滤单 ticker
- **新闻**：`get_company_news` 来自东财
- **市值**：三级 fallback（东财 spot → Sina `outstanding_share × close` → 财报派生）

回测引擎内置 A 股规则：T+1、涨跌停拒单、禁做空、沪深交易日历、沪深 300 基准、`sqrt(244)` 波动率年化。

## 项目结构

```
app/backend/
├── api/                      # API 层（预留扩展）
├── models/                   # 领域模型
│   ├── __init__.py
│   └── schemas.py            # Pydantic schema 定义
├── routes/                   # API 路由
│   ├── __init__.py           # 路由注册
│   ├── hedge_fund.py         # 对冲基金运行接口
│   ├── backtest.py           # 回测接口
│   ├── flows.py              # Flow 管理
│   ├── flow_runs.py          # Flow 运行记录
│   ├── ollama.py             # Ollama 本地模型管理
│   ├── api_keys.py           # 第三方 Key 管理
│   └── health.py             # 健康检查
├── services/                 # 业务逻辑
│   ├── graph.py              # Agent 图调度
│   └── portfolio.py          # 组合管理
├── __init__.py
└── main.py                   # FastAPI 入口
```

## 免责声明

本项目 **仅供教育与研究目的**：

- 不用于真实交易或投资
- 不提供任何保证或承诺
- 作者不对任何经济损失承担责任
- 请咨询专业理财顾问后再做投资决策

使用本软件即表示你同意仅将其用于学习目的。
