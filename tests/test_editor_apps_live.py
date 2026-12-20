"""Probe an installed editor through fresh MCP, using only an isolated temporary document/profile."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.stdout.reconfigure(encoding="utf-8")
import win32gui
import win32process
import win32api
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image
from input_watch import InputWatch
from pc_control import core, focus, msaa


async def probe(app, program, inspect_only, target_point=None, batch_uncertain=False, expect_refusal=False):
    named, threads = focus.snapshot(program.stem)
    if named:
        raise RuntimeError(f"{app} already runs: {sorted(named)}; existing application was not touched")
    before_pids = set(threads)
    before_windows = set(core.top_windows())
    owned_pids = set()
    fg0 = win32gui.GetForegroundWindow()
    cursor0 = win32api.GetCursorPos()
    input0 = core._input_tick()
    with tempfile.TemporaryDirectory(prefix=f"pcc-{app}-") as tmp:
        base = Path(tmp)
        document = base / ("pcc-probe.tex" if app == "texworks" else "pcc-probe.txt")
        document.write_text("PCC-SEED-ROUND2\n", encoding="utf-8")
        env = {**os.environ, "PC_CONTROL_HOME": str(base / "home"), "PC_CONTROL_MODE": "bypass",
               "PC_CONTROL_CURSOR": "off", "PYTHONUTF8": "1"}
        args = [str(program)]
        if app == "vscode":
            settings = base / "profile" / "User" / "settings.json"
            settings.parent.mkdir(parents=True)
            settings.write_text(json.dumps({"editor.accessibilitySupport": "on", "window.restoreWindows": "none",
                                             "workbench.startupEditor": "none", "telemetry.telemetryLevel": "off",
                                             "update.mode": "none", "extensions.autoUpdate": False,
                                             "security.workspace.trust.enabled": False,
                                             "chat.disableAIFeatures": True}), encoding="utf-8")
            args += ["--new-window", "--disable-extensions", "--user-data-dir", str(base / "profile"),
                     "--extensions-dir", str(base / "extensions"), str(document)]
            if batch_uncertain:
                args += ["--disable-features=UiaProvider,CalculateNativeWinOcclusion"]
        elif app == "pycharm":
            properties = base / "pycharm.properties"
            properties.write_text("\n".join(f"idea.{key}.path={base.as_posix()}/{key}"
                                            for key in ("config", "system", "plugins", "log")), encoding="utf-8")
            env["PYCHARM_PROPERTIES"] = str(properties)
            args += ["nosplash", "dontReopenProjects", "disableNonBundledPlugins", str(document)]
        elif app == "r":
            env["R_USER"] = str(base)
            args += ["--vanilla", "--sdi", "--no-save", "--no-restore"]
        else:
            args += [str(document)]
        params = StdioServerParameters(command=sys.executable, args=["-m", "pc_control.server"],
                                       cwd=str(ROOT), env=env)
        try:
            with InputWatch() as watch:
                async with stdio_client(params) as (reader, writer):
                    async with ClientSession(reader, writer) as session:
                        await session.initialize()

                        async def call(tool, **arguments):
                            result = await asyncio.wait_for(session.call_tool(tool, arguments), 60)
                            text = "\n".join(item.text for item in result.content if getattr(item, "type", "") == "text")
                            if getattr(result, "isError", False):
                                raise AssertionError(text)
                            return text

                        opened = await call("open_app", command=subprocess.list2cmdline(args), behind=True)
                        print("OPEN", opened[:450])
                        launch = re.search(r"pid (\d+)", opened)
                        if launch and int(launch.group(1)) not in before_pids:
                            owned_pids.add(int(launch.group(1)))
                        match = re.search(r"pid (\d+) \| (\d+) ", opened)
                        if not match:
                            raise AssertionError("the launcher did not identify a window")
                        pid, hwnd = map(int, match.groups())
                        actual_pid = win32process.GetWindowThreadProcessId(hwnd)[1]
                        owned_pids.update({pid, actual_pid} - before_pids)
                        if hwnd in before_windows or actual_pid in before_pids:
                            raise AssertionError("the app reused an existing process/window; no typing attempted")
                        deadline = time.monotonic() + 12
                        while app in ("vscode", "texworks") and document.name not in win32gui.GetWindowText(hwnd):
                            if time.monotonic() >= deadline:
                                break
                            await asyncio.sleep(0.25)
                        if batch_uncertain:
                            await asyncio.sleep(2)
                        looked = await call("look", window=str(hwnd))
                        if app == "r":
                            ready = await call("look", window=str(hwnd), find="R version", wait=8)
                            if "NOT found" in ready:
                                raise AssertionError("the disposable R console did not finish starting")
                        if app == "pycharm" and "Import Settings" in looked and "Skip Import" in looked:
                            print("BOOTSTRAP", await call("click", window=str(hwnd), target="Skip Import"))
                            await asyncio.sleep(1)
                            deadline = time.monotonic() + 8
                            current = []
                            while not current and time.monotonic() < deadline:
                                children, _ = focus.snapshot("", tuple(owned_pids))
                                current = [window for window in core.top_windows() if core.app_window(window)
                                           and win32process.GetWindowThreadProcessId(window)[1] in owned_pids | children]
                                if not current:
                                    await asyncio.sleep(0.25)
                            intended = [window for window in current if document.name in win32gui.GetWindowText(window)]
                            if len(intended) == 1:
                                hwnd = intended[0]
                            elif len(current) == 1:
                                hwnd = current[0]
                            elif inspect_only:
                                print("pycharm startup blocked after isolated setup; no editor action verified")
                                return
                            else:
                                raise AssertionError(f"new Java dialog is ambiguous; no typing attempted: {current}")
                            looked = await call("look", window=str(hwnd))
                        found = await call("look", window=str(hwnd),
                                           find="PCC-SEED-ROUND2|editor|text|content|TWApp.TeXDocumentWindow.ce|R Console|"
                                                + document.name)
                        candidates = list(dict.fromkeys(re.findall(
                            r"^\[?(\d+):\s*(.*?)\]?\s+\((edit|document|combobox)(?:, [^)]*)?\)$",
                            found, re.MULTILINE)))
                        print("NATIVE CLASS", win32gui.GetClassName(hwnd))
                        children = []
                        win32gui.EnumChildWindows(hwnd, lambda child, _: children.append(
                            (child, win32gui.GetClassName(child), win32gui.GetWindowText(child)[:60])), None)
                        print("NATIVE CHILDREN", children[:15])
                        print("LOOK", looked[:1600])
                        print("FIND", found[:1200])
                        print("DOCUMENT CANDIDATES", candidates)
                        read = await call("read", window=str(hwnd), length=3000)
                        print("READ", read[:650])
                        image = core.grab(hwnd, win32gui.GetWindowRect(hwnd))
                        if image is not None:
                            capture = Image.fromarray(image[:, :, ::-1])
                            capture.thumbnail((900, 600))
                            path = Path(tempfile.gettempdir()) / f"pcc-editor-{app}.png"
                            capture.save(path)
                            print("CAPTURE", path)
                        if inspect_only:
                            assert win32gui.GetForegroundWindow() == fg0, "inspection changed the foreground"
                            assert not any(event == 3 and window == hwnd for event, window, _ in watch.events)
                            print(f"{app} inspection complete; no write attempted")
                            return
                        if app != "r" and document.name not in win32gui.GetWindowText(hwnd):
                            raise AssertionError("the intended disposable document is not the active document; no typing attempted")
                        if batch_uncertain:
                            fields = [(key, name) for key, name, kind in candidates if kind == "edit"
                                      and "PCC-SEED-ROUND2" in name
                                      and not re.search(r"search|find|buscar|chat|terminal", name, re.I)]
                            if len(fields) != 1:
                                raise AssertionError(f"no unique disposable editor for the uncertain-write probe: {fields}")
                            marker = "PCC-SEED-ROUND2"
                            result = await call("steps", window=str(hwnd), todo=[
                                {"do": "type", "target": fields[0][0], "text": marker},
                                {"do": "key", "name": "enter"},
                            ])
                            print("BATCH", result)
                            assert "typing UNCONFIRMED" in result and "STOPPED" in result
                            assert "2. key" not in result, "the batch continued after an unconfirmed write"
                            after = await call("read", window=str(hwnd), target=fields[0][0], length=12000)
                            assert after.split("\n", 1)[-1].strip() == marker, "the no-effect provider changed the field"
                            assert document.read_text(encoding="utf-8") == "PCC-SEED-ROUND2\n"
                            assert not any(event == 3 and window == hwnd for event, window, _ in watch.events)
                            print("uncertain write live batch verification passed")
                            return
                        choices = [(key, name) for key, name, kind in candidates if kind in ("edit", "document")
                                   and not re.search(r"search|find|buscar|chat|terminal", name, re.I)]
                        if expect_refusal:
                            if app == "r" and not choices:
                                console = re.findall(r"\[(\d+):R Console\]", found)
                                choices = [(console[0], "R Console")] if len(console) == 1 else []
                            if len(choices) != 1:
                                raise AssertionError(f"refusal probe needs one disposable accessible target: {choices}")
                            read_target = {} if app == "r" else {"target": choices[0][0]}
                            before = await call("read", window=str(hwnd), length=12000, **read_target)
                            result = await call("steps", window=str(hwnd), todo=[
                                {"do": "type", "target": choices[0][0], "text": "PCC-WRITTEN-ROUND3"},
                                {"do": "key", "name": "enter"},
                            ])
                            print("REFUSAL", result[:900])
                            assert "STOPPED" in result and "2. key" not in result, result
                            assert not result.startswith("ok"), result
                            after = await call("read", window=str(hwnd), length=12000, **read_target)
                            before_body = before.split("\n", 1)[-1]
                            after_body = after.split("\n", 1)[-1]
                            if app == "vscode":
                                # The document root also includes asynchronous status-bar counters, not just editor content.
                                seed_lines = lambda body: [line for line in body.splitlines() if "PCC-SEED-ROUND2" in line]
                                assert seed_lines(before_body) == seed_lines(after_body) == ["PCC-SEED-ROUND2"]
                                assert "PCC-WRITTEN" not in after_body, "the refused marker reached the document"
                            else:
                                assert before_body == after_body, "refused document readback differs"
                            assert document.read_text(encoding="utf-8") == "PCC-SEED-ROUND2\n"
                            foreground = win32gui.GetForegroundWindow()
                            observed = [(window, stamp) for event, window, stamp in watch.events if event == 3]
                            assert foreground == fg0 or core._input_tick() != input0, (
                                "foreground changed without new user input", fg0, foreground, observed)
                            assert not any(window == hwnd for window, _ in observed), (
                                "the disposable editor transiently took the foreground", hwnd, observed)
                            if core._input_tick() == input0:
                                assert win32api.GetCursorPos() == cursor0, "the probe moved the physical mouse"
                            print(f"{app} refusal live verification passed")
                            return
                        point_target = False
                        if len(choices) == 1 and not target_point:
                            target = choices[0][0]
                        elif (not choices or target_point) and image is not None:
                            documents = [(kind, control.Name or "", depth) for control, kind, depth in core.walk_visible(hwnd)
                                         if kind in ("DocumentControl", "EditControl", "CustomControl")]
                            print("DOCUMENT CONTROLS", documents[:25])
                            image_reply = await call("look", window=str(hwnd), mode="image")
                            size = re.search(r"image (\d+)x(\d+)", image_reply)
                            if not size:
                                raise AssertionError("the image dimensions were not reported")
                            if target_point:
                                x, y = map(int, target_point.split(","))
                            else:
                                labels = await asyncio.to_thread(core.ocr_items, image)
                                seed = [item for item in labels if "pccseedround2" in re.sub(r"\W", "", item.name).lower()]
                                if len(seed) != 1:
                                    raise AssertionError("no unique visible seed text to target")
                                rect = seed[0].rect
                                x, y = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
                            left, top = win32gui.GetWindowRect(hwnd)[:2]
                            point = (left + x, top + y)
                            native = core._top_child_at(hwnd, *point)
                            accessible = msaa._at_point(hwnd, point, native)
                            if accessible is None:
                                raise AssertionError("no window-scoped editable MSAA target; no keyboard fallback attempted")
                            obj, child = accessible
                            state = obj.accState[child]
                            if state & (0x01 | 0x40 | 0x8000 | 0x10000 | 0x20000000):
                                raise AssertionError("the scoped MSAA text is not writable; no keyboard fallback attempted")
                            if "PCC-SEED-ROUND2" not in (obj.accValue[child] or ""):
                                raise AssertionError("the scoped accessible value is not the disposable document")
                            target = f"{round(x * int(size.group(1)) / image.shape[1])}," \
                                     f"{round(y * int(size.group(2)) / image.shape[0])}"
                            point_target = True
                        else:
                            raise AssertionError(f"no unique document input target: {choices}")
                        marker = "cat('PCC-ROUND2-R=',40+2,'\\n')\n" if app == "r" else "PCC-WRITTEN-ROUND2"
                        result = await call("type", window=str(hwnd), target=target, text=marker)
                        print("TYPE", result[:600])
                        after = await call("read", window=str(hwnd), length=12000)
                        expected = "PCC-ROUND2-R= 42" if app == "r" else marker
                        if expected not in after:
                            raise AssertionError("independent document readback did not contain the expected text")
                        if not result.startswith("ok"):
                            raise AssertionError(result)
                        if point_target:
                            assert "MSAA" in result, "the point route did not use the verified accessible setter"
                        if app != "r":
                            save_buttons = [(control.Name, control.IsEnabled, control.AcceleratorKey)
                                            for control, kind, _ in core.walk_visible(hwnd)
                                            if kind == "ButtonControl" and control.Name in ("Save", "Guardar")]
                            print("SAVE CONTROLS", save_buttons)
                            if len(save_buttons) == 1:
                                saved = await call("click", window=str(hwnd), target=save_buttons[0][0])
                            else:
                                saved = await call("key", window=str(hwnd), name="ctrl+s")
                            print("SAVE", saved[:300])
                            deadline = time.monotonic() + 2
                            while marker not in document.read_text(encoding="utf-8") and time.monotonic() < deadline:
                                await asyncio.sleep(0.1)
                            assert marker in document.read_text(encoding="utf-8"), "the saved document did not confirm the editor model"
                        assert win32gui.GetForegroundWindow() == fg0, "the application retained keyboard focus"
                        assert not any(event == 3 and window == hwnd for event, window, _ in watch.events)
                        if core._input_tick() == input0:
                            assert win32api.GetCursorPos() == cursor0, "the probe moved the physical mouse"
                        print(f"{app} editor live verification passed")
        finally:
            children, _ = focus.snapshot("", tuple(owned_pids)) if owned_pids else (set(), {})
            for pid in (children | owned_pids) - before_pids - {os.getpid()}:
                try:
                    os.kill(pid, 9)
                except OSError:
                    pass
            time.sleep(0.25)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", choices=("vscode", "pycharm", "texworks", "r"), required=True)
    parser.add_argument("--program", type=Path, required=True)
    parser.add_argument("--inspect", action="store_true")
    parser.add_argument("--point", help="Native image point picked from an inspected disposable document; never selects a backend")
    parser.add_argument("--batch-uncertain", action="store_true")
    parser.add_argument("--expect-refusal", action="store_true")
    arguments = parser.parse_args()
    if not arguments.program.is_file():
        parser.error("--program must be an existing executable")
    if arguments.batch_uncertain and arguments.app != "vscode":
        parser.error("--batch-uncertain requires --app vscode")
    asyncio.run(probe(arguments.app, arguments.program, arguments.inspect, arguments.point,
                      arguments.batch_uncertain, arguments.expect_refusal))
