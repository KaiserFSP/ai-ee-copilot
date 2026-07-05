#!/usr/bin/env python3
"""
Python backend auto-setup script for Windows.
Called by Electron main process to ensure Python deps are installed.
"""
import sys
import subprocess
import os
from pathlib import Path


REQUIRED_PACKAGES = [
    "fastapi",
    "uvicorn",
    "pydantic",
    "sqlalchemy",
    "openpyxl",
    "pandas",
    "PyMuPDF",
    "pdfplumber",
    "Pillow",
    "anthropic",
    "openai",
    "chromadb",
    "sse-starlette",
    "python-multipart",
    "aiofiles",
]


def get_python_cmd() -> str:
    """Find the best available Python command."""
    candidates = ["python", "python3", "py", "py -3"]
    for cmd in candidates:
        try:
            result = subprocess.run(
                f"{cmd} --version",
                shell=True,
                capture_output=True,
                text=True,
            )
            if result.returncode == 0:
                version_str = result.stdout.strip()
                if "Python 3" in version_str:
                    parts = version_str.split()
                    version = parts[1] if len(parts) > 1 else "0.0.0"
                    major, minor = version.split('.')[:2]
                    if int(major) >= 3 and int(minor) >= 10:
                        return cmd
        except Exception:
            continue
    return "python"  # fallback


def check_package(package_name: str) -> bool:
    """Check if a Python package is installed."""
    try:
        __import__(package_name.replace("-", "_"))
        return True
    except ImportError:
        return False


def install_dependencies(python_cmd: str):
    """Install required Python packages."""
    print(f"[Setup] Using Python: {python_cmd}")
    print(f"[Setup] Installing {len(REQUIRED_PACKAGES)} packages...")

    # Try batch install first
    for i, package in enumerate(REQUIRED_PACKAGES):
        print(f"[Setup] [{i+1}/{len(REQUIRED_PACKAGES)}] {package}...", end=" ", flush=True)
        try:
            subprocess.run(
                [python_cmd, "-m", "pip", "install", "--quiet", package],
                capture_output=True,
                timeout=120,
                check=True,
            )
            print("✓")
        except subprocess.CalledProcessError as e:
            print(f"✗ ({e.returncode})")
        except subprocess.TimeoutExpired:
            print("⏱ Timeout")


def setup_environment():
    """Main setup function."""
    print("=" * 50)
    print("AI电子工程师副驾驶 — Python环境配置")
    print("=" * 50)

    python_cmd = get_python_cmd()
    print(f"\n📍 检测到 Python: {python_cmd}")

    # Check existing packages
    missing = [p for p in REQUIRED_PACKAGES if not check_package(p)]
    installed = len(REQUIRED_PACKAGES) - len(missing)

    print(f"📦 已安装: {installed}/{len(REQUIRED_PACKAGES)}")
    if missing:
        print(f"📦 待安装: {len(missing)} ({', '.join(missing[:5])}...)")
    else:
        print("✅ 所有Python依赖已安装")

    # Install missing
    if missing:
        print("\n🔧 开始安装缺失的依赖...\n")
        install_dependencies(python_cmd)

        # Recheck
        still_missing = [p for p in REQUIRED_PACKAGES if not check_package(p)]
        if still_missing:
            print(f"\n⚠️ {len(still_missing)} 个包安装失败")
            print("请手动执行: pip install -r backend/requirements.txt")
            return False

    print("\n✅ Python环境配置完成!")
    return True


if __name__ == "__main__":
    success = setup_environment()
    sys.exit(0 if success else 1)
