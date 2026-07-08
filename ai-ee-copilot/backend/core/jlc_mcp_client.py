"""
JLC MCP Client — bridges the Python backend to the jlcmcp (嘉立创 EDA) Node.js MCP server.

Architecture:
  Python Agent → JLCMCPClient (stdio subprocess) → jlcmcp Node.js MCP server
      → WebSocket → gateway → jlc-bridge plugin → 嘉立创 EDA

The client spawns the jlcmcp Node.js process and communicates via JSON-RPC 2.0
over stdin/stdout. It handles:
  - Process lifecycle (start, health check, restart, shutdown)
  - JSON-RPC protocol (initialize, tools/list, tools/call)
  - Timeout, retry, and reconnection
  - Graceful degradation when jlcmcp is not available

Auto-discovery features:
  - Gateway URL: port scanning, process detection, config file search
  - Node.js: multiple known installation paths
  - jlcmcp: sibling directory, git submodule, npm global
  - EDA installation: registry (Windows), .app bundles (macOS), known paths
"""

import json
import asyncio
import logging
import os
import sys
import socket
import subprocess
import time
from pathlib import Path
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field

from config import resilience

logger = logging.getLogger("jlc-mcp-client")

# ============================================================
# Gateway URL discovery
# ============================================================

# Candidate ports the gateway may listen on
_CANDIDATE_GATEWAY_PORTS = [18800, 18801, 18802, 18803, 17777, 16666, 15555, 19999, 18080, 18000]

# Known gateway process names on each platform
_GATEWAY_PROCESS_KEYWORDS = ["jlc", "lceda", "easyeda", "gateway", "嘉立创"]


def _scan_gateway_port(host: str = "127.0.0.1", timeout: float = 1.0) -> Optional[int]:
    """Try to connect to each candidate port and return the first one that accepts."""
    for port in _CANDIDATE_GATEWAY_PORTS:
        try:
            sock = socket.create_connection((host, port), timeout=timeout)
            sock.close()
            # Quick HTTP/WS check: send a minimal HTTP upgrade request
            try:
                ws_sock = socket.create_connection((host, port), timeout=timeout)
                ws_sock.sendall(
                    b"GET /ws/bridge HTTP/1.1\r\n"
                    b"Host: 127.0.0.1\r\n"
                    b"Upgrade: websocket\r\n"
                    b"Connection: Upgrade\r\n"
                    b"\r\n"
                )
                resp = ws_sock.recv(512)
                ws_sock.close()
                if b"101" in resp or b"WebSocket" in resp or b"Upgrade" in resp:
                    return port
                # Some gateways may return 400/404 but still be listening
                # If we got any HTTP response, it's a candidate
                if resp.startswith(b"HTTP/"):
                    return port
            except Exception:
                pass
            # Even if WS check fails, a TCP-accepting port is a strong signal
            return port
        except (ConnectionRefusedError, socket.timeout, OSError):
            continue
    return None


def _discover_gateway_from_processes() -> Optional[str]:
    """Check running processes for JLC/EDA gateway and extract its port."""
    try:
        if sys.platform == "win32":
            # 1. Get listening ports via netstat
            out = subprocess.check_output(
                ["netstat", "-ano", "-p", "TCP"],
                timeout=5, text=True, shell=False,
            )
            # 2. Get process list
            try:
                tasklist = subprocess.check_output(
                    ["tasklist", "/fo", "csv"],
                    timeout=5, text=True, shell=False,
                ).lower()
            except Exception:
                tasklist = ""

            # Check if any JLC process is running
            jlc_running = any(
                kw in tasklist for kw in _GATEWAY_PROCESS_KEYWORDS
            )

            # Parse listening ports
            import re
            listening = set()
            for line in out.splitlines():
                m = re.search(r':(\d{4,5})\s.*LISTENING', line)
                if m:
                    p = int(m.group(1))
                    if 1024 <= p <= 65535:
                        listening.add(p)

            # Intersect candidate ports with listening ports
            for port in _CANDIDATE_GATEWAY_PORTS:
                if port in listening:
                    return f"ws://127.0.0.1:{port}/ws/bridge"

            # If JLC is running but not on a candidate port, try any 15k-20k port
            if jlc_running and listening:
                ws_ports = sorted(p for p in listening if 15000 <= p <= 20000)
                if ws_ports:
                    return f"ws://127.0.0.1:{ws_ports[0]}/ws/bridge"

        elif sys.platform == "darwin" or sys.platform.startswith("linux"):
            try:
                out = subprocess.check_output(
                    ["lsof", "-i", "-P", "-n"],
                    timeout=5, text=True, stderr=subprocess.DEVNULL,
                )
            except Exception:
                try:
                    out = subprocess.check_output(
                        ["ss", "-tlnp"],
                        timeout=5, text=True, stderr=subprocess.DEVNULL,
                    )
                except Exception:
                    return None

            import re
            for port in _CANDIDATE_GATEWAY_PORTS:
                if re.search(rf':{port}\s', out):
                    # Verify it's JLC-related
                    for line in out.splitlines():
                        if f":{port}" in line and any(
                            kw in line.lower() for kw in _GATEWAY_PROCESS_KEYWORDS
                        ):
                            return f"ws://127.0.0.1:{port}/ws/bridge"
                    # Port is listening even if we can't identify the process
                    return f"ws://127.0.0.1:{port}/ws/bridge"

    except Exception:
        pass
    return None


