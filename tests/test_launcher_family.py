"""A launcher that hands over and exits (git-gui.exe -> wish, sqldeveloper.exe -> java): the focus guard still knows what it
started is ours. No window is opened."""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pc_control.focus import FocusGuard

PYTHON = getattr(sys, "_base_executable", sys.executable)          # a venv's python.exe is itself a launcher
SPAWN = ("import subprocess, sys; print(subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'], "
         "stdout=subprocess.DEVNULL, creationflags=0x08000000).pid)")


def main():
    launcher = subprocess.Popen([PYTHON, "-c", SPAWN], stdout=subprocess.PIPE, text=True, creationflags=0x08000000)
    child = int(launcher.communicate(timeout=60)[0])               # the launcher has exited; its Popen keeps the handle
    guard = FocusGuard("pcc-no-such-program")
    try:
        guard.processes = [launcher]
        guard.refresh()
        checks = {"the child of an exited launcher is ours": child in guard.pids,
                  "the exited launcher's own pid is not": launcher.pid not in guard.pids}
    finally:
        guard.close()
        subprocess.run(["taskkill", "/F", "/PID", str(child)], capture_output=True)
    for name, ok in checks.items():
        print("OK  " if ok else "FAIL", name)
    if not all(checks.values()):
        print("launcher family verification FAILED")
        return 1
    print(f"launcher family verification passed ({len(checks)} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
