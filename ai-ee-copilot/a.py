import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).parent

subprocess.run(f'cd /d "{ROOT}" && start start.bat', shell=True)
time.sleep(15)
subprocess.run(f'cd /d "{ROOT}" && npm run dev', shell=True)