def _discover_gateway_from_config() -> Optional[str]:
    """Search known EDA config file locations for gateway port/URL."""
    home = Path.home()
    config_candidates: List[Path] = []

    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA", "")
        localappdata = os.environ.get("LOCALAPPDATA", "")
        config_candidates = [
            Path(appdata) / "lceda" / "gateway.json",
            Path(appdata) / "lceda" / "config.json",
            Path(localappdata) / "lceda" / "gateway.json",
            Path(localappdata) / "嘉立创EDA" / "gateway.json",
            Path(appdata) / "easyeda" / "gateway.json",
            Path(appdata) / "EasyEDA Pro" / "gateway.json",
            Path(localappdata) / "easyeda-pro" / "gateway.json",
            home / ".lceda" / "gateway.json",
            home / ".jlceda" / "gateway.json",
            Path("C:/Program Files/LCEDA/gateway.json"),
            Path("C:/Program Files (x86)/LCEDA/gateway.json"),
            Path("C:/Program Files/嘉立创EDA/gateway.json"),
        ]
    elif sys.platform == "darwin":
        config_candidates = [
            home / "Library" / "Application Support" / "lceda" / "gateway.json",
            home / "Library" / "Application Support" / "easyeda" / "gateway.json",
            home / ".lceda" / "gateway.json",
            home / ".config" / "lceda" / "gateway.json",
        ]
    else:
        config_candidates = [
            home / ".lceda" / "gateway.json",
            home / ".config" / "lceda" / "gateway.json",
            home / ".config" / "easyeda" / "gateway.json",
        ]

    for cfg_path in config_candidates:
        try:
            if cfg_path.exists():
                data = json.loads(cfg_path.read_text("utf-8"))
                port = data.get("port") or data.get("gatewayPort") or data.get("wsPort") or data.get("ws_port")
                host = data.get("host") or data.get("gatewayHost") or data.get("wsHost") or "127.0.0.1"
                if port:
                    return f"ws://{host}:{port}/ws/bridge"
                url = data.get("gatewayUrl") or data.get("wsUrl") or data.get("ws_url") or data.get("gateway_url")
                if url and isinstance(url, str):
                    return url
        except Exception:
            pass
    return None


def discover_gateway_url() -> str:
    """
    Full auto-discovery pipeline for the JLC gateway WebSocket URL.

    Order:
      1. GATEWAY_WS_URL env var (explicit override)
      2. Port scanning (try connecting to each candidate port)
      3. Process detection (netstat/lsof: find listing port + JLC process)
      4. Config file search (known EDA config locations)
      5. Hardcoded default
    """
    # 1. Explicit env var
    env_url = os.environ.get("GATEWAY_WS_URL")
    if env_url:
        logger.info(f"[JLC Discovery] Using GATEWAY_WS_URL from env: {env_url}")
        return env_url

    # 2. Port scanning
    port = _scan_gateway_port(timeout=1.0)
    if port:
        url = f"ws://127.0.0.1:{port}/ws/bridge"
        logger.info(f"[JLC Discovery] Gateway found via port scan: {url}")
        return url

    # 3. Process-based discovery
    proc_url = _discover_gateway_from_processes()
    if proc_url:
        logger.info(f"[JLC Discovery] Gateway found via process detection: {proc_url}")
        return proc_url

    # 4. Config file search
    cfg_url = _discover_gateway_from_config()
    if cfg_url:
        logger.info(f"[JLC Discovery] Gateway found via config file: {cfg_url}")
        return cfg_url

    # 5. Default
    logger.warning("[JLC Discovery] No gateway found, using default ws://127.0.0.1:18800/ws/bridge")
    return "ws://127.0.0.1:18800/ws/bridge"


# ============================================================
# Node.js discovery
# ============================================================

def _find_node_executable() -> Optional[str]:
    """Find the Node.js executable, checking multiple known paths."""
    # 1. Check env override
    node_env = os.environ.get("NODE_PATH") or os.environ.get("NODE_BIN")
    if node_env:
        p = Path(node_env)
        if p.is_file() and p.exists():
            return str(p)

    # 2. Check PATH (just try 'node')
    import shutil
    node_from_path = shutil.which("node")
    if node_from_path:
        return node_from_path

    # 3. Platform-specific known paths
    if sys.platform == "win32":
        candidates = [
            Path("C:/Program Files/nodejs/node.exe"),
            Path("C:/Program Files (x86)/nodejs/node.exe"),
            Path(os.environ.get("APPDATA", "")) / "npm" / "node.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "nodejs" / "node.exe",
            # nvm-windows
            Path(os.environ.get("NVM_HOME", "")) / "node.exe",
            # fnm
            Path.home() / ".fnm" / "node-versions" / "latest" / "installation" / "node.exe",
        ]
    elif sys.platform == "darwin":
        candidates = [
            Path("/usr/local/bin/node"),
            Path("/opt/homebrew/bin/node"),
            Path.home() / ".nvm" / "versions" / "node",
            Path.home() / ".fnm" / "node-versions",
        ]
    else:
        candidates = [
            Path("/usr/bin/node"),
            Path("/usr/local/bin/node"),
            Path.home() / ".nvm" / "versions" / "node",
        ]

    for c in candidates:
        if sys.platform == "win32":
            if c.is_file() and c.exists():
                return str(c)
        else:
            if c.is_file():
                return str(c)
            # nvm: directory with version subdirs
            if c.is_dir():
                try:
                    versions = sorted([d for d in c.iterdir() if d.is_dir()], reverse=True)
                    for v in versions:
                        node_bin = v / "bin" / "node"
                        if node_bin.exists():
                            return str(node_bin)
                except Exception:
                    pass

    return node_from_path or "node"


# ============================================================
# jlcmcp path resolution
# ============================================================

def _find_jlcmcp_root() -> Optional[Path]:
    """Find the jlcmcp project root directory (where dist/index.js lives)."""
    candidates = [
        # Sibling in monorepo
        Path(__file__).resolve().parent.parent.parent.parent / "jlcmcp",
        # One level up from backend
        Path(__file__).resolve().parent.parent.parent / "jlcmcp",
        # CWD
        Path.cwd() / "jlcmcp",
        # Inside ai-ee-copilot (vendored)
        Path(__file__).resolve().parent.parent / "jlcmcp",
        # npm global
        Path.home() / ".npm-global" / "lib" / "node_modules" / "@jlcextention" / "mcp-server",
        # Git submodule
        Path(__file__).resolve().parent.parent.parent.parent / "submodules" / "jlcmcp",
    ]
    for p in candidates:
        dist_js = p / "dist" / "index.js"
        if dist_js.exists():
            return p
    return None


