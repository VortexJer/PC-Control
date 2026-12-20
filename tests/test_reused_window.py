"""open_app gives back the focus of a window that already existed only if it is of the app that was asked for. No window is opened."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pc_control import core

c = {}
FOTOS = 'explorer.exe "shell:AppsFolder\\Microsoft.OneDrive.Photos_8wekyb3d8bbwe!OneDrive.App"'
c["a Store app by its AUMID"] = core._asked_app(FOTOS)[0] == "microsoft.onedrive.photos_8wekyb3d8bbwe"
c["ms-settings: is the Settings package"] = core._asked_app('explorer.exe "ms-settings:about"')[0].startswith("windows.immersivecontrolpanel")
c["a drive letter is not a protocol"] = core._asked_app(r'explorer.exe "C:\Users"') == ("", "")

real = (core._app_pid, core.package_family, core.psutil_name)
core._app_pid = lambda h: h
real_gui = core.win32gui
core.win32gui = type("Gui", (), {"GetClassName": staticmethod(lambda h: "Window")})
core.package_family = lambda pid: {1: "windows.immersivecontrolpanel_cw5n1h2txyewy", 2: "Microsoft.WindowsCalculator_8wekyb3d8bbwe"}.get(pid, "")
core.psutil_name = lambda pid: {3: "chrome"}.get(pid, "other")
try:
    settings = 'explorer.exe "ms-settings:sound"'
    c["the Settings window is the one asked for"] = core._is_that_app(1, settings)
    c["another Store app coming up meanwhile is not"] = not core._is_that_app(2, settings)
    c["a browser coming up meanwhile is not"] = not core._is_that_app(3, settings)
    c["a folder command claims nothing by itself"] = not core._is_that_app(3, r'explorer.exe "C:\Users"')
    c["another program's new window is not taken for the Store app asked for"] = not core._may_be_asked(3, settings)
    c["when what was asked cannot be told, a new window still counts"] = core._may_be_asked(3, r'explorer.exe "C:\\Users"')

    looked = core._open_window_of, core._all_windows
    core._open_window_of, core._all_windows = lambda before, command: 0, lambda: set()
    photos = r'explorer.exe "shell:AppsFolder\\Some.Photos_x!App"'
    for command in (photos, r"explorer.exe ms-settings:about", photos.replace(chr(34), '') + r' C:\a.png', photos + r' C:\\a.png'):
        core._remember_single_instance(command)
    c["only a bare Store app launch is remembered as single-instance"] = core.SINGLE_INSTANCE == {photos}
    c["a remembered app that is closed is launched again"] = core._already_open(photos) is None
    core.SINGLE_INSTANCE.clear()
    core._open_window_of, core._all_windows = looked

    from pc_control import apps
    got = apps.resolve(r'"C:\\Windows\\"')
    c["a folder path is opened in Explorer"] = got[0].startswith('explorer.exe "') and got[0].endswith('Windows"') and got[2] == "explorer"

    import tempfile
    doc = tempfile.NamedTemporaryFile(suffix=".txt", delete=False).name
    got = apps.resolve(f'"{doc}"')
    c["a document is opened with its program"] = got[1] == "opened with its program" and doc in got[0] and got[2] != "explorer"
    c["a script is not handed to its program"] = apps.resolve(r'"C:\\Windows\\System32\\slmgr.vbs"')[1] == "as written"

    # the user's own Explorer window coming up during a shell launch is not the app's, although the launcher IS explorer.exe
    win, proc = core.win32gui, core.win32process

    class Gui:
        GetForegroundWindow = staticmethod(lambda: 9)

    class Proc:
        GetWindowThreadProcessId = staticmethod(lambda h: (1, 9))

    class Guard:
        targets = {}
        user_recent = staticmethod(lambda *a: False)

    core.win32gui, core.win32process = Gui, Proc
    core.psutil_name = lambda pid: "explorer"
    try:
        c["the user's Explorer window is never claimed by a shell launch"] = core._reused_window(
            Guard(), {9}, 1, "explorer", set(), True, settings) == 0 and not Guard.targets
    finally:
        core.win32gui, core.win32process = win, proc
finally:
    core._app_pid, core.package_family, core.psutil_name = real
    core.win32gui = real_gui

bad = [k for k, v in c.items() if not v]
for k, v in c.items():
    print(("OK   " if v else "FAIL ") + k)
print(f"reused window verification passed ({len(c)} checks)" if not bad else f"reused window verification FAILED ({len(bad)})")
sys.exit(1 if bad else 0)
