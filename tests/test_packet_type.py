"""R's console ignores WM_CHAR and builds text from key messages: type_at must reach it with VK_PACKET keys. Needs R installed.
Opens its own RGui behind your windows, asks R to write a file with what it received, and closes that process."""
import glob, os, sys, tempfile, time
import win32gui, win32process
from pc_control import core

found = sorted(glob.glob(r"C:\Program Files\R\R-*\bin\x64\Rgui.exe"))
if not found:
    print("SKIP: R is not installed"); sys.exit(0)
exe, out = found[-1], os.path.join(tempfile.mkdtemp(), "r.txt")
opened = core.open_behind(f'"{exe}"', exe)
top, pid = opened["windows"][0]["hwnd"], opened["pid"]
try:
    time.sleep(2)
    kids = []
    win32gui.EnumChildWindows(top, lambda h, _: kids.append(h) if win32gui.GetClassName(h) == "Rgui Document" else None, None)
    text = "ñ é € {ok} 'x'"
    res = core.type_at(top, f'writeLines(enc2utf8("{text}"), "{out.replace(os.sep, "/")}", useBytes=TRUE)\n',
                       win32gui.ClientToScreen(kids[0], (100, 150)))
    for _ in range(40):
        if os.path.exists(out) and os.path.getsize(out):
            break
        time.sleep(0.1)
    got = open(out, encoding="utf-8").read().strip() if os.path.exists(out) else ""
    assert got == text, (res, ascii(got))
    assert res.startswith("ok"), res
    print("PASS packet typing:", res)
finally:
    os.system(f"taskkill /F /PID {pid} >nul 2>&1")