# ============================================================
# EDA installation discovery (informational)
# ============================================================

def _discover_eda_installation() -> Optional[Dict[str, str]]:
    """
    Try to find the 嘉立创 EDA installation.
    Returns {'path': ..., 'version': ..., 'type': 'lceda'|'easyeda-pro'} or None.
    This is informational — used for diagnostics, not for the gateway connection.
    """
    if sys.platform == "win32":
        # Check Windows registry
        try:
            import winreg
            for subkey in [
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
            ]:
                try:
                    key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey)
                    for i in range(winreg.QueryInfoKey(key)[0]):
                        try:
                            sk_name = winreg.EnumKey(key, i)
                            sk = winreg.OpenKey(key, sk_name)
                            try:
                                name = winreg.QueryValueEx(sk, "DisplayName")[0]
                            except Exception:
                                name = ""
                            if any(kw in name.lower() for kw in ["lceda", "嘉立创", "easyeda"]):
                                try:
                                    path = winreg.QueryValueEx(sk, "InstallLocation")[0]
                                except Exception:
                                    path = ""
                                try:
                                    ver = winreg.QueryValueEx(sk, "DisplayVersion")[0]
                                except Exception:
                                    ver = ""
                                winreg.CloseKey(sk)
                                winreg.CloseKey(key)
                                return {
                                    "path": path,
                                    "version": ver,
                                    "type": "lceda" if "pro" not in name.lower() else "easyeda-pro",
                                }
                            winreg.CloseKey(sk)
                        except Exception:
                            pass
                    winreg.CloseKey(key)
                except Exception:
                    pass
        except Exception:
            pass

        # Check known paths
        known = [
            "C:/Program Files/LCEDA",
            "C:/Program Files (x86)/LCEDA",
            "C:/Program Files/嘉立创EDA",
            "C:/Program Files/EasyEDA Pro",
        ]
        for p in known:
            pp = Path(p)
            if pp.exists():
                return {"path": str(pp), "version": "", "type": "lceda"}

    elif sys.platform == "darwin":
        known = [
            Path("/Applications/LCEDA.app"),
            Path("/Applications/EasyEDA Pro.app"),
            Path.home() / "Applications" / "LCEDA.app",
        ]
        for pp in known:
            if pp.exists():
                return {"path": str(pp), "version": "", "type": "lceda"}

    return None


# ============================================================
# Full discovery summary (called at startup)
# ============================================================

def run_full_discovery() -> Dict[str, Any]:
    """
    Run all discovery steps and return a diagnostic summary.
    Called once at backend startup. Results are logged and
    used to configure the JLCMCPClient.
    """
    result = {
        "gateway_url": None,
        "node_path": None,
        "jlcmcp_root": None,
        "eda_installation": None,
        "issues": [],
        "ready": False,
    }

    # 1. Gateway
    try:
        result["gateway_url"] = discover_gateway_url()
    except Exception as e:
        result["issues"].append(f"Gateway discovery failed: {e}")

    # 2. Node.js
    try:
        result["node_path"] = _find_node_executable()
        if not result["node_path"]:
            result["issues"].append("Node.js not found — install Node.js >= 18")
    except Exception as e:
        result["issues"].append(f"Node.js discovery failed: {e}")

    # 3. jlcmcp
    try:
        root = _find_jlcmcp_root()
        result["jlcmcp_root"] = str(root) if root else None
        if not root:
            result["issues"].append(
                "jlcmcp not found — run: cd jlcmcp && npm install && npm run build"
            )
    except Exception as e:
        result["issues"].append(f"jlcmcp discovery failed: {e}")

    # 4. EDA installation (optional)
    try:
        result["eda_installation"] = _discover_eda_installation()
    except Exception:
        pass  # Non-critical

    # Ready if gateway and node found, jlcmcp built
    result["ready"] = bool(
        result["gateway_url"] and result["node_path"] and result["jlcmcp_root"]
    )

    # Log summary
    if result["ready"]:
        logger.info(
            f"[JLC Discovery] Ready: gateway={result['gateway_url']}, "
            f"node={result['node_path']}, jlcmcp={result['jlcmcp_root']}"
        )
    else:
        logger.warning(
            f"[JLC Discovery] Not ready ({len(result['issues'])} issues): "
            + "; ".join(result["issues"])
        )

    return result


# Cache discovery result
_discovery_result: Optional[Dict[str, Any]] = None


def get_discovery_result() -> Dict[str, Any]:
    global _discovery_result
    if _discovery_result is None:
        _discovery_result = run_full_discovery()
    return _discovery_result


# Convenience: resolved entry path and node path
JLCMCP_ROOT = _find_jlcmcp_root()
JLCMCP_ENTRY = str(JLCMCP_ROOT / "dist" / "index.js") if JLCMCP_ROOT else "jlcmcp/dist/index.js"
NODE_EXECUTABLE = _find_node_executable() or "node"


# ============================================================
# Data types
# ============================================================

@dataclass
class JLCToolDef:
    """A JLC MCP tool definition."""
    name: str
    description: str
    inputSchema: Dict[str, Any]


@dataclass
class JLCCallResult:
    """Result from a JLC MCP tool call."""
    success: bool
    content: str
    tool_name: str
    error: Optional[str] = None
    is_image: bool = False
    image_data: Optional[str] = None
    image_mime: Optional[str] = None


# ============================================================
# Error enrichment — pattern → user guidance (zero inference cost)
# ============================================================

