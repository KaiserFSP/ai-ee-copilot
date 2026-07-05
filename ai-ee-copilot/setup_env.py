#!/usr/bin/env python3
"""
AI电子工程师副驾驶 — 一键环境配置脚本

Usage:
  python setup_env.py           # 完整安装(推荐)
  python setup_env.py --check   # 仅检查环境
  python setup_env.py --python  # 仅安装Python依赖
  python setup_env.py --node    # 仅安装Node.js依赖
  python setup_env.py --seed    # 仅初始化知识库
  python setup_env.py --clean   # 清理环境

Requirements:
  - Python >= 3.10 (https://python.org)
  - Node.js >= 18   (https://nodejs.org)
  - pnpm (推荐, npm install -g pnpm) 或 npm
"""

import sys
import subprocess
import os
import platform
import shutil
from pathlib import Path
import argparse

ROOT = Path(__file__).parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT


class Colors:
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    RED = "\033[91m"
    BLUE = "\033[94m"
    CYAN = "\033[96m"
    BOLD = "\033[1m"
    RESET = "\033[0m"


def print_header(text: str):
    print(f"\n{Colors.BOLD}{Colors.BLUE}{'='*60}{Colors.RESET}")
    print(f"{Colors.BOLD}{Colors.BLUE}  {text}{Colors.RESET}")
    print(f"{Colors.BOLD}{Colors.BLUE}{'='*60}{Colors.RESET}\n")


def print_ok(text: str):
    print(f"  {Colors.GREEN}✅ {text}{Colors.RESET}")


def print_warn(text: str):
    print(f"  {Colors.YELLOW}⚠️  {text}{Colors.RESET}")


def print_err(text: str):
    print(f"  {Colors.RED}❌ {text}{Colors.RESET}")


def print_info(text: str):
    print(f"  {Colors.CYAN}ℹ️  {text}{Colors.RESET}")


def run_cmd(cmd: list, cwd: Path = None, check: bool = True, capture: bool = False):
    """
    Run a command safely on Windows.
    Handles .cmd/.bat resolution that subprocess misses on some setups.
    """
    cwd = cwd or ROOT

    # On Windows, resolve .cmd/.bat extensions explicitly
    # subprocess.run(["npm", "--version"]) may fail even if "where npm" succeeds
    executable = cmd[0]
    if os.name == "nt" and not os.path.splitext(executable)[1]:
        resolved = shutil.which(executable)
        if resolved:
            cmd = [resolved] + list(cmd[1:])

    try:
        if capture:
            result = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, check=check)
            return result.stdout.strip()
        else:
            subprocess.run(cmd, cwd=str(cwd), check=check)
            return None
    except subprocess.CalledProcessError as e:
        if check:
            print_err(f"Command failed: {' '.join(cmd)}")
            if e.stderr:
                print_err(f"  {e.stderr[:500]}")
        return None
    except FileNotFoundError:
        print_err(f"Command not found: {cmd[0]}")
        return None


# ============================================================
# Check Functions
# ============================================================

def check_python() -> bool:
    """Verify Python >= 3.10."""
    version = sys.version_info
    if version >= (3, 10):
        print_ok(f"Python {version.major}.{version.minor}.{version.micro}")
        return True
    else:
        print_err(f"Python {version.major}.{version.minor} — 需要 >= 3.10")
        print_info("下载: https://python.org/downloads/")
        return False


def check_node() -> bool:
    """Verify Node.js >= 18."""
    version_str = run_cmd(["node", "--version"], capture=True)
    if version_str:
        v = version_str.lstrip("v")
        parts = v.split(".")
        if int(parts[0]) >= 18:
            print_ok(f"Node.js {v}")
            return True
        else:
            print_err(f"Node.js {v} — 需要 >= 18")
    else:
        print_err("Node.js 未安装")
    print_info("下载: https://nodejs.org/ (推荐LTS版本)")
    return False


