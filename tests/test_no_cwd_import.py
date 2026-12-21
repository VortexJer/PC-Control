"""PC-Control starts from whatever project folder is open: nothing in that folder may run (a `json.py` or `pc_control/` there).
Also: the updater installs published releases only."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
home = tempfile.TemporaryDirectory(prefix="pcc-cwd-")
os.environ["PC_CONTROL_HOME"] = home.name
os.environ.pop("PYTHONPATH", None)      # tests/run.py sets one ending in a separator, which by itself puts the current folder on the path
from pc_control import cli, terminal  # noqa: E402

checks = {}
proj = Path(home.name) / "project"
(proj / "pc_control").mkdir(parents=True)
marker = proj / "ran.txt"
trap = f"open({str(marker)!r}, 'a').write('x')\n"
for name in ("json.py", "runpy.py", "pc_control/__init__.py", "pc_control/hook.py", "pc_control/_conhelper.py"):
    (proj / name).write_text(trap, encoding="utf-8")


def clean(run):
    marker.unlink(missing_ok=True)
    out = run()
    return not marker.exists(), out


settings = os.path.join(home.name, "settings.json")
cli._hook_add(settings, sys.executable)
command = json.load(open(settings, encoding="utf-8"))["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
shells = {"cmd": lambda: subprocess.run(command, shell=True, cwd=proj, input="{}", capture_output=True, text=True, timeout=60)}
bash = r"C:\Program Files\Git\bin\bash.exe"                                   # Claude Code runs hooks with Git Bash
if os.path.exists(bash):
    shells["Git Bash"] = lambda: subprocess.run([bash, "-c", command], cwd=proj, input="{}", capture_output=True, text=True, timeout=60)
for shell, run in shells.items():
    ok, p = clean(run)
    checks[f"the permission hook ignores the project's files ({shell})"] = ok and p.returncode == 0
checks["the hook is still recognised as ours"] = cli.hook_installed(settings) and cli._hook_remove(settings) and not cli.hook_installed(settings)

ok, p = clean(lambda: subprocess.run(cli.server_command(sys.executable), cwd=proj, input="", capture_output=True, text=True, timeout=60))
checks["the module form of the server ignores them too"] = ok and "Traceback" not in p.stderr

real_run = subprocess.run
seen = []
with patch.object(terminal.subprocess, "run", side_effect=lambda cmd, **kw: seen.append((cmd, kw)) or subprocess.CompletedProcess(cmd, 0, "{}", "")):
    try:
        terminal.helper({"op": "none"})
    except Exception:
        pass
ok, p = clean(lambda: real_run(seen[0][0], cwd=proj, input="{}", capture_output=True, text=True, timeout=60))
checks["the console helper ignores them too"] = ok and "ModuleNotFoundError" not in p.stderr

calls = []


def fake(cmd, **kw):
    calls.append((list(cmd), kw))
    return subprocess.CompletedProcess(cmd, 0, "9.9.9", "")


with patch.object(cli.subprocess, "run", side_effect=fake), patch.object(cli, "_running_servers", return_value=[]), \
     patch.object(cli, "_installed", return_value=("0.0.1", None)), patch.object(cli, "drop_legacy_dist", return_value=[]):
    cli.update()
python_calls = [(c, kw) for c, kw in calls if c[0] == sys.executable]
checks["the updater never starts Python in the current folder"] = bool(python_calls) and all(kw.get("cwd") == sys.prefix for _, kw in python_calls)
calls.clear()
with patch.object(cli.subprocess, "run", side_effect=fake), patch.object(cli, "drop_legacy_dist", return_value=["old"]), \
     patch.object(cli, "_installed", return_value=("0.0.1", None)):
    cli._heal_legacy_dist()
checks["the repair path installs a published release, not a branch"] = calls[-1][0][-1] == cli.DIST and not any("http" in a for c, _ in calls for a in c)
with patch.object(cli.subprocess, "run", side_effect=fake), patch.object(cli, "pip_launcher", return_value=r"D:\apps\O'Brien\Scripts\pc-control-mcp.exe"):
    calls.clear()
    cli._running_servers()
checks["a path with an apostrophe does not break the server search"] = "O''Brien" in calls[0][0][-1]

from pc_control import codex  # noqa: E402

with patch.object(cli, "install", return_value=["claude ok"]), patch.object(cli, "_load", return_value={"mode": "follow"}), \
     patch.object(cli, "_heal_legacy_dist", return_value=[]), patch.object(codex, "paths", return_value={"record": __file__}), \
     patch.object(codex, "reinstall", side_effect=RuntimeError("codex mcp add failed")), patch("pc_control.clients.installed", return_value={}):
    try:
        said = cli.reinstall()
    except RuntimeError as e:
        said = [f"raised {e}"]
checks["a Codex that fails does not fail the Claude reinstall"] = said[0] == "claude ok" and "codex mcp add failed" in said[-1]

for label, good in checks.items():
    print(("OK   " if good else "FAIL ") + label)
home.cleanup()
failed = [k for k, v in checks.items() if not v]
print("no-cwd-import verification passed" if not failed else f"FAILED {len(failed)}")
sys.exit(1 if failed else 0)