# (type, pattern_substring, guidance)
_JLC_ERROR_PATTERNS: List[tuple] = [
    ("timeout", "超时", (
        "嘉立创 EDA 连接超时。请依次检查:\n"
        "1. 嘉立创 EDA 是否已打开？如果没有，请先启动 EDA。\n"
        "2. jlc-bridge 插件是否已安装？如果没有:\n"
        "   - 在 EDA 扩展管理器中安装 `jlc-bridge.eext`\n"
        "   - 插件文件位于: jlcmcp/jlc-bridge/build/jlc-bridge.eext\n"
        "3. 插件安装后是否已启用？（EDA 顶部菜单 → 扩展 → jlc-bridge → 启用）\n"
        "4. Gateway 是否在运行？（默认端口 18800，实际端口可能不同）"
    )),
    ("timeout_en", "timed out", (
        "嘉立创 EDA 连接超时。请依次检查:\n"
        "1. 嘉立创 EDA 是否已打开？如果没有，请先启动 EDA。\n"
        "2. jlc-bridge 插件是否已安装？如果没有:\n"
        "   - 在 EDA 扩展管理器中安装 `jlc-bridge.eext`\n"
        "   - 插件文件位于: jlcmcp/jlc-bridge/build/jlc-bridge.eext\n"
        "3. 插件安装后是否已启用？（EDA 顶部菜单 → 扩展 → jlc-bridge → 启用）\n"
        "4. Gateway 是否在运行？（默认端口 18800，实际端口可能不同）"
    )),
    ("not_connected", "not connected", (
        "jlc-bridge 插件未连接到 Gateway。请确认:\n"
        "1. 嘉立创 EDA 中的 jlc-bridge 插件状态是否为「已连接」(绿色)\n"
        "2. Gateway 端口是否被防火墙拦截\n"
        "3. 尝试在 EDA 中禁用后重新启用 jlc-bridge 插件\n"
        "   (扩展管理器 → jlc-bridge → 禁用 → 再启用)"
    )),
    ("no_response", "无响应", (
        "jlcmcp MCP 服务无响应。请:\n"
        "1. 检查 Node.js 是否已安装 (node --version)\n"
        "2. 重新构建 jlcmcp: cd jlcmcp && npm install && npm run build\n"
        "3. 查看 jlc-bridge 日志: 嘉立创 EDA → 扩展 → jlc-bridge → 查看日志"
    )),
    ("plugin_missing", "plugin", (
        "jlc-bridge 插件可能未安装或未启用。安装步骤:\n"
        "1. 找到 `jlcmcp/jlc-bridge/build/jlc-bridge.eext` 文件\n"
        "2. 打开嘉立创 EDA → 扩展 → 扩展管理器\n"
        "3. 点击「安装扩展」→ 选择 jlc-bridge.eext\n"
        "4. 安装后确认插件状态为「已启用」\n"
        "5. 重启嘉立创 EDA"
    )),
    ("websocket", "websocket", (
        "WebSocket 连接失败。常见原因:\n"
        "1. Gateway 未启动或端口不对 — 运行 `GET /api/jlc/health` 查看诊断\n"
        "2. EDA 安全策略阻止 WebSocket — 确认 EDA 版本支持扩展 WebSocket\n"
        "3. 端口冲突 — Gateway 默认 18800，可通过 GATEWAY_WS_URL 环境变量修改"
    )),
    ("disconnected", "disconnected", (
        "嘉立创 EDA 连接已断开。请:\n"
        "1. 检查 EDA 是否意外关闭\n"
        "2. 在 EDA 扩展管理器中确认 jlc-bridge 仍在运行\n"
        "3. 网络波动期间可等待几秒自动重连（插件每 3s 自动重试）"
    )),
    ("gateway", "gateway", (
        "Gateway 服务异常。请:\n"
        "1. 确认 gateway 进程正在运行\n"
        "2. 如端口不是默认的 18800，设置环境变量: GATEWAY_WS_URL=ws://127.0.0.1:<实际端口>/ws/bridge\n"
        "3. 确认 gateway 的 /ws/bridge 端点可访问"
    )),
    ("eda_api", "eda api", (
        "EDA API 不可用。请确认:\n"
        "1. 当前在 EDA 中打开的是 PCB 或原理图文档（不是其他类型文件）\n"
        "2. EDA 版本支持扩展 API（专业版/标准版均可，但必须是较新版本）\n"
        "3. 当前工程已完全加载（大工程可能需要等待几秒）"
    )),
]

# Build a flat list of (lowercase_keyword, guidance) for fast matching
_JLC_FLAT_PATTERNS = []
for _typ, _pat, _guidance in _JLC_ERROR_PATTERNS:
    _JLC_FLAT_PATTERNS.append((_pat.lower(), _guidance))


def _enrich_error(error_msg: str, tool_name: str = "") -> str:
    """
    Enrich a raw error message with user-actionable guidance.

    Scans the error text against known failure patterns and appends
    specific installation/setup instructions when a match is found.
    Runs entirely in Python — zero LLM inference cost.
    """
    if not error_msg:
        return "未知错误"

    error_lower = error_msg.lower()
    matched_guidance = []

    for keyword, guidance in _JLC_FLAT_PATTERNS:
        if keyword in error_lower:
            # Avoid duplicate guidance for the same category
            if guidance not in matched_guidance:
                matched_guidance.append(guidance)
            if len(matched_guidance) >= 2:  # Cap at 2 guidance blocks
                break

    # If no pattern matched but it looks like a generic failure, add a fallback
    if not matched_guidance:
        if any(kw in error_lower for kw in ['error', 'fail', 'exception', '失败']):
            matched_guidance.append(
                "嘉立创 EDA 操作失败。请检查:\n"
                "1. EDA 已打开且 jlc-bridge 插件已启用\n"
                "2. 当前打开的文档是 PCB 或原理图\n"
                "3. 运行 GET /api/jlc/health 查看完整诊断"
            )

    if not matched_guidance:
        return error_msg

    guidance_text = "\n\n---\n".join(matched_guidance)
    return f"{error_msg}\n\n## 🔧 修复建议\n{guidance_text}"


