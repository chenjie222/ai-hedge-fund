# AI 对冲基金（A 股版）

这是一个基于 AI 的对冲基金原型项目，目标是探索 AI 在交易决策中的应用。**本项目仅供学习与研究使用，不构成任何投资建议，也不用于真实交易。**

本项目面向 **A 股（中国）市场**，数据源默认使用 [akshare](https://akshare.akfamily.xyz/)（免费、无需账户），可选择启用 **QMT / xtquant** 作为加速层。

## 多 Agent 协作体系

系统由 19 个 Agent 协作完成决策：

| # | Agent | 定位 |
|---|---|---|
| 1 | Aswath Damodaran（估值教父） | 聚焦故事、数据与纪律化估值 |
| 2 | Ben Graham（价值投资鼻祖） | 只买带足够安全边际的深度价值股 |
| 3 | Bill Ackman（激进投资者） | 重仓出击，推动公司变革 |
| 4 | Cathie Wood（成长女皇） | 相信颠覆性创新的长期力量 |
| 5 | Charlie Munger（巴菲特搭档） | 以合理价格买入卓越公司 |
| 6 | Michael Burry（大空头原型） | 逆向深度价值猎手 |
| 7 | Mohnish Pabrai（"Dhandho" 投资者） | 低风险翻倍机会 |
| 8 | Nassim Taleb（黑天鹅分析师） | 聚焦尾部风险、反脆弱与非对称回报 |
| 9 | Peter Lynch（生活化投资大师） | 在日常生活里发掘"十倍股" |
| 10 | Phil Fisher（质量成长派） | 深入"闲聊调研"的成长研究 |
| 11 | Rakesh Jhunjhunwala（印度大牛） | 成长 + 特许权 |
| 12 | Stanley Druckenmiller（宏观传奇） | 捕捉非对称成长机会 |
| 13 | Warren Buffett（奥马哈先知） | 以合理价格买卓越公司 |
| 14 | Valuation Agent | 计算内在价值并生成交易信号 |
| 15 | Sentiment Agent | 分析市场情绪并生成信号 |
| 16 | Fundamentals Agent | 分析基本面并生成信号 |
| 17 | Technicals Agent | 分析技术指标并生成信号 |
| 18 | Risk Manager | 计算风险指标并设置仓位上限 |
| 19 | Portfolio Manager | 综合所有信号，输出最终交易决策 |

> **注意**：本系统不会执行任何真实交易。

## 免责声明

本项目 **仅供教育与研究目的**：

- 不用于真实交易或投资
- 不提供投资建议或收益保证
- 作者不对任何经济损失承担责任
- 请咨询专业理财顾问后再做投资决策
- 历史表现不代表未来收益

使用本软件即表示你同意仅将其用于学习目的。

## 目录
- [安装](#安装)
- [运行](#运行)
  - [⌨️ 命令行](#️-命令行)
  - [🎓 分析师详细介绍](#-分析师详细介绍)
  - [🤖 全自动流水线](#-全自动流水线盘前自选股--模拟盘)
  - [🖥️ Web 应用](#️-web-应用)
- [项目结构概览](#项目结构概览)
- [贡献指南](#贡献指南)
- [功能建议](#功能建议)
- [许可证](#许可证)

## 安装

无论使用 Web 应用还是命令行，都需要先完成安装与 API Key 配置。

### 1. 克隆仓库

```bash
git clone https://github.com/virattt/ai-hedge-fund.git
cd ai-hedge-fund
```

### 2. 配置 API Key

复制 `.env.example` 为 `.env`：

```bash
cp .env.example .env
```

编辑 `.env` 填入你的 LLM Key：

```bash
# 推荐 DeepSeek：中文财报理解更好、更便宜
DEEPSEEK_API_KEY=your-deepseek-api-key

# 或者使用其他供应商
OPENAI_API_KEY=your-openai-api-key
# ANTHROPIC_API_KEY=your-anthropic-api-key
# GROQ_API_KEY=your-groq-api-key
```

**必填**：至少配置一个 LLM Key（`DEEPSEEK_API_KEY` / `OPENAI_API_KEY` / `GROQ_API_KEY` / `ANTHROPIC_API_KEY` 任选其一）。

### A 股行情数据

本项目面向 **A 股市场**，行情与财务数据由 [akshare](https://akshare.akfamily.xyz/) 提供（免费、无需账户），并可选启用 **QMT / xtquant** 作为加速层。

- `akshare` 会通过 `poetry install` 自动安装
- 如要启用 QMT 加速层：
  1. 安装 QMT 客户端随附的 `xtquant` wheel 包
  2. 保持**迅投极速策略交易系统**桌面端运行并登录
  3. 在 `.env` 中设置：
     ```bash
     QMT_ENABLED=true
     QMT_PATH=C:\迅投极速策略交易系统\userdata_mini
     QMT_ACCOUNT=12345678
     ```
  - 当 QMT 不可用时，会自动降级回 akshare（不会中断）
- **不再需要** `FINANCIAL_DATASETS_API_KEY`

### 内置的 A 股规则

- **T+1**：当天买入的股票次日才能卖出
- **涨跌停**：
  - 主板 ±10%
  - 创业板 / 科创板 ±20%
  - 北交所 ±30%
  - ST 股 ±5%
  - 触及限价的委托会被拒单
- **禁止做空**：只有 `buy` / `sell` / `hold` 三种动作
- **交易日历**：回测循环使用 akshare 官方交易日历
- **基准**：沪深 300（`000300.SH`）
- **波动率年化系数**：`sqrt(244)`（A 股年均交易日）

### 支持的 ticker 格式

下列格式均可接受，内部统一为 `{code}.{SH|SZ|BJ}`：

| 输入 | 归一化后 |
|---|---|
| `600519` | `600519.SH` |
| `000001` | `000001.SZ` |
| `sh600519` / `SH600519` | `600519.SH` |
| `sz000001` | `000001.SZ` |
| `300750` | `300750.SZ`（创业板） |
| `688981` | `688981.SH`（科创板） |
| `835174` | `835174.BJ`（北交所） |
| `600519.SH` | `600519.SH`（直接透传） |

同时支持指数代码：`000300`（沪深 300）、`000001`（上证综指）、`399001`（深证成指）、`399006`（创业板指）。

## 运行

### ⌨️ 命令行

命令行方式更适合自动化、脚本化与集成场景。

#### 快速开始

1. 安装 Poetry（如未安装）：

```bash
curl -sSL https://install.python-poetry.org | python3 -
```

2. 安装依赖：

```bash
poetry install
```

#### 跑一次 AI 对冲基金分析

```bash
# 贵州茅台 + 五粮液 + 宁德时代（ticker 格式可混用）
poetry run python src/main.py --tickers 600519,000858,300750
```

使用 `--ollama` 可切换到本地 LLM：

```bash
poetry run python src/main.py --tickers 600519,000858 --ollama
```

可选地指定分析时间段：

```bash
poetry run python src/main.py --tickers 600519,000858 \
  --start-date 2024-06-01 --end-date 2024-12-01
```

只启用部分分析师：

```bash
poetry run python src/main.py --tickers 600519 \
  --analysts fundamentals_analyst,technicals_analyst,warren_buffett
```

使用全部分析师：

```bash
poetry run python src/main.py --tickers 600519 --analysts-all
```

#### 运行回测

```bash
poetry run python src/backtester.py --tickers 600519,000858 \
  --start-date 2023-01-01 --end-date 2025-01-01 \
  --initial-cash 1000000
```

> `--ollama` / `--start-date` / `--end-date` 等参数在回测中同样可用。

### 💻 Windows 命令行指南

Windows 下可以使用三种 shell，都已验证可用。**Windows 必须设置 `PYTHONIOENCODING=utf-8`**，否则 Rich 进度条里的 ✓ 符号会触发 GBK 编码报错。

#### 方式 A：`.bat` 一键脚本（推荐）

项目根目录已包含 `run-cli.bat` 和 `run-backtest.bat`，直接用：

```cmd
REM 指定分析师（最快，3-5 分钟）
run-cli.bat --tickers 600519 --model deepseek-v3.1 ^
  --analysts warren_buffett,michael_burry,fundamentals_analyst,valuation_analyst

REM 全部 19 个分析师（10-15 分钟）
run-cli.bat --tickers 600519 --model deepseek-v3.1 --analysts-all

REM 多股票 + 指定时段
run-cli.bat --tickers 600519,000858,300750 ^
  --start-date 2024-06-01 --end-date 2024-12-31 ^
  --model deepseek-v3.1 --analysts-all

REM 历史回测
run-backtest.bat --tickers 600519 ^
  --start-date 2023-01-01 --end-date 2025-01-01 ^
  --initial-cash 1000000 --model deepseek-v3.1
```

> `.bat` 脚本内部已帮你自动 `cd` 到项目目录并设置 `PYTHONIOENCODING=utf-8` 与 `PYTHONPATH=.`，不用手动配。

#### 方式 B：PowerShell（Windows 11 默认）

```powershell
cd D:\work\code\ai-hedge-fund
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONPATH = "."

python src\main.py --tickers 600519 --model deepseek-v3.1 --analysts-all
```

多行续接（反引号 `` ` ``）：

```powershell
python src\main.py `
  --tickers 600519,000858,300750 `
  --start-date 2024-06-01 --end-date 2024-12-31 `
  --model deepseek-v3.1 `
  --analysts warren_buffett,michael_burry,fundamentals_analyst,valuation_analyst
```

#### 方式 C：CMD（传统命令提示符）

```cmd
cd /d D:\work\code\ai-hedge-fund
set PYTHONIOENCODING=utf-8
set PYTHONPATH=.

python src\main.py --tickers 600519 --model deepseek-v3.1 --analysts-all
```

多行续接（`^` 后不能有空格）：

```cmd
python src\main.py ^
  --tickers 600519,000858,300750 ^
  --start-date 2024-06-01 --end-date 2024-12-31 ^
  --model deepseek-v3.1 ^
  --analysts warren_buffett,michael_burry,fundamentals_analyst,valuation_analyst
```

#### 方式 D：Git Bash / WSL（Linux 风格）

```bash
cd /d/work/code/ai-hedge-fund
export PYTHONIOENCODING=utf-8
export PYTHONPATH=.

python src/main.py --tickers 600519 --model deepseek-v3.1 --analysts-all
```

#### 可选分析师列表

`--analysts` 可填入下列任意子集（逗号分隔）：

**投资大师（需 LLM）**：`warren_buffett` / `charlie_munger` / `ben_graham` /
`bill_ackman` / `cathie_wood` / `michael_burry` / `mohnish_pabrai` /
`nassim_taleb` / `peter_lynch` / `phil_fisher` / `rakesh_jhunjhunwala` /
`stanley_druckenmiller` / `aswath_damodaran`

**定量分析师**：`fundamentals_analyst`（纯规则，最快）/ `technical_analyst` / `valuation_analyst`
/ `growth_analyst` / `sentiment_analyst` / `news_sentiment_analyst`

> Risk Manager 和 Portfolio Manager 会自动加入，不需要在 `--analysts` 里写。

## 🎓 分析师详细介绍

本项目的 19 个 Agent 按策略流派分组。**投资大师**通过 LLM 做定性推理，**定量分析师**用硬编码指标打分。

### 投资大师（13 位）

#### 🟦 深度价值派（看账面、找便宜货）

##### `ben_graham` — 本杰明·格雷厄姆
- **身份**：价值投资鼻祖，巴菲特老师
- **核心理念**：只买带足够安全边际的"隐形财富"
- **关键指标**：
  - **Graham Number** = √(22.5 × EPS × BVPS)，低于此数视为便宜
  - **NCAV**（流动资产 − 总负债）≥ 市值 → 净净股
  - 流动比 ≥ 2.0（流动性强）
  - 负债比 < 0.5（财务保守）
  - EPS 连续正数年份占比 ≥ 80%
- **决策门槛**：综合评分 ≥ 最大分的 70% → 看多
- **适用场景**：传统制造、消费、银行等稳态行业。A 股"破净"银行股是典型目标

##### `michael_burry` — 迈克尔·伯里
- **身份**：《大空头》原型，深度价值 + 对立情绪猎手
- **核心理念**：当市场恐慌时找被错杀的优质资产
- **关键指标**：
  - P/B < 0.5（深度折价）
  - 总债务 / 总资产 < 0.3（财务安全）
  - 内部人净购买 > 总交易 30%（管理层在抄底）
  - 新闻情绪负面但基本面未恶化
- **适用场景**：政策打压后的行业（教培、房地产、互联网），或被"人所共弃"的周期底部

##### `mohnish_pabrai` — 莫尼斯·帕布莱
- **身份**："Dhandho" 投资者，主打低风险翻倍机会
- **核心理念**：下行保护第一，上行翻倍空间第二
- **关键指标 & 权重**：
  - 下行保护 45%（债务 < 0.5×权益、现金充足）
  - 估值 35%（FCF 收益率 vs 国债利率）
  - 翻倍潜力 20%（当前价距 2× 目标的距离）
- **决策门槛**：综合分 ≥ 7.5/10 → 看多；≤ 4.0 → 看空
- **适用场景**：简单业务 + 高 FCF 收益率，如公用事业、垄断型港口

#### 🟩 质量复利派（买好公司，长期持有）

##### `warren_buffett` — 沃伦·巴菲特
- **身份**：奥马哈先知
- **核心理念**：以合理价格买入卓越公司，长期持有
- **六维打分**：
  1. 基本面（营收、利润、FCF 的质量）
  2. 连续性（增长是否稳定）
  3. 护城河（ROE > 15%）
  4. 定价权（FCF / 净利润比）
  5. 账面价值复合增速
  6. 管理层资本配置（回购/分红）
- **决策逻辑**：内在价值 vs 市价 → 算出安全边际
- **A 股典型目标**：贵州茅台、五粮液、招商银行、格力电器

##### `charlie_munger` — 查理·芒格
- **身份**：巴菲特搭档，多元思维模型大师
- **核心理念**：宁可要"高品质的贵"，也不要"低品质的便宜"
- **权重**：护城河 35% + 管理 25% + 业务可预测性 25% + 估值 15%
- **关键指标**：
  - ROIC（投资资本回报率）长期高于平均
  - 内部人交易显示管理层在买入
  - 收入/利润 10 年趋势稳定
- **门槛**：总分 ≥ 7.5/10 看多，≤ 5.5 看空

##### `phil_fisher` — 菲利普·费雪
- **身份**：质量成长派开山祖师（"闲聊调研"方法论）
- **核心理念**：深入研究优质成长公司，长期持有
- **关键指标**：
  - 营收增长的持续性与加速度
  - R&D 强度（研发占营收比）
  - 毛利率 > 50%（技术壁垒或品牌壁垒）
  - 负债/权益 < 1.0
- **A 股适合**：医药（恒瑞、爱尔眼科）、科技（中芯国际、韦尔股份）

#### 🟨 成长派（押注未来增速）

##### `cathie_wood` — 凯西·伍德
- **身份**：ARK 投资"女皇"，颠覆性创新派
- **核心理念**：相信技术创新带来指数级成长，容忍短期高波动
- **打分档位**：
  - 营收增速 > 100% / 50% / 20% 分别得 3 / 2 / 1 分
  - 毛利率改善 > 5% 得 2 分
  - R&D 强度 > 15% 得 3 分
  - 运营杠杆（收入增速 > 成本增速）得 2 分
- **DCF 假设**：增速 20%、折现率 15%、末端倍数 25×
- **A 股适合**：宁德时代、比亚迪、药明康德、科创板标的

##### `peter_lynch` — 彼得·林奇
- **身份**：富达麦哲伦基金传奇，"生活化投资"代言人
- **核心理念**：GARP（Growth At Reasonable Price），找"十倍股"
- **权重**：增长 30% + 估值 25% + 基本面 20% + 情绪 15% + 内部人 10%
- **关键指标**：
  - PEG 比率（PE ÷ 增长率）< 1.0
  - 债务 < 0.5 × 权益
  - 内部人持续买入
- **A 股适合**：消费类（海天味业、伊利股份、安踏体育）

##### `bill_ackman` — 比尔·阿克曼
- **身份**：Pershing Square 创始人，激进投资者
- **核心理念**：质量 + 催化剂 + 折价
- **关键指标**：
  - ROE > 15%（竞争优势）
  - 累计营收增长 > 50%
  - 激进主义信号：营收高增但利润偏低（管理层有改善空间）
  - 债权益比 < 1.0 大多数时期
- **DCF**：增速 6%、折现率 10%、末端倍数 15×
- **安全边际门槛**：MOS > 30% 得 3 分，> 10% 得 1 分

##### `rakesh_jhunjhunwala` — 拉凯什·金君瓦拉
- **身份**：印度"股神"
- **核心理念**：成长 + 特许权 + 严格安全边际
- **关键指标**：
  - 净利润 & EPS 增速
  - 运营利润 > 15%
  - 当前比率 > 1.5
  - FCF 转化率 > 80%（净利润中多少转成现金）
- **门槛**：MOS ≥ 30% 看多；≤ -30% 看空
- **A 股适合**：新兴市场小盘成长股

#### 🟥 宏观 / 动量 / 尾部派

##### `stanley_druckenmiller` — 斯坦利·德鲁肯米勒
- **身份**：宏观传奇，索罗斯前搭档
- **核心理念**：押注非对称回报（下行有限，上行巨大）
- **关键指标**：
  - 营收增速加速度
  - 利润率扩张
  - 价格动量（趋势跟随）
  - 情绪转向信号
- **适用场景**：行业景气拐点（如半导体周期、猪周期）

##### `nassim_taleb` — 纳西姆·塔勒布
- **身份**：《黑天鹅》《反脆弱》作者
- **核心理念**：凸性配置，容忍小损失以博取极大收益
- **关键指标**：
  - 价格偏度（skewness）与峰度（kurtosis）
  - 期权隐含波动率 vs 已实现波动率
  - 债务 / 收入 < 1.0（尾部风险低）
  - 内部人买入 + 负债减少
- **适用场景**：宏观不确定性高、黑天鹅事件敏感时期

##### `aswath_damodaran` — 阿斯瓦特·达摩达兰
- **身份**：NYU 教授，"估值教父"
- **核心理念**：讲故事 + 数据 + 纪律化估值
- **关键框架**：
  - **FCFF-DCF** + CAPM 成本（股本成本 = 无风险率 + β × ERP）
  - 5 年预测期 + 2-3% 末端增速 + 8-10% WACC
  - PE / 前向 PE / 行业中位数交叉验证
- **适用场景**：并购评估、成熟行业估值

---

### 定量分析师（6 位）

> 全部硬编码指标打分，**不调用 LLM**，跑得快。可单独使用或组合。

#### `fundamentals_analyst` — 基本面分析师
- **打分维度**（三维，任一维 ≥ 2 命中即触发方向信号）：
  - **盈利能力**：ROE > 15%、净利率 > 20%、运营利润率 > 15%
  - **成长性**：营收/EPS/账面价值增速 > 10%
  - **财务健康**：流动比 > 1.5、债权益 < 0.5、FCF/EPS > 0.8
- **逻辑**：3 维中 ≥ 2 维 bullish → bullish；无一维 bullish → bearish

#### `technical_analyst` — 技术分析师
- **5 策略加权**：
  - 趋势跟随 25%（EMA / SMA / MACD）
  - 动量 25%（ROC 变化率）
  - 均值回归 20%（Bollinger + RSI）
  - 波动率 15%（ATR 标准化、极值点）
  - 统计套利 15%（Z-score、协整）
- **适用场景**：短期择时、止盈止损

#### `valuation_analyst` — 估值分析师
- **4 种估值法取均值**：
  1. **Owner Earnings**（巴菲特式）= 净利润 + 折旧 − CapEx − ΔWC
  2. **DCF** + WACC 折现
  3. **相对估值**（PE / PB / PS vs 行业中位数）
  4. **股利折现模型**
- **输出**：安全边际 = (内在价值 − 市价) / 市价

#### `growth_analyst` — 综合成长分析师
- **成长趋势**：营收增速 > 20% 得 0.4 分；EPS 增速 > 20% 得 0.25 分
- **估值评分**：PEG < 1.0 得 0.5 分；PS < 2.0 得 0.5 分
- **利润率趋势**：毛利率 > 50% 得 0.2 分 + 扩张得 0.2 分
- **权重**：成长 40% + 估值 25% + 利润 15% + 内部人 10% + 健康 10%
- **门槛**：加权分 > 0.6 看多，< 0.4 看空

#### `sentiment_analyst` — 情绪分析师
- **权重**：内部人交易 30% + 新闻情绪 70%
- **内部人信号**：`transaction_shares` 正负判方向
- **新闻情绪**：来自上一层已打标的 `sentiment` 字段（positive/negative）
- **置信度**：`max(bullish_w, bearish_w) / total_w × 100%`

#### `news_sentiment_analyst` — 新闻情绪专项
- **流程**：近 10 篇东财新闻 → LLM 逐条分类（positive / negative / neutral）→ 聚合
- **置信度**：70% LLM 置信 + 30% 信号比例
- **A 股特别说明**：东财新闻标题多为中文，**推荐搭配 DeepSeek 或 Qwen 使用**

---

### 下游环节（自动加入，不需在 `--analysts` 里写）

#### Risk Manager — 风险管理
- **波动率调整仓位上限** ∝ 1 / 年化波动率
- 构建相关性矩阵（≥ 2 只标的、≥ 5 天收益）后做相关性惩罚
- 分市场年化系数：A 股用 `sqrt(244)`

#### Portfolio Manager — 组合经理

Portfolio Manager 负责把所有分析师信号汇总成最终交易决策。它的工作流程：

1. 收集所有分析师的 `(signal, confidence)`
2. 拿到 Risk Manager 分配的仓位上限
3. 叠加 A 股硬约束：T+1（卖量 ≤ `long_available`）、涨跌停、禁做空
4. 按下面的**策略规则**决定 `buy` / `sell` / `hold` 及数量

##### 🧠 策略规则（v3，经回测验证）

**A. 反频繁交易（Anti-churn）— 默认持有偏置**

| 触发条件 | 动作 |
|---|---|
| 已持仓 AND 无一方领先 ≥10 分 confidence | HOLD |
| bearish ≥55% avg confidence AND 领先 bullish ≥10 分 | SELL |
| bullish ≥55% avg confidence AND 领先 bearish ≥10 分 | BUY |
| 单一分析师弱翻转 | 忽略（重共识、轻单声） |

**B. 止盈止损（Take-profit / Stop-loss）— 覆盖 A 规则**

| 浮盈浮亏 | 动作 |
|---|---|
| 浮盈 **≥ +8%** | SELL 最多 50% 持仓锁利 |
| 浮盈 **≥ +15%** | SELL 最多 75% 持仓大幅减仓 |
| 浮亏 **≤ -8%** | 止损 SELL ALL，除非 bullish 共识 ≥55%（转为加仓摊薄） |
| **-5% ~ +8%**（舒适区） | 走 A 规则 |

##### 📊 v3 策略回测验证（茅台 2024-11-01 ~ 2024-12-31）

| 指标 | v1 基线（日频翻转） | v2 过保守（买了不动） | **v3 A+B（推荐）** |
|---|---:|---:|---:|
| 交易次数 | ~30 | 1 | **2** |
| 组合收益 | +0.70% | +0.13% | **+0.60%** |
| 最大回撤 | -1.07% | -1.39% | **-0.69%** ← 最优 |
| 手续费成本（0.1% 单边模拟） | ≈ -6% | ~0 | **~0** |
| 净收益（扣费后） | ≈ -5.3% | +0.13% | **+0.60%** |

**v3 实际操作回放：**
```
11/01  BUY  98 股 @ ¥1,456  （建仓）
11/07  SELL 49 股 @ ¥1,565  （浮盈 +7.5% 触发止盈减半仓）
11/08~12/31  HOLD 49 股 41 天（舒适区安心持有）
```

---

### 🎯 组合推荐（按场景）

| 场景 | 推荐分析师组合 | 说明 |
|---|---|---|
| **价值型白马股** 🐂 | `warren_buffett,charlie_munger,ben_graham,fundamentals_analyst,valuation_analyst` | 茅台、招行、平安银行 |
| **颠覆性成长股** 🚀 | `cathie_wood,peter_lynch,phil_fisher,growth_analyst,technical_analyst` | 宁德、比亚迪、科创板 |
| **深度价值/困境反转** 💎 | `michael_burry,ben_graham,mohnish_pabrai,valuation_analyst,sentiment_analyst` | 破净股、行业周期底部 |
| **消费龙头** 🍷 | `warren_buffett,peter_lynch,phil_fisher,fundamentals_analyst` | 消费类 ROE 持续高的公司 |
| **宏观/周期** 📈 | `stanley_druckenmiller,nassim_taleb,aswath_damodaran,technical_analyst` | 资源类、周期股 |
| **最全面（慢）** 🐢 | `--analysts-all` | 全部 19 个 agent，决策最稳妥 |
| **最快冒烟（无 LLM）** ⚡ | `fundamentals_analyst,technical_analyst,valuation_analyst,growth_analyst` | 纯定量，秒出结果 |

## 🤖 全自动流水线（盘前自选股 + 模拟盘）

上面的命令都是**手动指定 ticker**。如果你想让系统**每天自动选股 → 自动分析 → 产出日报 → 模拟盘累计净值**，用这一套：

```
沪深 300 (300)
  ↓ Phase 1: Screener（硬筛 ST / 市值 / PE / 流动性）
Top 20 候选
  ↓ Phase 2: BatchRunner（19-agent 并行分析，子进程隔离）
20 份 AI 报告
  ↓ Phase 3: Ranker（评分 + 行业分散）
Top 10 推荐 + 目标仓位
  ↓ Phase 4: Forecast（1/5/20 天概率）
  ↓ Phase 5a: PaperBroker（模拟盘记账，T+1 / 涨跌停 / 禁做空）
  ↓ Phase 5b: Reporter（Markdown 日报）
output/daily/YYYY-MM-DD/summary.md
state/simulated_portfolio.json + equity_curve.csv
```

### 🚀 一键启动

```cmd
REM 默认：沪深 300 → Top 20 硬筛 → Top 10 精分 → 模拟盘记账
run-pipeline.bat

REM 缩量快速测试（Top 3 × 3 分析师，约 2-3 分钟）
run-pipeline.bat --screen-top 3 --top 3 ^
  --analysts warren_buffett,fundamentals_analyst,valuation_analyst

REM 用价值风格配置
run-pipeline.bat --config configs/screen/value.yaml

REM 只产日报不记账（不动 state/ 文件）
run-pipeline.bat --dry-run

REM 指定历史日期（验证用）
run-pipeline.bat --as-of-date 2024-12-31
```

### ⏰ 每日自动调度（Windows Task Scheduler）

项目根目录的 `scheduled-pipeline.bat` 带日志重定向，可直接给任务计划程序用：

1. 打开 **任务计划程序**（`taskschd.msc`）
2. **创建基本任务** → 名称：`AI Hedge Fund Daily`
3. **触发器**：每日 **08:45**
4. **操作**：`启动程序`
   - 程序：`D:\work\code\ai-hedge-fund\scheduled-pipeline.bat`
   - 起始位置：`D:\work\code\ai-hedge-fund`
5. ☑ 勾选 **"唤醒计算机运行此任务"**
6. ☑ 勾选 **"如果过了计划时间没运行，尽快启动"**

非交易日（周末/节假日）会被 `--skip-non-trading-day` 自动跳过。日志落到 `logs/pipeline-YYYYMMDD.log`。

### 📂 输出目录

```
output/daily/YYYY-MM-DD/
├── summary.md            # 人类可读日报（含 Top 10 表 + 筛选轨迹 + 模拟盘绩效 + 今日交易）
├── candidates.json       # Screener 筛选出的候选股（带 PE/市值等）
├── batch_summary.json    # BatchRunner 汇总（所有 ticker 的 analyst_signals）
├── picks.json            # Ranker 最终推荐 + 目标仓位
├── picks.csv             # 推荐清单 CSV（供未来 QMT 接入）
├── forecasts.json        # 1/5/20 天概率预测
└── raw/
    ├── 600519.SH.json    # 每只股票完整 analyst_signals
    └── ...

state/                    # 模拟盘持久化（跨日累计）
├── simulated_portfolio.json  # 当前持仓 + 现金 + cost_basis
├── trade_log.csv              # 所有历史交易（审计）
└── equity_curve.csv           # 每日净值（可画曲线）
```

### 💼 模拟盘（Paper Trading）

默认模式 `--simulate`：
- **首次运行**：初始化 `state/simulated_portfolio.json`，账户余额 `--total-cash`
- **每次运行**：对比今日 Ranker 推荐 vs 当前持仓 → 生成 BUY/SELL 指令
- **持仓变动**：受 T+1（当日买入次日才能卖）+ 涨跌停 + 禁做空 约束
- **累计净值**：`equity_curve.csv` 每日记录，可对标沪深 300

另外两种模式：
- `--dry-run`：只产日报，不动任何 state 文件（演示用）
- `--live`：真实下单（**尚未实现**，Phase 6 待做）

### 📊 日报示例

```markdown
# 2024-12-31 AI 对冲基金 盘前日报

> 模型：deepseek-v3.1 (Alibaba) · 分析师：warren_buffett, fundamentals_analyst, ...

## 📊 今日推荐（Top 2）

| 排名 | 代码 | 名称 | 行业 | 评分 | 动作 | 置信 | 目标仓位 | 目标股数 | 最新价 | 1日 | 5日 | 20日 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `600519.SH` | 贵州茅台 | - | 46.3 | **BUY** | 75% | 50% | 100 | ¥1,462.84 | 52% | 55% | 58% |
| 2 | `688256.SH` | 寒武纪 | - | 13.0 | **BUY** | 33% | 50% | 100 | ¥1,307.00 | 50% | 52% | 54% |

## 💼 模拟盘绩效

| 指标 | 数值 |
|---|---|
| 当前总资产 | ¥500,000.00 |
| 累计收益 | +0.00% |
| 沪深 300 同期 | +0.00% |
| **超额收益** | **+0.00%** |

### 今日交易
- ➕ BUY `600519.SH` 100 股 @ ¥1,462.84 = ¥146,284
- ➕ BUY `688256.SH` 100 股 @ ¥1,307.00 = ¥130,700
```

### ⚠️ 已知限制与设计决策

1. **py_mini_racer (V8) 冲突** — Windows Python 3.13 下，akshare 东财加密接口会引发多进程 V8 冲突。默认通过 `SKIP_EASTMONEY_SPOT=1` 用 Sina 源绕过（代价：缺 PE/PB/市值/换手率字段，`balanced.yaml` 的相应筛选维度会 skip）
2. **子进程隔离 BatchRunner** — 父子进程若同时加载 akshare，会段错误。`auto_pipeline.py` 用 `subprocess.call` 把 BatchRunner 放到单独进程
3. **暂无真实下单** — `--live` 占位，完整的 QMT 下单接口 + 风控层留到 Phase 6
4. **Forecast 不是预测** — 1/5/20 天概率是 agent 共识的语义化映射，**不是市场预测**，日报每次都有免责声明

### 🖥️ Web 应用

也可以使用带界面的 Web 应用，更适合偏好可视化操作的用户。

详见 [app 目录](https://github.com/virattt/ai-hedge-fund/tree/main/app) 的安装与运行说明。

## 项目结构概览

```
ai-hedge-fund/
├── src/
│   ├── main.py                  # CLI 入口：单次运行 hedge fund
│   ├── backtester.py            # CLI 入口：历史回测
│   ├── auto_pipeline.py         # CLI 入口：全自动流水线（Screen→Batch→Rank→...）
│   ├── agents/                  # 19 个 agent
│   ├── backtesting/             # 回测引擎、组合、风控
│   │   ├── engine.py            # A 股交易日历驱动的回测循环
│   │   ├── portfolio.py         # 含 T+1 available_shares 支持
│   │   └── trader.py            # 涨跌停校验 + 禁做空
│   ├── screening/               # Phase 1：选股筛选器
│   │   ├── screener.py          # Screener 主类 + CLI
│   │   ├── filters.py           # ROE/PE/市值等纯函数 filter
│   │   └── universes.py         # hs300/zz500/all
│   ├── pipeline/                # Phase 2-5：批量分析 + 打分 + 记账
│   │   ├── batch_runner.py      # 批量跑 19-agent（子进程隔离）
│   │   ├── ranker.py            # 综合评分 + 行业分散 + 仓位分配
│   │   ├── forecast.py          # 1/5/20 天概率语义化
│   │   ├── paper_broker.py      # 模拟盘持久化记账
│   │   └── reporter.py          # Markdown 日报生成
│   ├── graph/                   # LangGraph 状态
│   ├── llm/                     # 多 LLM 供应商工厂（含 Alibaba DashScope）
│   ├── tools/
│   │   ├── api.py               # akshare 数据接口（8 个公开函数）
│   │   ├── ticker_cn.py         # A 股 ticker 规范化
│   │   ├── calendar_cn.py       # A 股交易日历
│   │   └── qmt_client.py        # QMT 加速层（可选）
│   ├── data/                    # Pydantic 模型 + 缓存
│   ├── cli/                     # 命令行参数与交互
│   └── utils/                   # 显示、进度、可视化
├── configs/
│   └── screen/                  # 选股配置（YAML）
│       ├── balanced.yaml        # 默认均衡
│       ├── value.yaml           # 低 PE 价值风格
│       └── growth.yaml          # 中证 500 成长动量
├── app/
│   ├── backend/                 # FastAPI 服务
│   └── frontend/                # React / Vite 前端
├── state/                       # 模拟盘持久化（运行时生成）
│   ├── simulated_portfolio.json
│   ├── trade_log.csv
│   └── equity_curve.csv
├── output/daily/YYYY-MM-DD/     # 每日日报（运行时生成）
│   ├── summary.md
│   ├── picks.json / .csv
│   └── raw/*.json
├── logs/                        # Task Scheduler 日志（运行时生成）
├── run-cli.bat                  # 手动单次分析
├── run-backtest.bat             # 手动回测
├── run-pipeline.bat             # 手动触发流水线
├── scheduled-pipeline.bat       # 任务计划程序用（含日志重定向）
└── tests/                       # 单元与集成测试
```

## 贡献指南

1. Fork 本仓库
2. 创建 feature 分支
3. 提交改动
4. Push 到你的分支
5. 创建 Pull Request

**重要**：请保持 PR 小而聚焦，便于评审与合并。

## 功能建议

如有功能建议，请打开 [issue](https://github.com/virattt/ai-hedge-fund/issues) 并打上 `enhancement` 标签。

## 许可证

本项目基于 MIT 协议开源，详见 LICENSE 文件。
