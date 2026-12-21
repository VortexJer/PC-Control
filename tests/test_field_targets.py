"""A field the user could not type into (read-only, disabled, inside a disabled panel) is never written by message.
Own Win32 window, shown without activating and behind everything."""
import os
from pathlib import Path
import sys
import tempfile
import threading
import time

import win32api
import win32con
import win32gui

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
home = tempfile.TemporaryDirectory(prefix="pcc-readonly-")
os.environ.update(PC_CONTROL_HOME=home.name, PC_CONTROL_CURSOR="off", PC_CONTROL_MODE="auto")
from pc_control import core  # noqa: E402

FIELDS = {"normal": ("normal", "antes"), "readonly": ("readonly", "fijo"), "disabled": ("disabled", "gris"),
          "nested": ("nested", "panel")}
ready, box, clicks = threading.Event(), {}, []


def window():
    wc = win32gui.WNDCLASS(); wc.lpszClassName = "PccReadonlyFixture"; wc.hInstance = win32api.GetModuleHandle(None)
    wc.lpfnWndProc = {win32con.WM_DESTROY: lambda *a: win32gui.PostQuitMessage(0) or 0,
                      win32con.WM_COMMAND: lambda h, m, wp, lp: (clicks.append(lp) if not wp >> 16 else None) or 0}
    atom = win32gui.RegisterClass(wc)
    top = win32gui.CreateWindowEx(0x08000000, atom, "PCC readonly fixture", win32con.WS_OVERLAPPEDWINDOW, 60, 60, 420, 300, 0, 0, wc.hInstance, None)

    def edit(parent, name, y, style=0):
        return win32gui.CreateWindowEx(0x200, "Edit", FIELDS[name][1], win32con.WS_CHILD | win32con.WS_VISIBLE | style, 10, y, 250, 26, parent, 0, wc.hInstance, None)

    box.update(top=top, normal=edit(top, "normal", 10), readonly=edit(top, "readonly", 50, 0x0800),
               disabled=edit(top, "disabled", 90, win32con.WS_DISABLED))
    panel = win32gui.CreateWindowEx(0x10000, "Static", "", win32con.WS_CHILD | win32con.WS_VISIBLE | win32con.WS_DISABLED, 0, 130, 400, 60, top, 0, wc.hInstance, None)
    box["nested"] = edit(panel, "nested", 10)
    for name, y, style in (("button", 200, 0), ("checkbox", 230, 3)):        # BS_PUSHBUTTON, BS_AUTOCHECKBOX
        box[name] = win32gui.CreateWindowEx(0, "Button", name, win32con.WS_CHILD | win32con.WS_VISIBLE | style, 10, y, 120, 26, top, 0, wc.hInstance, None)
    box["lines"] = win32gui.CreateWindowEx(0x200, "Edit", "\r\n".join(f"line {i}" for i in range(40)), win32con.WS_CHILD | win32con.WS_VISIBLE | 0x0004,
                                           270, 10, 130, 70, top, 0, wc.hInstance, None)       # multiline, no scroll bar
    box["label"] = win32gui.CreateWindowEx(0, "Static", "a link", win32con.WS_CHILD | win32con.WS_VISIBLE | 0x0100, 140, 200, 100, 26, top, 0, wc.hInstance, None)
    win32gui.InitCommonControlsEx(0x100)                                                       # ICC_DATE_CLASSES
    box["date"] = win32gui.CreateWindowEx(0, "SysDateTimePick32", "", win32con.WS_CHILD | win32con.WS_VISIBLE, 270, 90, 120, 26, top, 0, wc.hInstance, None)
    box["danger"] = win32gui.CreateWindowEx(0, "Button", "Delete all", win32con.WS_CHILD | win32con.WS_VISIBLE, 270, 140, 120, 26, top, 0, wc.hInstance, None)
    win32gui.ShowWindow(top, win32con.SW_SHOWNOACTIVATE)
    win32gui.SetWindowPos(top, win32con.HWND_BOTTOM, 0, 0, 0, 0, win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE)
    ready.set()
    win32gui.PumpMessages()



def read(hwnd):
    import ctypes
    buf = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.SendMessageW(hwnd, win32con.WM_GETTEXT, 256, buf)
    return buf.value


thread = threading.Thread(target=window, daemon=True); thread.start()
assert ready.wait(5), "the fixture window did not open"
failed = []


def check(label, cond, detail=""):
    print(("OK   " if cond else "FAIL ") + label + ("" if cond else f" | {detail}"))
    if not cond:
        failed.append(label)


