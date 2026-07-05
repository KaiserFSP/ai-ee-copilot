#!/usr/bin/env python3
"""
Build script for AI-EE-Copilot.
Handles: dependency check, Python env setup, knowledge base seeding, packaging.
"""
import sys
import subprocess
import argparse
from pathlib import Path

ROOT = Path(__file__).parent.parent


def check_python():
    """Verify Python version."""
    version = sys.version_info
    if version < (3, 10):
        print(f"❌ Python 3.10+ required, found {version.major}.{version.minor}")
        return False
    print(f"✅ Python {version.major}.{version.minor}.{version.micro}")
    return True


def check_node():
    """Verify Node.js is installed."""
    try:
        result = subprocess.run(["node", "--version"], capture_output=True, text=True)
        print(f"✅ Node.js {result.stdout.strip()}")
        return True
    except FileNotFoundError:
        print("❌ Node.js not found. Please install Node.js 18+")
        return False


def setup_python():
    """Install Python dependencies."""
    print("\n📦 Installing Python dependencies...")
    req_file = ROOT / "backend" / "requirements.txt"
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "-r", str(req_file)],
        check=True,
    )
    print("✅ Python dependencies installed")


def setup_frontend():
    """Install frontend dependencies."""
    print("\n📦 Installing frontend dependencies...")
    subprocess.run(["pnpm", "install"], cwd=str(ROOT), check=True)
    print("✅ Frontend dependencies installed")


def seed_data():
    """Seed the knowledge base."""
    print("\n🌱 Seeding knowledge base...")
    sys.path.insert(0, str(ROOT / "backend"))
    from knowledge.chroma_store import seed_knowledge_base
    seed_knowledge_base()
    print("✅ Knowledge base seeded")


def run_dev():
    """Start development mode."""
    print("\n🚀 Starting development mode...")
    print("In two separate terminals:")
    print("  1. cd backend && python main.py")
    print("  2. pnpm dev")


def run_tests():
    """Run the test suite."""
    print("\n🧪 Running tests...")
    subprocess.run(
        [sys.executable, "-m", "pytest", str(ROOT / "tests"), "-v"],
        check=False,
    )


def build():
    """Build the Electron app for production."""
    print("\n🔨 Building for production...")

    # Build frontend
    subprocess.run(["pnpm", "build"], cwd=str(ROOT), check=True)

    # Package with electron-builder
    subprocess.run(
        ["pnpm", "exec", "electron-builder", "--win", "--x64"],
        cwd=str(ROOT),
        check=True,
    )
    print("✅ Build complete! Check the 'release' directory.")


def clean():
    """Clean build artifacts."""
    dirs_to_clean = [
        ROOT / "dist",
        ROOT / "dist-electron",
        ROOT / "release",
        ROOT / "node_modules" / ".vite",
    ]
    for d in dirs_to_clean:
        if d.exists():
            import shutil
            shutil.rmtree(d)
            print(f"🧹 Cleaned: {d}")


def main():
    parser = argparse.ArgumentParser(description="AI-EE-Copilot Build Script")
    parser.add_argument("action", choices=[
        "check", "setup", "dev", "build", "test", "clean", "seed",
    ], help="Action to perform")
    args = parser.parse_args()

    actions = {
        "check": lambda: (check_python(), check_node()),
        "setup": lambda: (check_python(), setup_python(), setup_frontend(), seed_data()),
        "dev": run_dev,
        "build": lambda: (check_python(), check_node(), build()),
        "test": run_tests,
        "clean": clean,
        "seed": seed_data,
    }

    actions[args.action]()


if __name__ == "__main__":
    main()
