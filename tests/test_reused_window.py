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
core.package_family = lambda pid: {1: "windows.immersivecontrolpanel_cw5n1h2txyewy", 2: "Microsoft.WindowsCalculator_8wekyb3d8bbwe"}.get(pid, "")
core.psutil_name = lambda pid: {3: "chrome"}.get(pid, "other")
try:
    settings = 'explorer.exe "ms-settings:sound"'
    c["the Settings window is the one asked for"] = core._is_that_app(1, settings)
    c["another Store app coming up meanwhile is not"] = not core._is_that_app(2, settings)
    c["a browser coming up meanwhile is not"] = not core._is_that_app(3, settings)
    c["a folder command claims nothing by itself"] = not core._is_that_app(3, r'explorer.exe "C:\Users"')
finally:
    core._app_pid, core.package_family, core.psutil_name = real

bad = [k for k, v in c.items() if not v]
for k, v in c.items():
    print(("OK   " if v else "FAIL ") + k)
print(f"reused window verification passed ({len(c)} checks)" if not bad else f"reused window verification FAILED ({len(bad)})")
sys.exit(1 if bad else 0)
