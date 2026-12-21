"""Dry selection checks never execute test bodies or open applications."""
import importlib.util
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
script = ROOT / "tests" / "run.py"
spec = importlib.util.spec_from_file_location("pcc_test_runner", script)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)

risky = {"terminal", "packet_type"}
available = {name for name in runner.GROUPS["typing"].split()
             if (ROOT / "tests" / f"test_{name}.py").is_file()}
assert risky <= available and risky <= runner.LIVE, "App-launching tests were not marked live"

for flags, expected in (([], available - risky), (["--live"], available)):
    result = subprocess.run([sys.executable, str(script), "typing", "--dry", *flags],
                            cwd=ROOT, capture_output=True, text=True, check=True)
    summary = result.stdout.splitlines()[-1].split()
    assert len(summary) >= 2 and summary[1] == "tests:", result.stdout
    selected = set(summary[2:])
    assert int(summary[0]) == len(selected), "Selection count does not describe the selected tests"
    assert selected == expected, (flags, selected, expected)

print("runner safe selection verification passed")
