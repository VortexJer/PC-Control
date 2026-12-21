"""Run only the tests that a change can break, grouped by what they cover.

    python tests/run.py                  what changed since HEAD (uncommitted)
    python tests/run.py --since bf0f087  what changed since a commit
    python tests/run.py typing web       whole groups
    python tests/run.py --list           the groups
    python tests/run.py --all

A source file names the groups it can affect. core.py and server.py hold everything, so there the CHANGED LINES decide.
LIVE tests use real installed apps (some CLOSE them: Calculator, Office, LibreOffice) or the real mouse: a group or a diff
never runs them; only --live (and never independence/editor_apps_live: run those by hand).
"""
import argparse
import glob
import os
import re
import subprocess
import sys
import time

LIVE = {"store_focus", "libreoffice_live", "excel", "word", "powerpoint", "java_live", "rdp_live", "rawinput_live",
        "independence", "editor_apps_live", "terminal", "packet_type"}
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

GROUPS = {
    "typing": "packet_type page_type write_confirmation modern_input richedit msaa terminal unnamed_field input_share field_targets",
    "mouse": "drag menu menu_real mark pixel_verify resize identity",
    "focus": "focus_guard focus_safety focus_recovery focus_concurrency guard_coverage guard_descriptor zorder putback tuck "
             "store_focus store_launch_regressions launch_focus back_on_create reused_window background",
    "launch": "launcher launcher_family lifecycle launch_focus store_launch_regressions reused_window",
    "reading": "slow_tree squeeze winui server steps sparse_tree",
    "web": "web web_bridge web_adopt web_guards",
    "clients": "clients codex cli cli_language hook perm_sessions no_cwd_import",
    "policy": "policy decide anticheat loop_guard hang",
    "visuals": "cursor animation_sync mark",
    "hidden": "hidden hidden_cleanup no_hidden",
    "office": "excel word powerpoint libreoffice_live",
    "java": "java_setup java_live",
    "remote": "rdp_live rawinput_live",
    "taskbar": "taskbar taskbar_target",
    "hygiene": "static hygiene",
}

SOURCES = {
    "actions": "mouse reading", "apps": "launch", "audio": "taskbar", "brand": "clients visuals", "cli": "clients", "clients": "clients",
    "codex": "clients", "cursor": "visuals", "envvars": "clients", "focus": "focus launch", "hidden": "hidden", "hook": "clients policy",
    "java": "java", "libreoffice": "office", "msaa": "typing", "office": "office", "perm": "clients policy", "policy": "policy",
    "rawkeys": "typing remote", "remote": "remote", "richedit": "typing", "scintilla": "typing", "squeeze": "reading",
    "terminal": "typing", "ui_text": "clients", "visuals": "visuals", "web": "web", "word": "office",
}

LINES = {                     # core.py / server.py: a changed line or its function name that says what it is about
    "typing": r"type|char|WM_CHAR|key", "mouse": r"click|drag|mouse|point|menu", "focus": r"focus|foreground|give_back|activat",
    "launch": r"open_|launch|startup|minimiz", "reading": r"look|walk|tree|ocr|grab|read", "web": r"\bweb\b", "policy": r"policy|secret|confirm",
}


def changed(since):
    def git(*a):
        r = subprocess.run(["git", "-C", ROOT, *a], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode:                                       # a mistyped revision must not read as "nothing changed"
            sys.exit(f"git {' '.join(a)} failed: {r.stderr.strip()[:200]}")
        return r.stdout
    base = since or "HEAD"
    files = [f for f in git("diff", "--name-only", base).splitlines() + git("ls-files", "--others", "--exclude-standard").splitlines() if f]
    groups, names = set(), set()
    for f in files:
        stem = os.path.splitext(os.path.basename(f))[0]
        if f.startswith("tests/") and stem.startswith("test_"):
            names.add(stem[5:])
        elif f.startswith("native/") or f.startswith("pc_control/native/"):
            groups |= {"focus", "typing"}
        elif f in ("pc_control/core.py", "pc_control/server.py"):
            diff = git("diff", "-U0", base, "--", f)
            touched = "\n".join(l for l in diff.splitlines() if l[:1] in "+-@" and l[:3] not in ("+++", "---"))
            groups |= {g for g, rx in LINES.items() if re.search(rx, touched, re.I)}
        elif f.startswith("pc_control/"):
            groups |= set(SOURCES.get(stem, "").split())
    return groups, names


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("groups", nargs="*")
    ap.add_argument("--since")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--live", action="store_true", help="also the tests that use (and may close) real apps")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--dry", action="store_true", help="say what would run")
    a = ap.parse_args()
    if a.list:
        for g, t in GROUPS.items():
            print(f"{g:8} {t}")
        return 0
    if a.all:
        names = {os.path.basename(f)[5:-3] for f in glob.glob(os.path.join(HERE, "test_*.py"))}
    else:
        unknown = [g for g in a.groups if g not in GROUPS]
        if unknown:
            ap.error("unknown group: " + " ".join(unknown))
        groups, names = (set(a.groups), set()) if a.groups else changed(a.since)
        for g in groups:
            names |= set(GROUPS[g].split())
        print("groups:", " ".join(sorted(groups)) or "-")
    names = sorted(n for n in names if os.path.exists(os.path.join(HERE, f"test_{n}.py")))
    never = {"independence", "editor_apps_live"}
    left = sorted(n for n in names if n in (never if a.live else LIVE))
    names = [n for n in names if n not in left]
    if left:
        print("not run (real apps or mouse):", " ".join(left))
    if a.dry or not names:
        print(len(names), "tests:", " ".join(names))
        return 0
    failed = []
    env = dict(os.environ, PYTHONUTF8="1", PYTHONPATH=ROOT + os.pathsep + os.environ.get("PYTHONPATH", ""))
    for n in names:
        t = time.time()
        try:
            r = subprocess.run([sys.executable, os.path.join(HERE, f"test_{n}.py")], cwd=ROOT, env=env, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=300, stdin=subprocess.DEVNULL)
            ok, out = r.returncode == 0, (r.stdout + r.stderr)
        except subprocess.TimeoutExpired:
            ok, out = False, "timed out after 300 s"
        print(f"{'ok  ' if ok else 'FAIL'} {n} ({time.time() - t:.0f}s)", flush=True)
        if not ok:
            failed.append(n)
            print("     " + "\n     ".join([l for l in out.splitlines() if re.search(r"FAIL|Error|assert", l)][-5:]))
    print(f"{len(names) - len(failed)}/{len(names)} passed" + (f"; failed: {' '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
