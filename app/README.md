# Web 应用

AI 对冲基金的 Web 应用是一套完整的前后端系统，让你在本地电脑上通过浏览器界面运行 AI 驱动的 A 股对冲基金。

<img width="1721" alt="Screenshot 2025-06-28 at 6 41 03 PM" src="https://github.com/user-attachments/assets/b95ab696-c9f4-416c-9ad1-51feb1f5374b" />

## 概览

Web 应用由两部分组成：

- **后端**：FastAPI 应用，提供 REST API 驱动对冲基金分析与回测
- **前端**：React / Vite 应用，提供可视化界面控制与展示对冲基金运作

## 目录

- [🚀 快速开始（面向非技术用户）](#-快速开始面向非技术用户)
  - [方式一：使用 1 行脚本（推荐）](#方式一使用-1-行脚本推荐)
  - [方式二：使用 npm](#方式二使用-npm)
- [🛠️ 手动安装（面向开发者）](#️-手动安装面向开发者)
  - [前置条件](#前置条件)
  - [安装步骤](#安装步骤)
  - [运行应用](#运行应用)
- [详细文档](#详细文档)
- [免责声明](#免责声明)
- [常见问题](#常见问题)

## 🚀 快速开始（面向非技术用户）

**一行命令完成安装与启动：**

### 方式一：使用 1 行脚本（推荐）

#### Mac / Linux：

```bash
./run.sh
```

如果提示 `permission denied`，先执行：

```bash
chmod +x run.sh && ./run.sh
```

或：

```bash
bash run.sh
```

#### Windows：

```cmd
run.bat
```

### 方式二：使用 npm

```bash
cd app && npm install && npm run setup
```

**就这样！** 脚本会自动完成：

1. 检查依赖（Node.js、Python、Poetry）
2. 自动安装所有依赖
3. 启动前端与后端
4. **自动打开浏览器** 访问应用

**环境要求：**

- [Node.js](https://nodejs.org/)（自带 npm）
- [Python 3](https://python.org/)
- [Poetry](https://python-poetry.org/)

**启动后可访问：**

- 前端 Web 界面：http://localhost:5173
- 后端 API：http://localhost:8000
- API 文档：http://localhost:8000/docs

---

## 🛠️ 手动安装（面向开发者）

如果你想对每个组件有更精细的控制：

### 前置条件

- Node.js + npm（用于前端）
- Python 3.11 + Poetry（用于后端）

### 安装步骤

1. 克隆仓库：

```bash
git clone https://github.com/virattt/ai-hedge-fund.git
cd ai-hedge-fund
```

2. 配置环境变量：

```bash
# 在项目根目录创建 .env
cp .env.example .env
```

3. 编辑 `.env`，填入你的 LLM API Key：

```bash
# 推荐 DeepSeek：对 A 股中文财报理解更好，价格也更便宜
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

> **注意**：本项目面向 **A 股市场**，行情数据由 [akshare](https://akshare.akfamily.xyz/) 提供（免费、无需账户），**不需要** `FINANCIAL_DATASETS_API_KEY`。

4. 安装 Poetry（如未安装）：

```bash
curl -sSL https://install.python-poetry.org | python3 -
```

5. 安装主项目依赖：

```bash
# 在项目根目录
poetry install
```

6. 安装后端依赖：

```bash
cd app/backend
pip install -r requirements.txt  # 如果有 requirements.txt
# 或
poetry install                    # 如果有 pyproject.toml
```

7. 安装前端依赖：

```bash
cd app/frontend
npm install   # 或 pnpm install / yarn install
```

### 运行应用

1. 启动后端服务：

```bash
# 在一个终端，进入 backend 目录
cd app/backend
poetry run uvicorn main:app --reload
```

2. 启动前端应用：

```bash
# 在另一个终端，进入 frontend 目录
cd app/frontend
npm run dev
```

访问地址：

- 前端：http://localhost:5173
- 后端 API：http://localhost:8000
- API 文档：http://localhost:8000/docs

## 详细文档

- [后端文档](./backend/README.md)
- [前端文档](./frontend/README.md)

## 免责声明

本项目 **仅供教育与研究目的**：

- 不用于真实交易或投资
- 不提供任何保证或承诺
- 作者不对任何经济损失承担责任
- 请咨询专业理财顾问后再做投资决策

使用本软件即表示你同意仅将其用于学习目的。

## 常见问题

### "Command not found: uvicorn" 错误

如果启动脚本报：

```bash
[ERROR] Backend failed to start. Check the logs:
Command not found: uvicorn
```

**解决方案：**

1. **清理 Poetry 虚拟环境：**
   ```bash
   cd app/backend
   poetry env remove --all
   poetry install
   ```

2. **或强制重装：**
   ```bash
   cd app/backend
   poetry install --sync
   ```

3. **验证安装：**
   ```bash
   cd app/backend
   poetry run python -c "import uvicorn; import fastapi"
   ```

### Python 版本问题

- **推荐 Python 3.11**：Python 3.13+ 可能有兼容性问题
- **查看版本：** `python --version`
- **切换版本**（可用 pyenv / conda 等）

### 环境变量问题

- **确认根目录有 `.env`**
- **从模板复制：** `cp .env.example .env`
- **填入 API Key**

### 权限问题（Mac / Linux）

如果遇到 `permission denied`：

```bash
chmod +x run.sh
./run.sh
```

### 端口被占用

如果 8000 或 5173 端口被占：

- **杀掉旧进程：** `pkill -f "uvicorn\|vite"`
- **或修改脚本用其他端口**

### akshare 连接失败

如果看到 `RemoteDisconnected` 或 `Connection aborted`：

- **东财接口偶发限流**，系统会自动重试并走 Sina 备用源
- **确认网络连通**：`curl -I https://push2.eastmoney.com`
- **避开交易时段集中请求**：早盘开盘时段东财接口最繁忙

### 获取帮助

- 查看 [GitHub Issues](https://github.com/virattt/ai-hedge-fund/issues)
- 关注 [Twitter](https://x.com/virattt) 获取更新
