"""WinUI 3 apps (Paint, Notepad, Explorer's toolbar): their content hangs from an input window that is never "visible", and one control
is published as several nested elements. No window is opened: the two rules are checked on their own."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pc_control import core

c = {}


class Ctl:
    def __init__(self, h):
        self.NativeWindowHandle = h


class Win:
    """A fake window tree: handle -> (class, visible, parent)."""
    def __init__(self, tree):
        self.tree = tree
    def IsWindowVisible(self, h):
        return self.tree[h][1]
    def GetClassName(self, h):
        return self.tree[h][0]
    def GetParent(self, h):
        return self.tree[h][2]


real = core.win32gui
core.win32gui = Win({1: ("Island", 1, 0), 2: ("InputSiteWindowClass", 0, 1), 3: ("Island", 0, 0), 4: ("InputSiteWindowClass", 0, 3),
                     5: ("Chrome_RenderWidgetHostHWND", 0, 1)})
try:
    c["no native window of its own"] = core._native_host(Ctl(0)) == 0
    c["a visible host is itself"] = core._native_host(Ctl(1)) == 1
    c["the input window of a visible island is read, as the island"] = core._native_host(Ctl(2)) == 1
    c["the input window of a hidden island (another tab) stays hidden"] = core._native_host(Ctl(4)) == -1
    c["any other hidden view stays hidden"] = core._native_host(Ctl(5)) == -1
finally:
    core.win32gui = real


def items(*specs):
    return [core.Item(kind, name, rect) for kind, name, rect in specs]


def left(specs):
    return [(i.kind, i.name, i.rect) for i in core.once(items(*specs))]


R, R2 = (0, 0, 10, 10), (0, 20, 10, 30)
c["menu entry > button > label becomes the menu entry"] = left([("menuitem", "File", R), ("button", "File", R), ("text", "File", R)]) == [("menuitem", "File", R)]
c["a box inside the same box is listed once"] = len(left([("edit", "Search", R), ("edit", "Search", R), ("text", "Search", R)])) == 1
c["a field inside a combo box is kept (it is what gets typed into)"] = len(left([("combobox", "Zoom", R), ("edit", "Zoom", R)])) == 2
c["a button inside a list row is kept (it may be the only one that presses)"] = len(left([("listitem", "Play", R), ("button", "Play", R)])) == 2
c["out-of-view rows without a place are all kept"] = len(left([("button", "Delete", (0, 0, 0, 0))] * 3)) == 3
c["same name somewhere else is another control"] = len(left([("button", "More", R), ("button", "More", R2)])) == 2

bad = [k for k, v in c.items() if not v]
for k, v in c.items():
    print(("OK   " if v else "FAIL ") + k)
print(f"winui verification passed ({len(c)} checks)" if not bad else f"winui verification FAILED ({len(bad)})")
sys.exit(1 if bad else 0)