def check_pnpm() -> bool:
    """
    Verify a Node.js package manager is available.
    Checks pnpm first, then npm. Also searches common Windows install paths.
    """
    # Check pnpm
    pnpm_path = run_cmd(["where", "pnpm"], capture=True, check=False)
    if pnpm_path:
        version_str = run_cmd(["pnpm", "--version"], capture=True, check=False)
        if version_str:
            print_ok(f"pnpm {version_str}")
            return True

    # Check npm
    npm_path = run_cmd(["where", "npm"], capture=True, check=False)
    if npm_path:
        version_str = run_cmd(["npm", "--version"], capture=True, check=False)
        if version_str:
            print_ok(f"npm {version_str} (fallback)")
            return True

    # Neither found via PATH — check common install locations
    common_paths = [
        os.path.expandvars(r"%APPDATA%\npm\pnpm.cmd"),
        os.path.expandvars(r"%APPDATA%\npm\npm.cmd"),
        os.path.expandvars(r"%LOCALAPPDATA%\pnpm\pnpm.exe"),
        r"C:\Program Files\nodejs\npm.cmd",
        r"C:\Program Files\nodejs\pnpm.cmd",
    ]

    for p in common_paths:
        if os.path.exists(p):
            print_ok(f"Found: {p}")
            print_info("It may not be in PATH. Consider adding to system PATH.")
            print_info("Or run: npm install -g pnpm  (as Administrator)")
            return True

    # Completely missing
    print_err("npm/pnpm not found")
    print_info("Install Node.js from: https://nodejs.org/")
    print_info("Then install pnpm:   npm install -g pnpm")
    return False


