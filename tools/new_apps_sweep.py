"""Exercise disposable third-party windows through MCP; never reuse an existing window or choose arbitrary buttons."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.stdout.reconfigure(encoding="utf-8")

import win32api
import win32con
import win32event
import win32gui
import win32process
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image, ImageDraw
from input_watch import InputWatch
from pc_control import core, focus
from realapps import load

NAMES = ("7-Zip", "SumatraPDF", "VLC", "KeePass", "PuTTY", "Notepad++", "SQL Developer",
         "JMeter", "Git GUI", "VirtualBox", "Firefox", "Brave", "TeXworks")
SAFE_NAMES = ("View", "Ver", "Options", "Opciones", "Tools", "Herramientas", "General", "Settings",
              "Configuración", "About PuTTY", "Acerca de PuTTY", "Open application menu",
              "Abrir menú de la aplicación", "Customize and control Brave", "Personaliza y controla Brave")
SAFE = re.compile("^(?:" + "|".join(re.escape(name) for name in SAFE_NAMES) + ")$", re.I)


def target(text):
    matches = re.findall(r"^\[?(\d+):\s*(.*?)\]?\s+\((\w+)(?:, [^)]*)?\)$", text, re.M)
    return next(((key, name) for key, name, kind in matches
                 if kind in ("button", "menuitem", "menu", "tabitem") and SAFE.fullmatch(name)), None)


def readable(call):
    text = call.get("text", "")
    return bool(call.get("tool") == "look" and not call.get("error") and isinstance(text, str)
                and re.match(r"^(?!none\b)[a-z+]+ \d+tok \|", text)
                and (text.partition("\n")[2].strip() or call.get("images", 0)))


def inventory():
    portable = load()
    installed = {
        "7-Zip": "C:/Program Files/7-Zip/7zFM.exe",
        "Git GUI": "C:/Program Files/Git/cmd/git-gui.exe",
        "VirtualBox": "C:/Program Files/Oracle/VirtualBox/VirtualBox.exe",
        "TeXworks": str(Path.home() / "AppData/Local/Programs/MiKTeX/miktex/bin/x64/texworks.exe"),
    }
    keys = {"SumatraPDF": "sumatra", "VLC": "vlc", "KeePass": "keepass", "PuTTY": "putty",
            "Notepad++": "notepadpp", "SQL Developer": "sqldeveloper", "JMeter": "jmeter",
            "Firefox": "firefox", "Brave": "brave"}
    return [(name, installed.get(name) or portable.get(keys.get(name), {}).get("exe")) for name in NAMES]


def command(name, program, folder):
    args = [str(program)]
    document = folder / "pcc-disposable.txt"
    document.write_text("PC-CONTROL DISPOSABLE TEST\n", encoding="utf-8")
    if name == "Notepad++":
        args += ["-multiInst", "-nosession", "-noPlugin", "-settingsDir=" + str(folder), str(document)]
    elif name == "SumatraPDF":
        image = Image.new("RGB", (480, 640), "white")
        ImageDraw.Draw(image).text((40, 100), "PC-CONTROL DISPOSABLE TEST", fill="black")
        pdf = folder / "pcc-disposable.pdf"
        image.save(pdf)
        args += ["-appdata", str(folder), "-restrict", str(pdf)]
    elif name == "7-Zip":
        args += [str(folder)]
    elif name == "Firefox":
        args += ["-no-remote", "-profile", str(folder), "-offline", "about:blank"]
    elif name == "Brave":
        args += ["--user-data-dir=" + str(folder), "--no-first-run", "--no-default-browser-check",
                 "--disable-background-networking", "--disable-sync", "--disable-component-update", "about:blank"]
    elif name == "JMeter":
        java = Path(os.environ.get("JAVA_HOME", "")) / "bin/javaw.exe"
        args = [str(java), "-Duser.home=" + str(folder), "-jar", str(program), "-j", str(folder / "jmeter.log")]
    elif name == "TeXworks":
        args += [str(document)]
    return subprocess.list2cmdline(args)


def owned_windows(pids):
    return {window for window in core.top_windows() if core.window_pid(window) in pids}


async def probe(name, program, base):
    row = {"name": name, "status": "unavailable", "calls": [], "focus_takes": 0, "cleanup": []}
    if not program or not Path(program).is_file():
        row["note"] = "Executable absent; no download or installation attempted"
        return row
    folder = base / re.sub(r"\W+", "-", name)
    folder.mkdir()
    environment = {**os.environ, "PC_CONTROL_HOME": str(folder / "pcc-home"), "PC_CONTROL_MODE": "auto",
                   "PC_CONTROL_CURSOR": "off", "PC_CONTROL_CLIENT": "codex", "PYTHONUTF8": "1",
                   "APPDATA": str(folder / "roaming"),
                   "LOCALAPPDATA": str(folder / "local"), "IDE_USER_DIR": str(folder / "ide"),
                   "SQLDEVELOPER_USER_DIR": str(folder / "ide"), "VBOX_USER_HOME": str(folder / "vbox")}
    for key in ("APPDATA", "LOCALAPPDATA", "IDE_USER_DIR", "VBOX_USER_HOME"):
        Path(environment[key]).mkdir(parents=True, exist_ok=True)
    environment["JAVA_TOOL_OPTIONS"] = "-Duser.home=" + str(folder)
    before_windows = set(core.top_windows())
    _, threads = focus.snapshot("")
    before_pids = set(threads)
    owned = set()
    handles = {}
    mouse = win32api.GetCursorPos()
    tick = core._input_tick()
    params = StdioServerParameters(command=sys.executable, args=["-m", "pc_control.server"],
                                   cwd=str(ROOT), env=environment)
    watch = InputWatch()

    def remember(pid):
        if pid in before_pids or pid in handles:
            return
        try:
            rights = win32con.PROCESS_QUERY_LIMITED_INFORMATION | win32con.PROCESS_TERMINATE | win32con.SYNCHRONIZE
            handles[pid] = win32api.OpenProcess(rights, False, pid)
            owned.add(pid)
        except Exception as error:
            row["cleanup"].append("could not track process: " + str(error)[:100])

    try:
        with watch:
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()

                    async def call(tool, **arguments):
                        response = await asyncio.wait_for(session.call_tool(tool, arguments), 60)
                        text = "\n".join(item.text for item in response.content if getattr(item, "type", "") == "text")
                        error = bool(getattr(response, "isError", False) or text.startswith("Error executing tool "))
                        images = sum(getattr(item, "type", "") == "image" for item in response.content)
                        row["calls"].append({"tool": tool, "error": error, "text": text[:1400], "images": images})
                        if error:
                            raise RuntimeError(text[:500])
                        return text

                    opened = await call("open_app", command=command(name, program, folder), behind=True)
                    launched = re.search(r"pid (\d+)", opened)
                    if launched:
                        remember(int(launched.group(1)))
                    match = re.search(r"pid (\d+) \| (\d+) ", opened)
                    if not match:
                        raise RuntimeError("no identified application window: " + opened[:250])
                    pid, window = map(int, match.groups())
                    remember(pid)
                    actual_pid = win32process.GetWindowThreadProcessId(window)[1]
                    remember(actual_pid)
                    if window in before_windows or actual_pid in before_pids or actual_pid not in owned:
                        row["status"] = "existing-window-not-touched"
                        return row
                    row["window"] = window
                    await asyncio.sleep(0.7)
                    if not win32gui.IsWindow(window):
                        children, _ = focus.snapshot("", tuple(owned))
                        for child in children:
                            remember(child)
                        candidates = owned_windows(owned) - before_windows
                        if len(candidates) != 1:
                            raise RuntimeError("startup replaced the window ambiguously; no clicks attempted")
                        window = candidates.pop()
                    row["window"] = window
                    before = await call("look", window=str(window))
                    for attempt in range(8):
                        if readable(row["calls"][-1]) or not before.startswith("none "):
                            break
                        await asyncio.sleep(0.5)
                        before = await call("look", window=str(window))
                    row["route"] = before.split(" ", 1)[0]
                    if not readable(row["calls"][-1]):
                        row["status"] = "not-readable"
                        row["note"] = "No readable content after bounded startup wait; no click attempted"
                        return row
                    row["status"] = "readable"
                    found = await call("look", window=str(window), find="|".join(SAFE_NAMES))
                    chosen = target(found)
                    if chosen:
                        previous_windows = owned_windows(owned)
                        clicked = await call("click", window=str(window), target=chosen[0])
                        after = await call("look", window=str(window))
                        changed = before != after or previous_windows != owned_windows(owned)
                        row["action"] = chosen[1]
                        row["status"] = "observed" if clicked.startswith("ok") and changed else "unconfirmed"
                        await call("key", window=str(window), name="esc")
                    else:
                        row["note"] = "No explicitly allowlisted reversible target; no arbitrary click attempted"
                    image = core.grab(window, win32gui.GetWindowRect(window))
                    if image is not None:
                        capture = Image.fromarray(image[:, :, ::-1])
                        capture.thumbnail((700, 500))
                        path = folder / "screen.png"
                        capture.save(path)
                        row["capture"] = str(path)
    except Exception as error:
        failed = next((call["text"] for call in reversed(row["calls"]) if call.get("error")), None)
        detail = failed or str(error)
        row["status"] = "blocked" if "permission" in detail.lower() else "failure"
        row["note"] = detail[:600]
    finally:
        children, _ = focus.snapshot("", tuple(owned)) if owned else (set(), {})
        for child in children:
            remember(child)
        row["focus_takes"] = sum(event == 3 and pid in owned for event, hwnd, pid, stamp in watch.process_events)
        row["focus_events"] = [
            {"window": hwnd, "pid": pid, "stamp": stamp, "last_input": last,
             "input_age_ms": (stamp - last) & 0xFFFFFFFF if last is not None else None}
            for event, hwnd, pid, stamp, last in watch.input_events if event == 3 and pid in owned
        ]
        row["input_changed"] = core._input_tick() != tick
        row["mouse_moved_without_input"] = win32api.GetCursorPos() != mouse and not row["input_changed"]
        foreground = win32gui.GetForegroundWindow()
        borrowed = bool(foreground and core.window_pid(foreground) in owned and core._input_tick() != tick)
        for pid, handle in handles.items():
            try:
                if borrowed:
                    row["cleanup"].append("left open: user selected the disposable application")
                elif win32event.WaitForSingleObject(handle, 0) == win32event.WAIT_TIMEOUT:
                    win32api.TerminateProcess(handle, 0)
            except Exception as error:
                if win32event.WaitForSingleObject(handle, 0) == win32event.WAIT_TIMEOUT:
                    row["cleanup"].append("process cleanup: " + str(error)[:100])
            finally:
                win32api.CloseHandle(handle)
    return row


def validate(rows):
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("application records must be objects in a list")
    if sorted(row.get("name", "") for row in rows) != sorted(NAMES):
        raise ValueError("missing, duplicate or malformed application records")
    for row in rows:
        calls = row.get("calls", [])
        if not isinstance(calls, list) or not all(isinstance(call, dict) for call in calls):
            raise ValueError("malformed tool call evidence")
    read = sum(any(readable(call) for call in row.get("calls", [])) for row in rows)
    if read < 8:
        raise ValueError(f"only {read} applications actually read; at least 8 required")
    if any(row.get("focus_takes") or row.get("mouse_moved_without_input") for row in rows):
        raise ValueError("an application took foreground or moved the physical mouse; integration remains blocked")
    if any(row.get("status") in ("failure", "unconfirmed") for row in rows):
        raise ValueError("unresolved tool failures or unconfirmed actions; integration remains blocked")
    return read


async def run(output, only):
    base = Path(tempfile.mkdtemp(prefix="pcc-new-apps-"))
    rows = json.loads(output.read_text(encoding="utf-8")) if only and output.exists() else []
    for row in rows:
        for call in row.get("calls", []):
            if call.get("text", "").startswith("Error executing tool "):
                call["error"] = True
                row["status"] = "blocked" if "permission" in call["text"].lower() else "failure"
                row["note"] = "Reclassified from original reply; not retried. " + call["text"][:500]
    output.parent.mkdir(parents=True, exist_ok=True)
    for name, program in inventory():
        if only and name not in only:
            continue
        row = await probe(name, program, base)
        rows = [previous for previous in rows if previous["name"] != name]
        rows.append(row)
        temporary = output.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(output)
        print(f"{name}: {row['status']}; foreground events={row['focus_takes']}", flush=True)
    lines = ["# Barrido de aplicaciones nuevas — Codex", "",
             "Pruebas mediante MCP en ventanas nuevas; sin escritorio oculto ni clics arbitrarios.", "",
             "| Aplicación | Resultado | Acción | Foco | Nota |", "|---|---|---|---|---|"]
    for row in rows:
        cells = [row["name"], row["status"], row.get("action", "sin clic confirmado"),
                 str(row["focus_takes"]), row.get("note", "")]
        lines.append("| " + " | ".join(str(cell).replace("|", "/").replace("\n", " ") for cell in cells) + " |")
    lines += ["", "Capturas y perfiles desechables: " + str(base), "",
              "Un resultado readable solo acredita lectura. Unavailable y blocked no acreditan compatibilidad."]
    output.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("artifacts:", base)
    print("new application sweep verification passed:", validate(rows), "applications read")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path)
    parser.add_argument("--check", type=Path)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--only", action="append", choices=NAMES)
    options = parser.parse_args()
    try:
        if options.self_test:
            assert target("[1:Delete] (button)\n[2:View] (menuitem)") == ("2", "View")
            assert target("[1:Connect] (button)\n[2:View] (text)") is None
            for text in ("", "none 0tok | no size\n", "uia 0tok | empty\n", "Error executing tool look: error"):
                assert not readable({"tool": "look", "text": text})
            exited = subprocess.Popen([sys.executable, "-c", "raise SystemExit(259)"],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            exited.wait(timeout=5)
            assert win32process.GetExitCodeProcess(int(exited._handle)) == 259
            assert win32event.WaitForSingleObject(int(exited._handle), 0) == win32event.WAIT_OBJECT_0
            positive = [{"name": name, "calls": [
                {"tool": "look", "error": False, "text": "uia 1tok | test\n[1:Test]"}
            ]} for name in NAMES]
            assert validate(positive) == len(NAMES)
            incomplete = [{"name": name} for name in NAMES]
            stolen = [dict(row, focus_takes=1) for row in positive]
            empty = [{"name": name, "calls": [
                {"tool": "look", "error": False, "text": "none 0tok | window has no size\n"}
            ]} for name in NAMES]
            failed = [dict(row, status="failure") for row in positive]
            malformed = [dict(row, calls=[None]) for row in positive]
            for bad in (None, [], [None], [{"name": "unrequested"}], incomplete, stolen, empty, failed, malformed):
                try:
                    validate(bad)
                except ValueError:
                    continue
                raise AssertionError("malformed or empty results accepted")
            print("new application sweep self-test passed")
        elif options.check:
            rows = json.loads(options.check.read_text(encoding="utf-8"))
            print("new application sweep verification passed:", validate(rows), "applications read")
        elif options.out:
            asyncio.run(run(options.out, options.only))
        else:
            parser.error("give --out, --check or --self-test")
    except (OSError, ValueError, AssertionError) as error:
        print("FAILED:", error)
        sys.exit(1)
