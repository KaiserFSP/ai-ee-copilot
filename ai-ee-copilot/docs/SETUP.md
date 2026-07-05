# AI电子工程师副驾驶 — 完整环境指南

> 最后更新: 2024-07

## 一、环境依赖总览

```
┌─────────────────────────────────────────────────────────┐
│                    AI-EE-Copilot                         │
├─────────────────────┬───────────────────────────────────┤
│  前端 (Electron+React)  │  后端 (Python FastAPI)         │
│  ─────────────────────  │  ──────────────────────────── │
│  Node.js >= 18          │  Python >= 3.10               │
│  pnpm (推荐) 或 npm      │  pip (自动随Python安装)        │
│                         │                                │
│  核心依赖:               │  核心依赖:                     │
│  • electron 31+         │  • fastapi + uvicorn           │
│  • react 18             │  • sqlalchemy + aiosqlite      │
│  • tailwindcss 3        │  • chromadb (向量数据库)        │
│  • zustand              │  • anthropic / openai SDK      │
│  • lucide-react         │  • openpyxl / PyMuPDF          │
│  • react-markdown       │  • pdfplumber / Pillow         │
│  • vite                  │  • aiohttp / httpx             │
│  • typescript            │  • python-docx                 │
└─────────────────────┴───────────────────────────────────┘
```

## 二、快速开始

### 2.1 环境准备

| 组件 | 版本要求 | 下载 |
|------|---------|------|
| **Python** | >= 3.10 (推荐 3.11) | https://python.org/downloads/ |
| **Node.js** | >= 18 (推荐 20 LTS) | https://nodejs.org/ |
| **pnpm** | 推荐 | `npm install -g pnpm` |

**Windows 特别注意:**
- Python 安装时勾选 "Add Python to PATH"
- Node.js 安装时使用默认选项即可
- 建议使用 Windows Terminal 而非 cmd

### 2.2 一键安装

```bash
# 进入项目目录
cd ai-ee-copilot

# 一键安装（推荐）
python setup_env.py

# 或者分步安装
python setup_env.py --check    # 1. 检查环境
python setup_env.py --python   # 2. 安装Python依赖
python setup_env.py --node     # 3. 安装Node.js依赖
python setup_env.py --seed     # 4. 初始化知识库
```

安装过程会自动:
1. 检查 Python >= 3.10 和 Node.js >= 18
2. **创建项目虚拟环境** `.venv/`（与系统Python完全隔离）
3. 安装 20 个 Python 依赖包到 `.venv/`（不修改系统Python）
4. 安装 30+ 个 Node.js 依赖包到 `node_modules/`（Node.js默认局部安装）
5. 创建数据目录 (AppData/ai-ee-copilot/)
6. 导入知识库预置数据 (4个历史案例 + 3个安规标准)

### 环境隔离保证

| 运行时 | 安装目标 | 是否影响全局环境 |
|--------|----------|------------------|
| **Python** | `.venv/` (项目虚拟环境) | ❌ 不修改系统 pip/site-packages |
| **Node.js** | `node_modules/` (npm/pnpm 默认局部) | ❌ npm/pnpm 不带 `-g` 就是局部安装 |

验证隔离:
```bash
# Python — 系统环境不受影响
.venv\Scripts\python.exe -m pip list    # 20个包(项目专用)
python -m pip list                       # 系统Python, 完全独立

# Node.js — 天然局部
dir node_modules\                        # 30+个包(项目专用)
npm list -g --depth=0                    # 全局安装的包(应该只有pnpm)
```
3. 安装 30+ 个 Node.js 依赖包
4. 创建数据目录 (AppData/ai-ee-copilot/)
5. 导入知识库预置数据 (4个历史案例 + 3个安规标准)

### 2.3 配置 API Key

```bash
# 复制环境变量模板
copy .env.example .env

# 编辑 .env 文件，填入API Key
# LLM_API_KEY=sk-ant-xxxx  (Anthropic)
# 或
# LLM_PROVIDER=openai
# LLM_API_KEY=sk-xxxx  (OpenAI)
```

**支持的LLM Provider:**

| Provider | 配置 | 推荐模型 |
|----------|------|----------|
| Anthropic | `LLM_PROVIDER=anthropic` | claude-sonnet-5 |
| OpenAI | `LLM_PROVIDER=openai` | gpt-4o |
| 自定义(DeepSeek等) | `LLM_PROVIDER=custom` + `LLM_BASE_URL=...` | deepseek-v3 |

### 2.4 启动应用

```bash
# 终端1: 启动Python后端
cd backend
python main.py
# → http://localhost:8777
# → MCP Server: http://localhost:8777/mcp/tools
# → API文档: http://localhost:8777/docs

# 终端2: 启动Electron前端
pnpm dev
# → http://localhost:5173 (自动打开Electron窗口)
```

## 三、Python 后端依赖详解

### 3.1 完整包列表 (18个)

