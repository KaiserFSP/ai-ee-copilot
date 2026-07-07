import subprocess
import time

subprocess.run('cd /d F:\\lmuiwlbk\\ai-ee-copilot && start start.bat',shell=True)
time.sleep(15)
subprocess.run('cd /d F:\\lmuiwlbk\\ai-ee-copilot && npm run dev',shell=True)