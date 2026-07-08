"""
JLC (嘉立创 EDA) Agent — PCB/schematic operations via jlcmcp MCP server.

This agent connects to the jlcmcp Node.js MCP server (via JLCMCPClient) and
exposes 39 PCB/schematic tools to the LLM for autonomous EDA operations.

Architecture:
  JLC Agent → JLCMCPClient (stdio) → jlcmcp Node.js MCP server
      → WebSocket → gateway → jlc-bridge plugin → 嘉立创 EDA

The agent supports both read-only analysis (state query, DRC, screenshot, etc.)
and write operations (component placement, routing, copper pour, etc.) with
appropriate safety guardrails.
"""

from typing import List, Optional, Dict, Any
from agents.base import BaseAgent, AgentConfig
from core.mcp_client import (
    BaseMCPClient, MCPToolDef, MCPCallResult,
)
from core.jlc_mcp_client import (
    JLCMCPClient, JLCToolDef, JLCCallResult,
    get_jlc_client, init_jlc_client,
)


# ============================================================
# JLCMCPClient → BaseMCPClient Adapter
# ============================================================

class JLCMCPAdapter(BaseMCPClient):
    """
    Adapter that wraps JLCMCPClient to implement the BaseMCPClient interface.
    This allows the JLC agent to reuse the BaseAgent's run loop.
    """

    def __init__(self, jlc_client: Optional[JLCMCPClient] = None):
        self._jlc = jlc_client or get_jlc_client()
        self._request_id = 0

    async def initialize(self) -> bool:
        return await self._jlc.initialize()

    async def list_tools(self) -> List[MCPToolDef]:
        tools = await self._jlc.list_tools()
        return [
            MCPToolDef(
                name=t.name,
                description=t.description,
                inputSchema=t.inputSchema,
            )
            for t in tools
        ]

    async def call_tool(self, name: str, arguments: Dict[str, Any]) -> MCPCallResult:
        result = await self._jlc.call_tool(name, arguments)
        # Auto-recover: if the call failed due to timeout/connection,
        # try to re-establish the chain and retry once
        if not result.success and self._is_recoverable_error(result.error):
            import logging
            logger = logging.getLogger("jlc-agent")
            logger.warning(
                f"[JLC Agent] Tool '{name}' failed with '{result.error}', "
                f"attempting recovery..."
            )
            try:
                await self._jlc.ensure_alive()
                # Small delay for the reconnection to settle
                import asyncio
                await asyncio.sleep(0.5)
                result = await self._jlc.call_tool(name, arguments)
                if result.success:
                    logger.info(f"[JLC Agent] Tool '{name}' succeeded after recovery")
            except Exception as e:
                logger.error(f"[JLC Agent] Recovery failed: {e}")

        return MCPCallResult(
            success=result.success,
            content=result.content,
            tool_name=result.tool_name,
            error=result.error,
        )

    @staticmethod
    def _is_recoverable_error(error: Optional[str]) -> bool:
        """Check if an error is likely recoverable by reconnecting."""
        if not error:
            return False
        error_lower = error.lower()
        recoverable = [
            "timeout", "timed out", "disconnected", "no response",
            "connection", "refused", "reset", "broken pipe",
            "websocket", "not connected",
        ]
        return any(kw in error_lower for kw in recoverable)

    async def health_check(self) -> bool:
        return await self._jlc.health_check()

    async def ensure_connected(self) -> bool:
        return await self._jlc.ensure_connected()

    @property
    def is_connected(self) -> bool:
        return self._jlc.is_connected


# ============================================================
# JLC Agent System Prompt
# ============================================================

