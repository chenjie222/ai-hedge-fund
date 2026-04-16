# AI 对冲基金 - 前端 [WIP] 🚧

> 本项目仍在开发中，进展请关注 [Twitter](https://x.com/virattt)。

这是 AI 对冲基金项目的前端应用，提供 Web 界面让你可视化地控制与展示整套 A 股对冲基金系统的运作。

## 概览

前端基于 **React + Vite** 构建，作为 AI 对冲基金的客户端，通过调用后端 API 提供：

- 对冲基金单次分析与结果展示
- 历史回测与绩效曲线可视化
- Flow（分析流水线）编排与运行历史
- 本地 Ollama 模型管理
- 第三方 LLM API Key 配置

## 安装

项目只包含运行所需的最小依赖，并附带 ESLint 规则辅助编写简洁的 React 代码：

```bash
npm install   # 或 pnpm install / yarn install
```

## 启动应用

```bash
npm run dev
```

应用运行期间，代码改动会自动热更新到浏览器。

默认访问地址：http://localhost:5173

> **提示**：前端需要后端在 `http://localhost:8000` 运行。如果后端未启动，界面会报请求错误。后端启动见 [后端 README](../backend/README.md)。

## 常用脚本

```bash
npm run dev      # 启动开发服务器（含 hot-reload）
npm run build    # 打包生产版本
npm run preview  # 本地预览生产包
npm run lint     # 运行 ESLint
```

## 免责声明

本项目 **仅供教育与研究目的**：

- 不用于真实交易或投资
- 不提供任何保证或承诺
- 作者不对任何经济损失承担责任
- 请咨询专业理财顾问后再做投资决策

使用本软件即表示你同意仅将其用于学习目的。
