# AI电子工程师副驾驶 (AI-EE-Copilot)

> 多Agent协作的电子工程智能助手 — 您的AI研发伙伴

[![Tech Stack](https://img.shields.io/badge/Electron-31+-blue)](https://electronjs.org/)
[![React](https://img.shields.io/badge/React-18-61dafb)](https://react.dev/)
[![Python](https://img.shields.io/badge/Python-3.10+-green)](https://python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.111+-teal)](https://fastapi.tiangolo.com/)

## 📋 项目简介

AI电子工程师副驾驶是一个桌面应用程序，将AI Agent系统嵌入电子工程师的日常工作流中，覆盖从方案设计到量产支持的全流程。

### 五大专业Agent

| Agent | 功能 | 典型问题 |
|-------|------|----------|
| 🧩 **BOM管家** | BOM/CDF一致性核对、替代料推荐、成本分析与降本建议 | "检查BOM和CDF是否一致，找出降本空间" |
| ⚡ **PCB审查** | EMC风险检测、布线规则检查、布局优化建议 | "这个开关电源Layout有EMC隐患吗？" |
| 🔬 **测试分析师** | 测试数据判读、异常分析、自动生成5W2H报告 | "帮我分析这批试产的测试数据，找出异常项" |
| 📚 **知识检索** | 历史案例搜索、安规标准引用、规格书参数提取 | "类似EMC辐射问题之前怎么解决的？GB 4343.1怎么规定？" |
| 🎯 **综合调度** | 多Agent协同、任务分解、综合报告生成 | （自动运行，将复杂需求分解给多个Agent） |

### 完整工作流示例

```
用户输入: "这是新项目'碎纸机电源板'的BOM和CDF，帮我核对一致性，
          看看有没有降本空间，再检查PCB布局EMC隐患。"

          ↓ 调度Agent分析意图

    ┌─────────┼─────────┐
    ↓         ↓         ↓
  BOM管家   PCB审查   知识检索
    ↓         ↓         ↓

输出: 📊 综合报告
  - 执行摘要: 发现2个不一致项、3处EMC风险、成本超预算5%
  - BOM核对明细: R12型号缺失、C8规格不匹配
  - PCB风险标注图: 爬电距离不足×1、高频线跨分割×2
  - 5W2H分析草稿
  - 按优先级排序的行动清单
```

## 🏗️ 技术架构

```
┌─────────────────────────────────────────────┐
│              Electron Shell                  │
│  ┌───────────────────────────────────────┐  │
│  │       React Frontend (Renderer)        │  │
│  │  Chat UI │ Agent Cards │ Settings      │  │
│  └──────────────┬────────────────────────┘  │
│                 │ IPC                         │
│  ┌──────────────┴────────────────────────┐  │
│  │    Electron Main Process (Node.js)     │  │
│  │  Window Mgmt │ Python Process Manager  │  │
│  └──────────────┬────────────────────────┘  │
│                 │ HTTP (localhost:8777)      │
│  ┌──────────────┴────────────────────────┐  │
│  │      Python Backend (FastAPI)          │  │
│  │  Orchestrator → BOM/PCB/Test/Knowledge │  │
│  │  SQLite │ ChromaDB │ File Processing   │  │
│  └───────────────────────────────────────┘  │
└─────────────────────────────────────────────┘
```

### 技术栈

| 层次 | 技术 | 说明 |
|------|------|------|
| 桌面框架 | Electron 31+ | 跨平台桌面应用 |
| 前端 | React 18 + TypeScript + TailwindCSS | 现代UI框架 |
| 状态管理 | Zustand | 轻量级状态管理 |
| 后端 | Python FastAPI | 高性能异步API |
| 数据库 | SQLite + SQLAlchemy | 嵌入式关系数据库 |
| 向量存储 | ChromaDB | 知识库语义搜索 |
| LLM | Anthropic Claude / OpenAI / 自定义 | 用户自配API Key |
| 文件解析 | openpyxl, PyMuPDF, pdfplumber | Excel/PDF/图像处理 |
| 打包 | electron-builder | Windows安装包 |

## 🚀 快速开始

### 前置要求

- **Node.js** >= 18.x
- **Python** >= 3.10
- **pnpm** (推荐) 或 npm

### 安装步骤

```bash
# 1. 克隆项目
cd ai-ee-copilot

# 2. 安装前端依赖
pnpm install

# 3. 安装Python后端依赖
cd backend
pip install -r requirements.txt
cd ..

# 4. 启动开发模式
# 终端1: 启动Python后端
cd backend
python main.py
# 后端运行在 http://localhost:8777

# 终端2: 启动Electron前端
pnpm dev
# 应用窗口将自动打开
```

### 配置

1. 打开应用后，点击右上角 ⚙️ 设置
2. 在「大模型」标签页配置API Key：
   - 选择Provider (Anthropic / OpenAI / 自定义)
   - 输入API Key
   - 选择模型
3. 可选：配置嵌入模型用于知识库检索

## 📁 项目结构

```
ai-ee-copilot/
├── package.json                 # 前端项目配置
├── electron/                    # Electron主进程
│   ├── main.ts                  # 窗口管理、Python进程管理
│   └── preload.ts               # IPC桥接
├── src/                         # React前端
│   ├── App.tsx                  # 根组件
│   ├── components/
│   │   ├── layout/              # 布局组件 (AppShell, Sidebar, ContextPanel)
│   │   ├── chat/                # 聊天组件 (ChatPanel, InputArea, MessageBubble)
│   │   └── settings/            # 设置页面 (SettingsModal)
│   ├── stores/                  # Zustand状态管理
│   │   ├── chatStore.ts         # 对话状态
│   │   ├── sessionStore.ts      # 会话/项目状态
│   │   └── settingsStore.ts     # 设置状态
│   ├── services/
│   │   └── api.ts               # 后端API调用 (SSE流式)
│   └── types/
│       └── index.ts             # TypeScript类型定义
├── backend/                     # Python后端
│   ├── main.py                  # FastAPI入口 + 所有API端点
│   ├── config.py                # 配置管理
│   ├── agents/                  # Agent系统
│   │   ├── base.py              # Agent基类 + 工具调用循环
│   │   ├── orchestrator.py      # 综合调度Agent
│   │   ├── bom_agent.py         # BOM管家Agent
│   │   ├── pcb_agent.py         # PCB审查Agent
│   │   ├── test_analyst.py      # 测试分析师Agent
│   │   └── knowledge_agent.py   # 知识检索Agent
│   ├── core/
│   │   ├── llm_client.py        # 多Provider LLM客户端
│   │   └── tool_registry.py     # 工具注册中心
│   ├── db/
│   │   └── __init__.py          # SQLAlchemy模型 + 数据库初始化
│   ├── knowledge/               # 知识库模块 (RAG)
│   └── tools/                   # 文件解析工具
└── resources/                   # 打包资源
```

## 🔧 开发路线图

### Phase 1 ✅ 基础设施 (已完成)
- [x] Electron + React + Vite 项目骨架
- [x] Python FastAPI 后端骨架
- [x] SQLite 数据库模型
- [x] 多Provider LLM客户端
- [x] 基础聊天UI
- [x] 设置页面

### Phase 2 🚧 Agent核心 (已完成)
- [x] Agent基类 + 工具注册系统
- [x] 5个专业Agent实现
- [x] 综合调度Agent (意图分类 + 并行调度 + 结果聚合)
- [x] 流式SSE响应

### Phase 3 📋 待开发
- [ ] Agent卡片UI组件 (BOM表/PCB标注图/测试报告可视化)
- [ ] 文件解析Pipeline完善
- [ ] ChromaDB知识库集成
- [ ] 报告导出 (PDF/Word)
- [ ] 历史案例模板导入

### Phase 4 🎯 生产打磨
- [ ] Electron打包 (Windows安装器)
- [ ] 性能优化 + 错误处理
- [ ] 端到端测试
- [ ] 用户文档

## 🛡️ 安全与隐私

- **本地优先**: 除LLM API调用外，所有数据保留在本地
- **API Key加密存储**: 使用系统安全存储
- **无遥测**: 不发送任何使用数据
- **数据最小化**: 仅发送必要上下文给LLM

## 📝 License

MIT License

---

> 本项目为电子工程师打造，旨在成为日常工作中不可或缺的AI伙伴。
> 如有问题或建议，欢迎提Issue。