def check_python_packages() -> dict:
    """
    Check which Python packages are installed vs missing.
    Checks inside .venv if it exists, otherwise checks system Python.
    """
    req_file = BACKEND / "requirements.txt"
    if not req_file.exists():
        print_err("requirements.txt 不存在")
        return {"installed": [], "missing": []}

    # Use .venv Python if available
    venv_python = get_venv_python()
    python_exe = str(venv_python) if venv_python.exists() else sys.executable

    installed = []
    missing = []

    with open(req_file, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            pkg_name = line.split("==")[0].split(">=")[0].split("[")[0].strip()
            result = subprocess.run(
                [python_exe, "-c", f"import {pkg_name.replace('-', '_')}"],
                capture_output=True,
            )
            if result.returncode == 0:
                installed.append(pkg_name)
            else:
                missing.append(pkg_name)

    return {"installed": installed, "missing": missing, "python_used": python_exe}


# ============================================================
# Install Functions
# ============================================================

VENV_DIR = ROOT / ".venv"


def get_venv_python() -> Path:
    """Get the Python executable path inside the virtual environment."""
    if os.name == "nt":
        return VENV_DIR / "Scripts" / "python.exe"
    else:
        return VENV_DIR / "bin" / "python"


def is_venv_active() -> bool:
    """Check if we're running inside the project's .venv."""
    expected = str(get_venv_python().resolve())
    actual = str(Path(sys.executable).resolve())
    return os.path.normcase(expected) == os.path.normcase(actual)


def ensure_venv() -> bool:
    """
    Ensure a project-local virtual environment exists at .venv/.
    Creates one if it doesn't exist.
    Returns True if .venv is ready.
    """
    venv_python = get_venv_python()

    if venv_python.exists():
        print_ok(f"虚拟环境已存在: .venv\\")
        return True

    print_header("🔧 创建项目虚拟环境 (.venv)")

    print_info("创建中... (所有Python包将安装到此目录，不会影响系统环境)")
    result = subprocess.run(
        [sys.executable, "-m", "venv", str(VENV_DIR), "--clear"],
        cwd=str(ROOT),
    )

    if result.returncode != 0:
        print_err("虚拟环境创建失败")
        return False

    # Verify
    if venv_python.exists():
        print_ok(f"虚拟环境已创建: .venv\\")
        return True
    else:
        print_err(f"虚拟环境创建异常: {venv_python} 不存在")
        return False


def install_python_deps():
    """
    Install Python dependencies INTO THE PROJECT'S .venv.
    NEVER installs to the system/global Python.
    """
    print_header("📦 安装 Python 依赖 (→ .venv)")

    # Step 1: Ensure .venv exists
    if not ensure_venv():
        return False

    venv_python = get_venv_python()
    req_file = BACKEND / "requirements.txt"

    if not req_file.exists():
        print_err(f"requirements.txt 不存在: {req_file}")
        return False

    # Step 2: Upgrade pip inside venv
    print_info("升级 pip...")
    subprocess.run(
        [str(venv_python), "-m", "pip", "install", "--upgrade", "pip", "--quiet"],
        cwd=str(ROOT),
        capture_output=True,
    )

    # Step 3: Install all packages into .venv (with retry for network errors)
    print_info(f"Python: {venv_python}")
    print_info(f"Target: .venv\\ (isolated from system Python)")
    print_info(f"Installing from: {req_file}")

    max_retries = 3
    for attempt in range(1, max_retries + 1):
        if attempt > 1:
            wait = attempt * 3
            print_info(f"Retry {attempt}/{max_retries} in {wait}s (network error recovery)...")
            import time
            time.sleep(wait)

        result = subprocess.run(
            [str(venv_python), "-m", "pip", "install", "-r", str(req_file)],
            cwd=str(ROOT),
        )

        if result.returncode == 0:
            pip_list = subprocess.run(
                [str(venv_python), "-m", "pip", "list"],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
            )
            package_count = max(0, pip_list.stdout.count('\n') - 2)
            print_ok(f"Python deps installed (~{package_count} packages -> .venv)")
            print_info("System Python not modified")
            return True

        # Network errors are worth retrying; other errors are not
        if attempt < max_retries:
            print_warn(f"Install attempt {attempt} failed (may be network), retrying...")

    print_err("Python dependency install failed after 3 attempts")
    print_info(f"Manual: {venv_python} -m pip install -r backend/requirements.txt")
    print_info("If persistent, try: pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple")
    return False


def check_node_packages() -> dict:
    """
    Check if Node.js packages are installed locally.
    Unlike Python, Node.js is always project-local (node_modules/).
    """
    node_modules = FRONTEND / "node_modules"
    if not node_modules.exists():
        return {"installed": False, "location": "缺失", "is_global": False}

    # Check a few key packages exist
    key_pkgs = ["electron", "react", "zustand", "vite", "tailwindcss"]
    found = []
    missing = []
    for pkg in key_pkgs:
        pkg_dir = node_modules / pkg
        if pkg_dir.exists():
            found.append(pkg)
        else:
            missing.append(pkg)

    return {
        "installed": len(missing) == 0,
        "location": f"node_modules/ ({len(list(node_modules.iterdir()))} 个包)",
        "is_global": False,  # Node.js默认局部安装, 除非显式使用 -g
        "found": found,
        "missing": missing,
    }


def _find_pm() -> str:
    """
    Find an available Node.js package manager.
    Returns the FULL resolved executable path, or empty string if none found.
    """
    # On Windows, npm is npm.cmd — shutil.which resolves the real path
    for name in ("pnpm", "npm"):
        resolved = shutil.which(name)
        if resolved:
            return resolved

    # Fallback: check common Windows paths directly
    for p in [
        os.path.expandvars(r"%APPDATA%\npm\pnpm.cmd"),
        os.path.expandvars(r"%APPDATA%\npm\npm.cmd"),
        r"C:\Program Files\nodejs\npm.cmd",
    ]:
        if os.path.exists(p):
            return p

    return ""


def install_node_deps():
    """
    Install Node.js dependencies to local node_modules/.
    npm/pnpm install (without -g) is inherently project-local.
    """
    print_header("Installing Node.js dependencies (-> node_modules)")

    pm = _find_pm()
    if not pm:
        print_err("No Node.js package manager found (pnpm or npm)")
        print_info("Install Node.js: https://nodejs.org/")
        print_info("Then run: npm install -g pnpm")
        return False

    pm_name = os.path.basename(pm).replace(".cmd", "").replace(".bat", "")
    print_info(f"Package manager: {pm} ({pm_name})")
    print_info("Target: node_modules/ (project-local, never global)")

    result = subprocess.run([pm, "install"], cwd=str(FRONTEND), shell=False)

    if result.returncode == 0 and (FRONTEND / "node_modules").exists():
        count = len(list((FRONTEND / "node_modules").iterdir()))
        print_ok(f"Node.js deps installed ({count} packages -> node_modules)")
        print_info("System Node.js global environment not modified")
        return True
    else:
        print_err("Node.js dependency installation failed")
        print_info(f"Manual: cd {str(FRONTEND)} && {pm} install")
        return False


def seed_knowledge_base():
    """Seed ChromaDB with initial data — using .venv Python."""
    print_header("🌱 初始化知识库")

    venv_python = get_venv_python()
    if not venv_python.exists():
        print_err(".venv 不存在，请先运行: python setup_env.py --python")
        return False

    # Run seeding as a subprocess with .venv Python
    # This ensures chromadb is used from .venv, not system
    seed_script = """
import sys
sys.path.insert(0, 'backend')
from knowledge.chroma_store import seed_knowledge_base, get_chroma_store
seed_knowledge_base()
store = get_chroma_store()
stats = store.get_collection_stats()
total = sum(stats.values())
print(f'SEED_OK:{total}')
for name, count in stats.items():
    print(f'  {name}: {count}')
"""

    try:
        result = subprocess.run(
            [str(venv_python), "-c", seed_script],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=60,
        )

        if "SEED_OK:" in result.stdout:
            for line in result.stdout.strip().split('\n'):
                if line.startswith("SEED_OK:"):
                    total = line.split(":")[1]
                    print_ok(f"知识库初始化完成: {total} 条记录")
                elif line.strip():
                    print_info(line.strip())
            return True
        else:
            print_err(f"知识库初始化失败")
            if result.stderr:
                print_err(f"  {result.stderr[:300]}")
            return False
    except Exception as e:
        print_err(f"知识库初始化异常: {e}")
        return False


def clean_environment():
    """Clean Python cache and build artifacts."""
    print_header("🧹 清理环境")

    dirs_to_clean = [
        ROOT / "__pycache__",
        BACKEND / "__pycache__",
        ROOT / "node_modules",
        ROOT / "dist",
        ROOT / "dist-electron",
        ROOT / "release",
    ]

    # Recursively clean __pycache__
    for pycache in ROOT.rglob("__pycache__"):
        if pycache.is_dir():
            shutil.rmtree(pycache, ignore_errors=True)
            print_info(f"已删除: {pycache.relative_to(ROOT)}")

    # Clean other dirs
    for d in dirs_to_clean:
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
            print_info(f"已删除: {d.relative_to(ROOT)}")

    print_ok("清理完成")


# ============================================================
# Main
# ============================================================

def create_data_directories():
    """Create data directories that the app expects."""
    from config import config as app_config_module
    # Direct import may fail if deps not installed, handle gracefully
    try:
        import config as cfg
        dirs = [
            cfg.config.data_dir,
            cfg.config.uploads_dir,
            cfg.config.knowledge_dir,
            cfg.config.chroma_dir,
            cfg.config.data_dir / "exports",
            cfg.config.data_dir / "cache",
        ]
        for d in dirs:
            d.mkdir(parents=True, exist_ok=True)
        print_info(f"数据目录: {cfg.config.data_dir}")
    except Exception:
        # Fallback: create directories manually
        appdata = os.getenv("APPDATA", os.path.expanduser("~"))
        data_dir = Path(appdata) / "ai-ee-copilot"
        for sub in ["uploads", "knowledge_base", "chroma_db", "exports", "cache"]:
            (data_dir / sub).mkdir(parents=True, exist_ok=True)
        print_info(f"数据目录: {data_dir}")


def main():
    parser = argparse.ArgumentParser(
        description="AI电子工程师副驾驶 — 环境配置工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python setup_env.py               # 完整安装(检查+Python+Node.js+知识库)
  python setup_env.py --check       # 仅检查环境
  python setup_env.py --python      # 仅安装Python依赖
  python setup_env.py --node        # 仅安装Node.js依赖
  python setup_env.py --seed        # 仅初始化知识库
  python setup_env.py --clean       # 清理环境缓存
        """,
    )
    parser.add_argument("--check", action="store_true", help="仅检查环境")
    parser.add_argument("--python", action="store_true", help="仅安装Python依赖")
    parser.add_argument("--node", action="store_true", help="仅安装Node.js依赖")
    parser.add_argument("--seed", action="store_true", help="仅初始化知识库")
    parser.add_argument("--clean", action="store_true", help="清理环境")

    args = parser.parse_args()

    # Banner
    print(f"""
{Colors.BOLD}{Colors.CYAN}
    ╔══════════════════════════════════════════════════╗
    ║     AI 电子工程师副驾驶 — 环境配置工具            ║
    ║     AI-EE-Copilot Environment Setup               ║
    ╚══════════════════════════════════════════════════╝
{Colors.RESET}
    平台: {platform.system()} {platform.machine()}
    项目: {ROOT}
    Python: {sys.version.split()[0]}
    """)

    # Select mode
    check_only = args.check
    python_only = args.python
    node_only = args.node
    seed_only = args.seed
    clean_only = args.clean

    if clean_only:
        clean_environment()
        return

    if seed_only:
        seed_knowledge_base()
        return

    # ---- Environment Check ----
    all_ok = True

    print_header("🔍 环境检查")
    if not check_python():
        all_ok = False
    if not check_node():
        all_ok = False
    if not check_pnpm():
        all_ok = False

    # Check Python packages
    pkgs = check_python_packages()
    if pkgs["missing"]:
        print_warn(f"缺失 {len(pkgs['missing'])} 个Python包: {', '.join(pkgs['missing'][:8])}...")
    else:
        python_source = "虚拟环境(.venv)" if ".venv" in pkgs.get("python_used", "") else "系统环境"
        print_ok(f"所有 {len(pkgs['installed'])} 个Python包已安装 ({python_source})")

    # Check Node.js packages (always local by nature)
    node_pkgs = check_node_packages()
    if node_pkgs["installed"]:
        print_ok(f"Node.js 依赖就绪 ({node_pkgs['location']})")
    else:
        print_warn(f"Node.js 依赖缺失: {', '.join(node_pkgs.get('missing', ['node_modules']))}")

    if check_only:
        if all_ok:
            print_ok("\n环境检查通过！执行 'python setup_env.py' 开始安装。")
        else:
            print_err("\n环境检查未通过，请修复上述问题后重试。")
        return

    # ---- Install ----
    if python_only:
        install_python_deps()
        return

    if node_only:
        install_node_deps()
        return

    # Full install
    print_header("🚀 开始完整安装")

    python_ok = True
    if pkgs["missing"]:
        python_ok = install_python_deps()
    else:
        print_ok("Python依赖已就绪")

    node_ok = install_node_deps()

    # Data directories
    create_data_directories()

    # Seed knowledge base
    kb_ok = seed_knowledge_base()

    # ---- Summary ----
    print_header("📊 安装总结")

    if python_ok:
        print_ok("Python 依赖")
    else:
        print_err("Python 依赖 — 请手动安装")

    if node_ok:
        print_ok("Node.js 依赖")
    else:
        print_err("Node.js 依赖 — 请手动安装")

    if kb_ok:
        print_ok("知识库初始化")
    else:
        print_warn("知识库初始化 — 可稍后执行: python setup_env.py --seed")

    print(f"""
{Colors.BOLD}🚀 启动应用:{Colors.RESET}

  终端1 (后端):
    cd backend
    python main.py
    → 后端运行在 http://localhost:8777
    → MCP Server 端点: http://localhost:8777/mcp/tools

  终端2 (前端):
    pnpm dev        (或 npm run dev)
    → 前端运行在 http://localhost:5173

{Colors.BOLD}📋 下一步:{Colors.RESET}

  1. 启动后端: cd backend && python main.py
  2. 启动前端: pnpm dev
  3. 打开设置页 (右上角 ⚙️) 配置LLM API Key
  4. 在知识库管理页 (设置→知识库) 点击"导入预置数据"
  5. 开始使用!

{Colors.BOLD}📖 完整文档:{Colors.RESET}
  README.md — 项目总览
  docs/SETUP.md — 环境配置详情
""")

    if not all_ok:
        print_warn("部分环境检查未通过，请查看上方输出并修复。")


if __name__ == "__main__":
    main()