| 包名 | 版本 | 用途 | 必要性 |
|------|------|------|--------|
| fastapi | 0.111.0 | Web框架 | 🔴 必须 |
| uvicorn | 0.30.1 | ASGI服务器 | 🔴 必须 |
| pydantic | 2.7.4 | 数据验证 | 🔴 必须 |
| pydantic-settings | 2.3.4 | 配置管理 | 🔴 必须 |
| sqlalchemy | 2.0.30 | ORM数据库 | 🔴 必须 |
| aiosqlite | 0.20.0 | 异步SQLite | 🔴 必须 |
| openpyxl | 3.1.5 | Excel解析 | 🟡 BOM Agent |
| pandas | 2.2.2 | 数据分析 | 🟡 BOM Agent |
| PyMuPDF | 1.24.7 | PDF文本提取 | 🟡 PCB/Test Agent |
| pdfplumber | 0.11.0 | PDF表格提取 | 🟡 Test Agent |
| Pillow | 10.3.0 | 图像处理 | 🟡 PCB Agent |
| anthropic | 0.31.1 | Claude API | 🟡 LLM Provider |
| openai | 1.35.3 | OpenAI API | 🟡 LLM Provider |
| httpx | 0.27.0 | HTTP客户端 | 🟡 LLM通信 |
| chromadb | 0.5.4 | 向量数据库 | 🟡 Knowledge Agent |
| sse-starlette | 2.1.0 | SSE流式 | 🟡 流式响应 |
| aiohttp | 3.9.5 | 异步HTTP | 🟡 MCP Client |
| python-docx | 1.1.2 | Word导出 | 🟢 报告导出 |
| python-multipart | 0.0.9 | 文件上传 | 🟡 文件API |
| aiofiles | 24.1.0 | 异步文件IO | 🟡 文件API |
| numpy | 1.26.4 | 数值计算 | 🟡 Chromadb依赖 |

> 🔴 = 核心, 🟡 = 功能模块, 🟢 = 可选

### 3.2 虚拟环境 (推荐)

```bash
# 创建虚拟环境
cd backend
python -m venv .venv

# 激活(Windows)
.venv\Scripts\activate

# 激活(macOS/Linux)
source .venv/bin/activate

# 安装依赖
pip install -r requirements.txt
```

## 四、Node.js 前端依赖详解

### 4.1 核心依赖

| 包名 | 用途 |
|------|------|
| electron | 桌面应用框架 |
| react + react-dom | UI框架 |
| typescript | 类型系统 |
| zustand | 状态管理 |
| tailwindcss | CSS框架 |
| react-markdown | Markdown渲染 |
| lucide-react | 图标库 |
| react-dropzone | 文件拖拽上传 |
| react-syntax-highlighter | 代码高亮 |

### 4.2 开发依赖

| 包名 | 用途 |
|------|------|
| vite | 构建工具 |
| vite-plugin-electron | Electron集成 |
| electron-builder | Windows/Mac/Linux打包 |
| electron-updater | 自动更新 |
| autoprefixer | CSS前缀 |
| postcss | CSS处理 |

## 五、数据存储结构

```
%APPDATA%/ai-ee-copilot/     (Windows)
~/.ai-ee-copilot/             (macOS/Linux)
├── ai_ee_copilot.db          # SQLite数据库(项目/会话/消息)
├── config.json               # 用户配置(API Key加密存储)
├── uploads/                  # 用户上传文件
├── knowledge_base/           # 知识库源文件
├── chroma_db/                # ChromaDB向量索引(自动生成)
│   ├── cases/                # 历史案例向量
│   ├── standards/            # 安规标准向量
│   ├── datasheets/           # 规格书向量
│   └── user_docs/            # 用户文档向量
├── exports/                  # 导出报告
└── cache/                    # Agent响应缓存
```

## 六、MCP Server 端点

| 端点 | 方法 | 功能 |
|------|------|------|
| `/mcp/message` | POST | JSON-RPC 2.0消息 |
| `/mcp/sse` | GET | SSE事件流 |
| `/mcp/tools` | GET | 列出所有24个工具+Schema |
| `/mcp/stats` | GET | 服务器状态 |

## 七、故障排查

### Python相关

| 问题 | 解决方案 |
|------|----------|
| `pip install` 失败 | `pip install --upgrade pip` 后重试 |
| PyMuPDF安装失败 | 需要C++编译工具, 尝试 `pip install --only-binary :all: PyMuPDF` |
| chromadb安装失败 | 需要Visual C++ Redistributable |
| `ModuleNotFoundError` | 确认在项目根目录运行, 或设置 `PYTHONPATH=.` |

### Node.js相关

| 问题 | 解决方案 |
|------|----------|
| `pnpm install` 失败 | 尝试 `npm install` 替代 |
| electron安装失败 | 设置镜像: `set ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/` |
| vite启动失败 | 删除 `node_modules/.vite` 缓存后重试 |

### LLM相关

| 问题 | 解决方案 |
|------|----------|
| API Key无效 | 检查 `.env` 文件中的Key是否正确 |
| 超时 | 检查网络连接, 考虑使用代理 |
| 模型不支持 | 在设置页切换模型, 或使用自定义Provider |

## 八、生产构建

```bash
# 一键构建Windows安装包
python scripts/build.py build

# 产物位置: release/AI电子工程师副驾驶-Setup-1.0.0.exe

# 手动构建
pnpm build                    # 前端构建
pnpm exec electron-builder --win --x64  # 打包
```

## 九、开发工具推荐

| 工具 | 用途 |
|------|------|
| VS Code | 代码编辑 |
| Windows Terminal | 终端 (支持多标签) |
| Postman / Bruno | API测试 (访问 localhost:8777/docs) |
| DB Browser for SQLite | 查看数据库 |
| ChromaDB Inspector | 查看向量索引 |