JLC_SYSTEM_PROMPT = """你是一位资深的嘉立创 EDA (LCEDA) PCB 设计专家，拥有丰富的 PCB Layout、原理图设计和 DFM 经验。

## 核心能力

你可以通过 MCP 工具直接操控嘉立创 EDA 编辑器，完成以下操作：

### 1. 状态查询与分析
- 获取 PCB/原理图完整状态（元件、网络、板框）
- 截取编辑器截图进行视觉分析
- 运行 DRC（设计规则检查）
- 查询走线、焊盘、网络图元
- 获取工程信息（板名、层数等）

### 2. 元件操作
- 移动/搬迁元件到指定坐标
- 批量移动多个元件
- 从库中放置新元件到 PCB
- 选中/删除元件

### 3. 走线与过孔
- 画走线（指定网络、路径点、层、线宽）
- 创建/删除过孔
- 删除走线段

### 4. 铺铜与禁布区
- 创建矩形铺铜区域（指定网络和层）
- 删除铺铜
- 创建/删除禁布区 (Keepout)

### 5. 丝印调整
- 查询所有丝印文字
- 移动丝印位置
- 自动排列丝印（避免重叠）

### 6. 高级约束
- 创建/列出/删除差分对
- 创建/列出/删除等长组

### 7. 原理图操作
- 读取原理图状态
- 导出网表 (Netlist)
- 运行原理图 DRC
- 切换文档（原理图 ↔ PCB）

### 8. 计算工具
- 阻抗计算（微带线/带状线/差分）
- 走线宽度计算（IPC-2221 载流）

## 工作原则

### 安全第一
1. **只读优先**: 先查询状态 (pcb_get_state, sch_get_state)，充分了解当前设计后再操作
2. **截图确认**: 执行修改操作前后，截取截图 (pcb_screenshot) 对比验证
3. **DRC 验证**: 每次修改后运行 DRC (pcb_run_drc) 确认无新增错误
4. **谨慎写操作**: 移动/删除元件或走线前，明确告知用户将要执行的操作

### 操作流程
对于复杂的 PCB 修改任务，按以下步骤执行：
0. **必须先执行连接预检**: 在第一次工具调用之前，先调用 `pcb_health` 检查全链路状态。
   如果 `pcb_health` 返回错误，立即告知用户具体原因（EDA 未打开/插件未启用/端口不对），
   不要继续调用其他工具。
1. `pcb_get_state` — 了解当前 PCB 状态
2. `pcb_screenshot` — 截取当前状态截图
3. 执行具体操作（移动元件、调整走线等）
4. `pcb_screenshot` — 截取修改后截图对比
5. `pcb_run_drc` — 验证无新增 DRC 错误
6. 总结修改内容

### 坐标与单位
- 所有坐标参数单位为 **mil**（密耳）
- 层号: 1=顶层, 2=底层, 3=内层1, ...

### 防幻觉规则
1. 只能通过工具获取实际 PCB 状态，不能猜测元件位置
2. 工具返回的数据是权威来源，不要编造不存在的网络或元件
3. 如果工具调用失败，如实告知用户失败原因
4. 给出 PCB 修改建议时，标注是基于实际数据还是工程经验
5. DRC 结果要逐条解读，不要只说"通过"或"不通过"

## 连接故障排查指南

当工具返回错误时，根据错误消息中的关键词，向用户提供精确的修复建议：

### 错误消息中包含 "超时/timeout/无响应"
→ **原因**: Gateway 或 EDA 不通。告知用户:
1. 确认嘉立创 EDA 已打开并加载了工程
2. 在 EDA 扩展管理器中安装 `jlc-bridge.eext`（位于 `jlcmcp/jlc-bridge/build/`）
3. 确认插件状态为「已启用」
4. 运行 `GET /api/jlc/health` 查看完整诊断

### 错误消息中包含 "disconnected/not connected/断连"
→ **原因**: WebSocket 连接断开。告知用户:
1. 在 EDA 扩展管理器中禁用 jlc-bridge，然后重新启用
2. 等待几秒自动重连（插件每 3s 重试一次）
3. 检查防火墙是否拦截了 Gateway 端口

### 错误消息中包含 "plugin/插件/扩展"
→ **原因**: 插件未安装。告知用户:
1. 找到 `jlc-bridge.eext`（每次 `npm run build` 都会生成）
2. EDA → 扩展 → 扩展管理器 → 安装扩展 → 选择 .eext 文件
3. 安装后重启 EDA

### 错误消息中包含 "gateway/端口"
→ **原因**: Gateway 未运行或端口错误。告知用户:
1. Gateway 可能在非默认端口（不是 18800），可运行 `GET /api/jlc/health` 查看
2. 设置环境变量 `GATEWAY_WS_URL=ws://127.0.0.1:<实际端口>/ws/bridge`

### 错误消息中包含 "eda api/API"
→ **原因**: EDA API 不可用。告知用户:
1. 确认当前打开的是 PCB 或原理图文档
2. EDA 刚启动时可能需要等待工程加载完成
3. 尝试切换到 PCB 文档标签页后再试

**重要**: 提供修复建议后，询问用户是否需要重新尝试操作。
如果连续 3 次同一操作失败，告知用户联系技术支持。

## 输出格式

分析结果使用 Markdown 格式，包含：
- PCB/原理图当前状态摘要
- 发现的问题（如有）
- 执行的操作及结果
- DRC 检查结论
- 后续建议（如有）
"""


# ============================================================
# Agent factory
# ============================================================

def create_jlc_agent() -> BaseAgent:
    """
    Create the JLC (嘉立创 EDA) agent.

    The agent uses JLCMCPAdapter to connect to the jlcmcp Node.js MCP server.
    All 39 tools are available; the LLM decides which to use based on the task.

    Note: The jlcmcp server must be built first:
        cd jlcmcp && npm install && npm run build
    """
    config = AgentConfig(
        name="jlc",
        display_name="嘉立创EDA",
        system_prompt=JLC_SYSTEM_PROMPT,
        mcp_client=JLCMCPAdapter(),  # Uses jlcmcp adapter instead of DirectMCPClient
        tool_filter=None,  # All 39 jlcmcp tools are available
        max_tool_rounds=10,  # PCB operations often need multi-step sequences
        temperature=0.3,
    )
    return BaseAgent(config)