try:
    time.sleep(0.3)
    hwnd = str(box["top"])
    core.look(hwnd)
    items = core._state[box["top"]]["items"]
    ids = {}
    for name in FIELDS:
        for i, it in items.items():
            try:
                if it.ctrl is not None and it.ctrl.NativeWindowHandle == box[name]:
                    ids[name] = i
            except Exception:
                pass
    check("look lists the fields it should", {"normal", "readonly", "disabled"} <= set(ids), f"{ids} of {[(i, it.name) for i, it in items.items()]}")
    for name in ("readonly", "disabled", "nested"):
        if name not in ids:
            continue
        for replace in (False, True):
            said = core.type_text(hwnd, "intruso", ids[name], replace=replace)
            check(f"{name} field is left alone (replace={replace})", read(box[name]) == FIELDS[name][1] and said.startswith("did not type"), f"{said} | now: {read(box[name])}")
    for name in ("button", "checkbox"):
        found = [i for i, it in items.items() if getattr(it.ctrl, "NativeWindowHandle", None) == box[name]]
        said = core.type_text(hwnd, "intruso", found[0]) if found else "did not type: (not listed)"
        check(f"typing into a {name} says it is not a text field", said.startswith("did not type") and read(box[name]) == name, f"{said} | {read(box[name])}")
    check("a field inside a disabled panel counts as disabled", "disabled" in core._not_writable(box["top"], None, box["nested"], "edit"))
    check("an ordinary field counts as writable", core._not_writable(box["top"], None, box["normal"], "edit") == "")
    import win32process
    l, t = win32gui.GetWindowRect(box["top"])[:2]
    for name in ("readonly", "disabled", "nested"):
        r = win32gui.GetWindowRect(box[name]); pt = ((r[0] + r[2]) // 2, (r[1] + r[3]) // 2)
        for replace in (False, True):
            said = core.type_at(box["top"], "punto", pt, replace=replace)
            time.sleep(0.2)
            check(f"typing at the point of the {name} field changes nothing (replace={replace})", read(box[name]) == FIELDS[name][1], f"{said} | now: {read(box[name])}")
    said = core.type_text(hwnd, "+mas", ids["normal"])
    check("an ordinary field still takes text", read(box["normal"]) == "antes+mas" and said.startswith("ok"), f"{said} | {read(box['normal'])}")
    from pc_control import server
    # the fixture lives in a python.exe, which the policy treats as a console: only the window gate is bypassed, for this window
    server._gate = lambda *a, **k: box["top"]
    server._term = lambda *a, **k: False
    server._key_guard = server._recheck_window = lambda *a, **k: None
    win32gui.SetWindowText(box["normal"], "antes")
    for k in ("end", "backspace"):                                      # the target never had the focus
        said = server.RAW["key"](hwnd, k, str(ids["normal"]))
        time.sleep(0.2)
    check("a key with a target reaches that field", read(box["normal"]) == "ante", f"{said} | {read(box['normal'])!r}")
    said = server.RAW["key"](hwnd, "delete", str(ids["disabled"]))
    time.sleep(0.2)
    check("a key aimed at a disabled field is refused", said.startswith("did not press") and read(box["disabled"]) == "gris", f"{said} | {read(box['disabled'])!r}")
    from pc_control import actions
    core.look(hwnd)
    import uiautomation                      # as WinForms lists it: an element with its own window, aimed at by id
    core._state[box["top"]]["items"][99] = core.Item("edit", "lines", (270, 10, 400, 80), uiautomation.ControlFromHandle(box["lines"]), "uia", True)
    first = lambda: win32gui.SendMessage(box["lines"], 0x00CE, 0, 0)
    for direction, moved in (("down", lambda a, b: b > a), ("bottom", lambda a, b: b > 30), ("up", lambda a, b: b < a), ("top", lambda a, b: b == 0)):
        before = first()
        said = actions.scroll(hwnd, 99, direction)
        check(f"a multiline box without scroll bar scrolls {direction}", said.startswith("ok") and moved(before, first()), f"{said} | {before} -> {first()}")
    button = [i for i, it in core._state[box["top"]]["items"].items() if getattr(it.ctrl, "NativeWindowHandle", None) == box["button"]]
    clicks.clear()
    said = server.RAW["click"](hwnd, str(button[0])) if button else "not listed"
    time.sleep(0.5)
    check("a button that changes nothing on screen is pressed once", clicks.count(box["button"]) == 1, f"{clicks.count(box['button'])} presses | {said}")
    from types import SimpleNamespace as NS
    inside = lambda owner: core.Item("hyperlink", "a link", (0, 0, 0, 0), NS(NativeWindowHandle=0, GetParentControl=lambda: NS(NativeWindowHandle=owner)), "uia", True)
    l, t = win32gui.GetWindowRect(box["top"])[:2]
    r = win32gui.GetWindowRect(box["label"])
    with __import__("unittest.mock").mock.patch.object(core, "live_rel", return_value=(r[0] - l, r[1] - t, r[2] - l, r[3] - t)):
        check("a link inside a standard label is not pressed twice", core.heard_the_mouse(box["top"], inside(box["label"])))
        check("an element of another window drawn there may still be retried", not core.heard_the_mouse(box["top"], inside(box["normal"])))
    core.look(hwnd)
    listed = {getattr(it.ctrl, "NativeWindowHandle", None): i for i, it in core._state[box["top"]]["items"].items() if it.clickable}
    check("a multiline box gets an id", box["lines"] in listed, str(sorted(listed)))
    if box["lines"] in listed:
        said = core.type_text(hwnd, "nuevo", listed[box["lines"]], replace=True)
        check("and takes text by that id", read(box["lines"]) == "nuevo" and said.startswith("ok"), f"{said} | {read(box['lines'])[:40]!r}")
    check("a date picker gets an id", box["date"] in listed, str(sorted(listed)))
    if box["date"] in listed:
        said = core.type_text(hwnd, "2026-03-15", listed[box["date"]], replace=True)
        check("typing into a date picker says how to set it", said.startswith("did not type") and "key up/down" in said, said)
    box["list"] = None
    from types import SimpleNamespace as NS
    st = core._state[box["top"]]["items"]
    parent = NS(NativeWindowHandle=box["normal"])                            # an entry without a window of its own
    for n, chosen in ((97, True), (96, False)):
        st[n] = core.Item("listitem", f"entry {n}", (0, 0, 1, 1), NS(NativeWindowHandle=0, GetParentControl=lambda: parent, IsEnabled=True,
                          GetSelectionItemPattern=lambda chosen=chosen: NS(IsSelected=chosen), IsPassword=False, Name=f"entry {n}", AutomationId="", HelpText=""), "uia", True)
    win32gui.SetWindowText(box["normal"], "abc")
    said = core.key(hwnd, "delete", item=97)
    time.sleep(0.2)
    check("a key aimed at the selected entry reaches its list", "target control" in said and read(box["normal"]) == "bc", f"{said} | {read(box['normal'])!r}")
    said = core.key(hwnd, "delete", item=96)
    time.sleep(0.2)
    check("a key aimed at another entry is refused", said.startswith("did not press") and read(box["normal"]) == "bc", f"{said} | {read(box['normal'])!r}")
    st[94] = core.Item("listitem", "unknown", (0, 0, 1, 1), NS(NativeWindowHandle=0, GetParentControl=lambda: parent, IsEnabled=True, IsPassword=False,
                       Name="unknown", AutomationId="", HelpText=""), "uia", True)              # nothing says whether it is selected
    said = core.key(hwnd, "delete", item=94)
    time.sleep(0.2)
    check("an entry that cannot say it is selected gets no key", said.startswith("did not press") and read(box["normal"]) == "bc", f"{said} | {read(box['normal'])!r}")
    st[95] = core.Item("document", "notes", (0, 0, 1, 1), NS(NativeWindowHandle=box["lines"]), "uia", True)
    from unittest.mock import patch
    with patch.object(core, "_native", side_effect=lambda c, real=core._native: (box["lines"], "richedit50w") if c is st[95].ctrl else real(c)), \
         patch.object(core, "is_secret_field", return_value=False), patch.object(core, "type_text", return_value="DIVERTED") as divert:
        said = core.key(hwnd, "space", item=96)
        check("a key aimed elsewhere is not typed into the only RichEdit", not divert.called and said != "DIVERTED", said)
        del st[96]
    from pc_control import policy
    core.look(hwnd)
    danger = [i for i, it in core._state[box["top"]]["items"].items() if getattr(it.ctrl, "NativeWindowHandle", None) == box["danger"]]
    clicks.clear()
    for k in ("space", "enter"):
        try:
            said = server.RAW["key"](hwnd, k, str(danger[0])) if danger else "not listed"
        except policy.NeedsPermission as e:
            said = f"asked: {e}"
        time.sleep(0.3)
        check(f"{k} on a sensitive button asks first, like a click", said.startswith("asked") and not clicks, f"{said[:120]} | presses {clicks}")
    server._FAILS.clear()
    said = server.RAW["key"](hwnd, "space", str(danger[0]), True) if danger else "not listed"
    time.sleep(0.3)
    check("and presses it once the user has said yes", clicks == [box["danger"]], f"{said[:120]} | {clicks}")
finally:
    win32gui.PostMessage(box["top"], win32con.WM_CLOSE, 0, 0)
    thread.join(3)
    home.cleanup()
print("field targets verification passed" if not failed else f"FAILED {len(failed)}")
sys.exit(1 if failed else 0)
