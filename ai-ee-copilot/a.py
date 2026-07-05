"""
AI-EE-Copilot 一键启动脚本（跨目录，可分享）
- 自动检测并配置环境
- 启动后端 + 前端
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent  # 项目根目录，无论项目放在哪里都能找到


def main():
    print(f"📁 项目根目录: {ROOT}")

    # Step 1: 检查环境 + 安装依赖
    print("\n🔧 检查并配置环境...")
    result = subprocess.run(
        [sys.executable, str(ROOT / "setup_env.py")],
        cwd=str(ROOT),
    )
    if result.returncode != 0:
        print("❌ 环境配置失败，请查看上方日志")
        input("按 Enter 退出...")
        return

    # Step 2: 启动（使用 start.bat / start.ps1）
    print("\n🚀 启动服务...")
    bat_path = ROOT / "start.bat"
    if bat_path.exists():
        subprocess.run(["cmd", "/c", "start", str(bat_path)], cwd=str(ROOT))
    else:
        # 直接启动后端+前端
        print("start.bat 不存在，直接启动...")
        venv_python = ROOT / ".venv" / "Scripts" / "python.exe"
        if not venv_python.exists():
            venv_python = sys.executable
        subprocess.Popen(
            [str(venv_python), str(ROOT / "backend" / "main.py")],
            cwd=str(ROOT / "backend"),
        )
        subprocess.Popen(
            ["cmd", "/c", "pnpm dev"],
            cwd=str(ROOT),
        )

    print("\n✅ 启动完成！")
    print("   后端: http://localhost:8777")
    print("   前端: http://localhost:5173")


if __name__ == "__main__":
    main()