# ============================================================
# JLC MCP Client — stdio subprocess bridge
# ============================================================

class JLCMCPClient:
    """
    Manages a stdio subprocess connection to the jlcmcp Node.js MCP server.

    Usage:
        client = JLCMCPClient()
        await client.initialize()
        tools = await client.list_tools()
        result = await client.call_tool("pcb_get_state", {})
        await client.shutdown()
    """

    # Tool categories for filtering
    TOOL_CATEGORIES = {
        "state": [  # 状态查询
            "pcb_get_state", "pcb_screenshot", "pcb_run_drc",
            "pcb_get_tracks", "pcb_get_pads", "pcb_get_net_primitives",
            "pcb_get_board_info", "pcb_get_feature_support", "pcb_ping",
        ],
        "component": [  # 元件操作
            "pcb_move_component", "pcb_relocate_component", "pcb_batch_move",
            "pcb_select_component", "pcb_delete_selected", "pcb_create_component",
        ],
        "routing": [  # 走线/过孔
            "pcb_route_track", "pcb_create_via",
            "pcb_delete_tracks", "pcb_delete_via",
        ],
        "copper": [  # 铺铜/禁布区
            "pcb_create_copper_pour", "pcb_delete_pour",
            "pcb_create_keepout", "pcb_delete_keepout",
        ],
        "silkscreen": [  # 丝印
            "pcb_get_silkscreens", "pcb_move_silkscreen", "pcb_auto_silkscreen",
        ],
        "advanced": [  # 高级约束
            "pcb_create_diff_pair", "pcb_list_diff_pairs", "pcb_delete_diff_pair",
            "pcb_create_equal_length", "pcb_list_equal_lengths", "pcb_delete_equal_length",
        ],
        "schematic": [  # 原理图/文档
            "sch_get_state", "sch_get_netlist", "sch_run_drc", "pcb_open_document",
        ],
        "calculator": [  # 计算工具
            "calc_impedance", "calc_trace_width",
        ],
        "agent": [  # PCB Agent
            "pcb_agent",
        ],
    }

    # Read-only tools (safe for analysis without modifying the design)
    READONLY_TOOLS = [
        "pcb_get_state", "pcb_screenshot", "pcb_run_drc",
        "pcb_get_tracks", "pcb_get_pads", "pcb_get_net_primitives",
        "pcb_get_board_info", "pcb_get_feature_support", "pcb_ping",
        "pcb_get_silkscreens", "pcb_list_diff_pairs", "pcb_list_equal_lengths",
        "sch_get_state", "sch_get_netlist", "sch_run_drc",
        "calc_impedance", "calc_trace_width",
    ]

    # Write tools (modify the PCB/schematic — require user confirmation)
    WRITE_TOOLS = [
        "pcb_move_component", "pcb_relocate_component", "pcb_batch_move",
        "pcb_select_component", "pcb_delete_selected", "pcb_create_component",
        "pcb_route_track", "pcb_create_via", "pcb_delete_tracks", "pcb_delete_via",
        "pcb_create_copper_pour", "pcb_delete_pour",
        "pcb_create_keepout", "pcb_delete_keepout",
        "pcb_move_silkscreen", "pcb_auto_silkscreen",
        "pcb_create_diff_pair", "pcb_delete_diff_pair",
        "pcb_create_equal_length", "pcb_delete_equal_length",
        "pcb_open_document",
        "pcb_agent",
    ]

    def __init__(
        self,
        node_path: Optional[str] = None,
        gateway_url: Optional[str] = None,
        anthropic_api_key: Optional[str] = None,
        agent_model: Optional[str] = None,
    ):
        # Auto-discover node path if not explicitly given
        if node_path:
            self._node_path = node_path
        else:
            self._node_path = _find_node_executable() or "node"

        # Auto-discover gateway URL if not explicitly given
        if gateway_url:
            self._gateway_url = gateway_url
        else:
            env_url = os.environ.get("GATEWAY_WS_URL")
            if env_url:
                self._gateway_url = env_url
            else:
                # Run full discovery at construction time
                try:
                    self._gateway_url = discover_gateway_url()
                except Exception:
                    self._gateway_url = "ws://127.0.0.1:18800/ws/bridge"

        logger.info(
            f"[JLC MCP] Configuration: node={self._node_path}, "
            f"gateway={self._gateway_url}"
        )

        self._anthropic_api_key = anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        self._agent_model = agent_model or os.environ.get(
            "AGENT_MODEL", "claude-sonnet-4-20250514"
        )

        self._process: Optional[asyncio.subprocess.Process] = None
        self._tools: Dict[str, JLCToolDef] = {}
        self._connected: bool = False
        self._request_id: int = 0
        self._lock = asyncio.Lock()
        self._last_health_check: float = 0.0
        self._restart_count: int = 0
        self._max_restarts: int = 5
        self._watchdog_task: Optional[asyncio.Task] = None
        self._shutting_down: bool = False

        # Buffers for stdio line reading
        self._stdout_buffer: bytes = b""
        self._stderr_buffer: bytes = b""

    @property
    def is_connected(self) -> bool:
        return self._connected and self._process is not None

    @property
    def tool_count(self) -> int:
        return len(self._tools)

    def get_tool_names(self) -> List[str]:
        return list(self._tools.keys())

    def get_tool(self, name: str) -> Optional[JLCToolDef]:
        return self._tools.get(name)

    def get_readonly_tool_names(self) -> List[str]:
        """Return names of read-only tools currently available."""
        return [n for n in self.READONLY_TOOLS if n in self._tools]

    def get_write_tool_names(self) -> List[str]:
        """Return names of write tools currently available."""
        return [n for n in self.WRITE_TOOLS if n in self._tools]

    # ---- Lifecycle ----

    async def initialize(self) -> bool:
        """
        Start the jlcmcp Node.js process and perform MCP handshake.
        Returns True on success, False on failure.
        """
        async with self._lock:
            if self._connected:
                return True

            logger.info("[JLC MCP] Starting jlcmcp process...")

            try:
                # Build environment
                env = os.environ.copy()
                env["GATEWAY_WS_URL"] = self._gateway_url
                if self._anthropic_api_key:
                    env["ANTHROPIC_API_KEY"] = self._anthropic_api_key
                if self._agent_model:
                    env["AGENT_MODEL"] = self._agent_model

                # Resolve entry point
                entry = JLCMCP_ENTRY
                if not Path(entry).exists():
                    # Try to find it relative to the project
                    alt = Path(__file__).resolve().parent.parent.parent.parent / "jlcmcp" / "dist" / "index.js"
                    if alt.exists():
                        entry = str(alt)

                logger.info(f"[JLC MCP] Entry: {entry}")
                logger.info(f"[JLC MCP] Gateway URL: {self._gateway_url}")

                # Spawn the Node.js process
                self._process = await asyncio.create_subprocess_exec(
                    self._node_path, entry,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    env=env,
                )

                # MCP initialize handshake
                init_response = await self._send_request("initialize", {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {
                        "name": "ai-ee-copilot",
                        "version": "1.0.0",
                    },
                })

                if init_response is None:
                    logger.error("[JLC MCP] No response to initialize")
                    await self._kill_process()
                    return False

                if "error" in init_response:
                    err = init_response["error"].get("message", "Unknown")
                    logger.error(f"[JLC MCP] Initialize rejected: {err}")
                    await self._kill_process()
                    return False

                server_info = init_response.get("result", {}).get("serverInfo", {})
                logger.info(
                    f"[JLC MCP] Connected: {server_info.get('name', 'unknown')} "
                    f"v{server_info.get('version', '?')}"
                )

                # Send initialized notification
                await self._send_notification("notifications/initialized", {})

                # Discover tools
                tools_response = await self._send_request("tools/list", {})
                if tools_response is None:
                    logger.error("[JLC MCP] No response to tools/list")
                    await self._kill_process()
                    return False

                tools_data = tools_response.get("result", {}).get("tools", [])
                self._tools.clear()
                for t in tools_data:
                    self._tools[t["name"]] = JLCToolDef(
                        name=t["name"],
                        description=t.get("description", ""),
                        inputSchema=t.get("inputSchema", {}),
                    )

                # ── Gateway reachability pre-check ──
                # Do a fast TCP socket check BEFORE declaring connection ready.
                # If the gateway port isn't even listening, we know immediately
                # that bridge calls will timeout — no need to make the user wait.
                try:
                    from urllib.parse import urlparse
                    parsed = urlparse(self._gateway_url)
                    host = parsed.hostname or "127.0.0.1"
                    port = parsed.port or 18800

                    test_sock = socket.create_connection((host, port), timeout=1.5)
                    test_sock.close()
                    logger.info(f"[JLC MCP] Gateway TCP reachable at {host}:{port}")
                except Exception:
                    logger.warning(
                        f"[JLC MCP] Gateway {self._gateway_url} not reachable — "
                        f"嘉立创 EDA 操作将不可用。请确认 EDA 已打开且 jlc-bridge 插件已启用。"
                    )
                    # Still mark as connected — the tools/list works locally.
                    # Tool calls will fail with clear error messages.

                self._connected = True
                self._last_health_check = time.monotonic()
                self._restart_count = 0  # reset restart counter on success
                self._start_watchdog()   # monitor subprocess health
                logger.info(
                    f"[JLC MCP] Initialized successfully with {len(self._tools)} tools"
                )

                # Auto-sync config to bridge (so the plugin knows the correct gateway URL)
                try:
                    # Don't await — fire-and-forget; bridge may not be ready yet
                    asyncio.ensure_future(self.sync_config_to_bridge())
                except Exception:
                    pass

                return True

            except FileNotFoundError:
                logger.error(
                    f"[JLC MCP] Node.js not found or jlcmcp entry missing: {JLCMCP_ENTRY}. "
                    f"Please run: cd jlcmcp && npm install && npm run build"
                )
                return False
            except Exception as e:
                logger.exception(f"[JLC MCP] Init failed: {e}")
                await self._kill_process()
                return False

    async def shutdown(self):
        """Gracefully shut down the jlcmcp process."""
        self._shutting_down = True
        self._stop_watchdog()
        async with self._lock:
            await self._kill_process()
            self._connected = False
            self._tools.clear()

    async def _kill_process(self):
        """Terminate the subprocess if running."""
        if self._process:
            try:
                self._process.stdin.close()
            except Exception:
                pass
            try:
                self._process.kill()
            except Exception:
                pass
            try:
                await asyncio.wait_for(self._process.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                pass
            self._process = None

    # ---- Watchdog (auto-restart on crash) ----

    def _start_watchdog(self):
        """Start a background task that monitors the subprocess and restarts it if it dies."""
        if self._watchdog_task and not self._watchdog_task.done():
            return

        async def _watch():
            while not self._shutting_down:
                await asyncio.sleep(3)  # check every 3s
                if self._shutting_down:
                    return
                if not self._process:
                    continue
                if self._process.returncode is not None:
                    exit_code = self._process.returncode
                    self._process = None
                    self._connected = False
                    self._restart_count += 1
                    logger.warning(
                        f"[JLC MCP] Subprocess exited with code {exit_code} "
                        f"(restart {self._restart_count}/{self._max_restarts})"
                    )
                    if self._restart_count <= self._max_restarts:
                        await asyncio.sleep(1)
                        await self.initialize()
                    else:
                        logger.error(
                            f"[JLC MCP] Subprocess crashed {self._max_restarts} times, "
                            f"giving up. Check jlcmcp logs."
                        )

        self._watchdog_task = asyncio.ensure_future(_watch())
        logger.debug("[JLC MCP] Watchdog started")

    def _stop_watchdog(self):
        """Stop the watchdog task."""
        if self._watchdog_task and not self._watchdog_task.done():
            self._watchdog_task.cancel()
        self._watchdog_task = None

    # ---- Config Sync (push discovered gateway URL to jlc-bridge) ----

    async def sync_config_to_bridge(self) -> bool:
        """
        Push the discovered gateway URL to the jlc-bridge plugin inside EDA.
        This ensures the plugin knows where to connect, even if it was
        started before the gateway or on a non-default port.
        """
        if not self._connected:
            await self.ensure_connected()

        try:
            result = await self.call_tool("pcb_sync_config", {
                "wsUrl": self._gateway_url,
            })
            if result.success:
                logger.info(f"[JLC MCP] Synced gateway URL to bridge: {self._gateway_url}")
                return True
            else:
                logger.warning(f"[JLC MCP] Config sync failed: {result.error}")
                return False
        except Exception as e:
            logger.warning(f"[JLC MCP] Config sync error: {e}")
            return False

    # ---- Full end-to-end health check ----

    async def check_bridge_health(self) -> Dict[str, Any]:
        """
        Perform a full round-trip health check through the entire chain:
          Python → jlcmcp process → gateway → jlc-bridge → EDA API

        Returns a dict with status, diagnostics, and actionable suggestions.
        """
        result = {
            "timestamp": time.time(),
            "status": "unknown",
            "layers": {},
            "suggestions": [],
            "ready": False,
        }

        # Layer 1: subprocess alive
        if not self._process or self._process.returncode is not None:
            result["layers"]["jlcmcp_process"] = "dead"
            result["suggestions"].append("jlcmcp 进程未运行 — 请运行: cd jlcmcp && npm run build")
            result["status"] = "error"
            return result
        result["layers"]["jlcmcp_process"] = "alive"

        # Layer 2: MCP protocol
        if not self._connected:
            result["layers"]["mcp_protocol"] = "disconnected"
            result["suggestions"].append("MCP 协议未连接 — jlcmcp 进程正在运行但 MCP 握手失败")
            result["status"] = "error"
            return result
        result["layers"]["mcp_protocol"] = "connected"

        # Try a ping first
        try:
            ping_result = await self.call_tool("pcb_ping", {}, timeout=5)
            if not ping_result.success:
                result["layers"]["bridge_ping"] = {"status": "failed", "error": ping_result.error}
                result["suggestions"].append(
                    "Gateway 连接失败 — 请确认 gateway 正在运行且端口正确"
                )
                result["status"] = "degraded"
                return result
            result["layers"]["bridge_ping"] = {"status": "ok", "data": ping_result.content[:200]}
        except Exception as e:
            result["layers"]["bridge_ping"] = {"status": "failed", "error": str(e)[:200]}
            result["suggestions"].append("ping 超时 — gateway 可能未运行或端口不正确")
            result["status"] = "degraded"
            return result

        # Layer 3: end-to-end health (exercises the full chain)
        try:
            health_result = await self.call_tool("pcb_health", {}, timeout=5)
            if health_result.success and '"status":"ok"' in health_result.content:
                result["layers"]["eda_bridge"] = "alive"
                result["status"] = "healthy"
                result["ready"] = True
            else:
                result["layers"]["eda_bridge"] = {
                    "status": "degraded",
                    "detail": health_result.content[:300],
                }
                result["suggestions"].append(
                    "嘉立创 EDA 连接异常 — 请确认: 1) EDA 已打开 2) jlc-bridge 插件已安装并启用"
                )
                result["status"] = "degraded"
        except Exception as e:
            result["layers"]["eda_bridge"] = {"status": "failed", "error": str(e)[:200]}
            result["suggestions"].append(f"端到端检查失败: {e}")
            result["status"] = "degraded"

        return result

    async def ensure_alive(self) -> bool:
        """
        Ensure the entire chain is alive and ready.
        1. Start/restart subprocess if needed
        2. Verify MCP protocol is connected
        3. Optionally sync config to bridge

        Returns True if at least the jlcmcp process + MCP protocol are alive.
        """
        if not self._connected:
            logger.info("[JLC MCP] Not connected, initializing...")
            ok = await self.initialize()
            if not ok:
                return False

        # Verify process is still running
        if self._process and self._process.returncode is not None:
            logger.warning(
                f"[JLC MCP] Process died (exit={self._process.returncode}), restarting..."
            )
            self._connected = False
            ok = await self.initialize()
            if not ok:
                return False

        return self._connected

    # ---- Tool Discovery ----

    async def list_tools(self, category: Optional[str] = None) -> List[JLCToolDef]:
        """
        List all available JLC MCP tools, optionally filtered by category.

        Categories: state, component, routing, copper, silkscreen,
                    advanced, schematic, calculator, agent
        """
        if not self._connected:
            await self.ensure_connected()

        tools = list(self._tools.values())

        if category and category in self.TOOL_CATEGORIES:
            allowed = set(self.TOOL_CATEGORIES[category])
            tools = [t for t in tools if t.name in allowed]

        return tools

    async def list_readonly_tools(self) -> List[JLCToolDef]:
        """List read-only tools (safe for analysis)."""
        if not self._connected:
            await self.ensure_connected()
        return [t for t in self._tools.values() if t.name in self.READONLY_TOOLS]

    async def list_write_tools(self) -> List[JLCToolDef]:
        """List write tools (modify PCB/schematic)."""
        if not self._connected:
            await self.ensure_connected()
        return [t for t in self._tools.values() if t.name in self.WRITE_TOOLS]

    # ---- Tool Execution ----

    async def call_tool(
        self,
        name: str,
        arguments: Dict[str, Any] = None,
        timeout: float = None,
    ) -> JLCCallResult:
        """
        Call a JLC MCP tool.

        DESIGN RULE: timeouts are NOT retried. A timeout means the gateway/bridge
        is unreachable — retrying with the same parameters will only waste time.
        Fast-fail in ≤15s so the user gets a clear error, not a 10-minute stall.
        """
        if not self._connected:
            await self.ensure_connected()

        if arguments is None:
            arguments = {}

        timeout = timeout or resilience.mcp_call_timeout

        try:
            response = await asyncio.wait_for(
                self._send_request("tools/call", {
                    "name": name,
                    "arguments": arguments,
                }),
                timeout=timeout,
            )

            if response is None:
                self._connected = False
                return JLCCallResult(
                    success=False, content="", tool_name=name,
                    error=_enrich_error("jlcmcp 服务无响应（进程可能已退出）", name),
                )

            if "error" in response:
                err_msg = response["error"].get("message", "Unknown error")
                return JLCCallResult(
                    success=False, content="", tool_name=name,
                    error=_enrich_error(err_msg, name),
                )

            result = response.get("result", {})
            content_blocks = result.get("content", [])
            is_error = result.get("isError", False)

            text_parts = []
            image_data = None
            image_mime = None

            for block in content_blocks:
                if block.get("type") == "text":
                    text_parts.append(block.get("text", ""))
                elif block.get("type") == "image":
                    image_data = block.get("data", "")
                    image_mime = block.get("mimeType", "image/png")

            text = "\n".join(text_parts)

            # Tool-level errors also get enriched
            enriched_error = None
            if is_error and text:
                enriched_error = _enrich_error(text, name)

            return JLCCallResult(
                success=not is_error,
                content=text,
                tool_name=name,
                error=enriched_error or (text if is_error else None),
                is_image=bool(image_data),
                image_data=image_data,
                image_mime=image_mime,
            )

        except asyncio.TimeoutError:
            self._connected = False
            return JLCCallResult(
                success=False, content="", tool_name=name,
                error=_enrich_error(
                    f"嘉立创 EDA 连接超时（{timeout}s 无响应）。"
                    f"Gateway: {self._gateway_url}",
                    name,
                ),
            )
        except Exception as e:
            return JLCCallResult(
                success=False, content="", tool_name=name,
                error=_enrich_error(f"工具调用异常: {str(e)[:300]}", name),
            )

    # ---- Health Check ----

    async def health_check(self) -> bool:
        """Ping the jlcmcp server to verify connectivity."""
        if not self._process or not self._connected:
            return False

        now = time.monotonic()
        if now - self._last_health_check < resilience.mcp_health_check_interval:
            return True

        try:
            response = await asyncio.wait_for(
                self._send_request("ping", {}),
                timeout=5.0,
            )
            alive = response is not None and "error" not in response
            if alive:
                self._last_health_check = now
            else:
                self._connected = False
            return alive
        except Exception:
            self._connected = False
            return False

    async def ensure_connected(self) -> bool:
        """Ensure we have an active connection; reconnect if needed."""
        if not self._connected or not await self.health_check():
            logger.info("[JLC MCP] Reconnecting...")
            await self._kill_process()
            return await self.initialize()
        return True

    # ---- JSON-RPC stdio communication ----

    async def _send_request(
        self, method: str, params: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """Send a JSON-RPC request and wait for the response."""
        if not self._process or self._process.stdin is None:
            return None

        self._request_id += 1
        request = {
            "jsonrpc": "2.0",
            "id": self._request_id,
            "method": method,
            "params": params,
        }

        try:
            payload = json.dumps(request, ensure_ascii=False) + "\n"
            self._process.stdin.write(payload.encode("utf-8"))
            await self._process.stdin.drain()
        except Exception as e:
            logger.error(f"[JLC MCP] Failed to write to stdin: {e}")
            self._connected = False
            return None

        # Read response from stdout
        try:
            response_line = await asyncio.wait_for(
                self._read_line(), timeout=resilience.mcp_call_timeout
            )
            if response_line:
                return json.loads(response_line)
            return None
        except asyncio.TimeoutError:
            logger.error(f"[JLC MCP] Timeout waiting for response to {method}")
            return None
        except json.JSONDecodeError as e:
            logger.error(f"[JLC MCP] Invalid JSON response: {e}")
            return None
        except Exception as e:
            logger.error(f"[JLC MCP] Read error: {e}")
            self._connected = False
            return None

    async def _send_notification(self, method: str, params: Dict[str, Any]):
        """Send a JSON-RPC notification (no response expected)."""
        if not self._process or self._process.stdin is None:
            return

        notification = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
        }

        try:
            payload = json.dumps(notification, ensure_ascii=False) + "\n"
            self._process.stdin.write(payload.encode("utf-8"))
            await self._process.stdin.drain()
        except Exception as e:
            logger.error(f"[JLC MCP] Failed to send notification: {e}")

    async def _read_line(self) -> Optional[str]:
        """Read one line from the subprocess stdout."""
        if not self._process or self._process.stdout is None:
            return None

        while True:
            # Check if we have a complete line in the buffer
            if b"\n" in self._stdout_buffer:
                line, self._stdout_buffer = self._stdout_buffer.split(b"\n", 1)
                return line.decode("utf-8").strip()

            # Read more data
            try:
                chunk = await self._process.stdout.read(4096)
                if not chunk:
                    # Process closed stdout
                    self._connected = False
                    return None
                self._stdout_buffer += chunk
            except Exception as e:
                logger.error(f"[JLC MCP] stdout read error: {e}")
                return None


# ============================================================
# Global instance
# ============================================================

_jlc_client: Optional[JLCMCPClient] = None


def get_jlc_client() -> JLCMCPClient:
    """Get or create the global JLC MCP client instance."""
    global _jlc_client
    if _jlc_client is None:
        _jlc_client = JLCMCPClient()
    return _jlc_client


async def init_jlc_client() -> bool:
    """Initialize the JLC MCP client. Returns True if successful."""
    client = get_jlc_client()
    if client.is_connected:
        return True
    return await client.initialize()


async def shutdown_jlc_client():
    """Shutdown the JLC MCP client."""
    global _jlc_client
    if _jlc_client:
        await _jlc_client.shutdown()
        _jlc_client = None
