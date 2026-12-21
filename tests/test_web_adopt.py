"""A Chrome window is handed to the extension only when it cannot be anything else: its title is that of an ACTIVE tab of this
client and no other browser window carries it. No browser is used: the Windows calls and the extension are replaced."""
from unittest.mock import patch

from pc_control import core, web

TITLE = "Ada Lovelace - Wiki"


def adopts(tabs, windows):
    web._SEEN[1] = {}
    args = {"window": "x"}
    with patch.object(web, "available", return_value=True), patch.object(web, "call", return_value=tabs), \
            patch.object(core, "find_window", return_value=7), patch.object(web, "_browser_windows", return_value=list(windows)), \
            patch.object(web.win32gui, "GetClassName", return_value="Chrome_WidgetWin_1"), \
            patch.object(web.win32gui, "GetWindowText", side_effect=windows.get):
        try:
            return web.handles("look", args) and args["window"]
        finally:
            web._SEEN.clear()


mine = f"55 {TITLE} · es.wikipedia.org/x [active]\n56 Otra · a.com/"
chrome = f"{TITLE} - Google Chrome"
assert adopts(mine, {7: chrome, 8: "Otra cosa - Google Chrome"}) == "tab:55"
assert adopts(mine.replace(" [active]", ""), {7: chrome}) is False, "a background tab proves nothing about the window"
assert adopts(mine, {7: chrome, 9: chrome}) is False, "two windows with that title: the normal route"
assert adopts(mine, {7: "Banco del usuario - Google Chrome"}) is False
assert adopts(mine, {7: f"{TITLE} - Editor"}) is False, "another app with the same words"
print("PASS web adopt")
