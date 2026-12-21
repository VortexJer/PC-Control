"""Search preserves target identity. The optional real fixture is owned and never activates."""
from contextlib import ExitStack
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pc_control import actions, core


def item(aid="", parent=None, rect=(10, 20, 110, 40), identifier=0):
    ctrl = SimpleNamespace(ControlTypeName="EditControl", Name="Shared", AutomationId=aid,
                           IsOffscreen=False, NativeWindowHandle=0)
    result = core.Item("edit", "Shared", rect, ctrl, "uia", True)
    result.id = identifier
    result.aid = aid
    result.parent = parent
    return result


class FindIdentityTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.stack.enter_context(patch.object(core, "_state", {}))
        self.stack.enter_context(patch.object(core, "find_window", return_value=1))
        self.stack.enter_context(patch.object(core, "window_pid", return_value=11))
        self.stack.enter_context(patch.object(core.win32gui, "GetWindowRect", return_value=(0, 0, 400, 300)))
        self.stack.enter_context(patch.object(core.win32gui, "GetWindowText", return_value="Current document"))
        self.stack.enter_context(patch.object(actions, "_ocr_now", side_effect=AssertionError("Unexpected OCR")))
        self.reader = self.stack.enter_context(patch.object(core, "tree"))

    def tearDown(self):
        self.stack.close()

    def test_identity_and_title(self):
        cases = [("field-a", ("pane", "A"), True), ("field-b", ("pane", "A"), False),
                 ("field-a", ("pane", "B"), False), ("", None, True)]
        for aid, parent, reuse in cases:
            for title in ("Original document", "", None):
                with self.subTest(aid=aid, parent=parent, title=title):
                    old = item("field-a", ("pane", "A"), identifier=7)
                    current = item(aid, parent)
                    previous = {"items": {7: old}, "rect": (0, 0, 400, 300), "mode": "uia"}
                    if title is not None:
                        previous["title"] = title
                    core._state[1] = previous
                    self.reader.return_value = [current]
                    actions.find("1", "Shared")
                    self.assertEqual(current.id, 7 if reuse else 8)
                    self.assertIs(core._state[1]["items"][7], current if reuse else old)
                    expected = "Current document" if title is None else title
                    self.assertEqual(core._state[1]["title"], expected)

    def test_unique_results_and_ambiguous_previous_positions(self):
        first = (10, 20, 110, 40)
        second = (10, 80, 110, 100)
        near = (11, 20, 111, 40)
        cases = [([], [first, second], [1, 2]),
                 ([first], [first, second], [7, 8]),
                 ([first, second], [first, second], [7, 8]),
                 ([first, near], [first, near], [9, 10])]
        for old_rects, current_rects, expected in cases:
            with self.subTest(old=old_rects, current=current_rects):
                known = {7 + index: item(rect=rect, identifier=7 + index)
                         for index, rect in enumerate(old_rects)}
                core._state[1] = {"items": known, "rect": (0, 0, 400, 300), "mode": "uia"}
                current = [item(rect=rect) for rect in current_rects]
                self.reader.return_value = current
                actions.find("1", "Shared")
                self.assertEqual([it.id for it in current], expected)
                self.assertEqual(len({it.id for it in current}), len(current))
                for it in current:
                    self.assertIs(core._state[1]["items"][it.id], it)


def live():
    ready = threading.Event()
    state = {}
    errors = []
    gui = core.win32gui
    con = core.win32con
    name = f"PccFindIdentity{os.getpid()}"
    instance = core.win32api.GetModuleHandle(None)

    def window():
        atom = 0
        try:
            wc = gui.WNDCLASS()
            wc.lpszClassName = name
            wc.hInstance = instance
            wc.lpfnWndProc = {con.WM_DESTROY: lambda *args: gui.PostQuitMessage(0) or 0}
            atom = gui.RegisterClass(wc)
            hwnd = gui.CreateWindowEx(0x08000000, atom, "PC-Control find identity fixture",
                                      con.WS_OVERLAPPEDWINDOW, 80, 80, 360, 200, 0, 0, instance, None)
            state["hwnd"] = hwnd
            state["buttons"] = [gui.CreateWindowEx(0, "Button", "Shared", con.WS_CHILD | con.WS_VISIBLE,
                                                  20, y, 120, 26, hwnd, identifier, instance, None)
                                for identifier, y in ((101, 20), (102, 65))]
            gui.ShowWindow(hwnd, con.SW_SHOWNOACTIVATE)
            gui.SetWindowPos(hwnd, con.HWND_BOTTOM, 0, 0, 0, 0,
                             con.SWP_NOMOVE | con.SWP_NOSIZE | con.SWP_NOACTIVATE)
            ready.set()
            gui.PumpMessages()
        except Exception as error:
            errors.append(error)
        finally:
            hwnd = state.get("hwnd", 0)
            if hwnd and gui.IsWindow(hwnd):
                gui.DestroyWindow(hwnd)
            if atom:
                gui.UnregisterClass(name, instance)
            ready.set()

    thread = threading.Thread(target=window, daemon=True)
    thread.start()
    try:
        assert ready.wait(5) and not errors, errors or "Fixture did not start"
        hwnd = state["hwnd"]
        assert core.window_pid(hwnd) == os.getpid(), "Not our fixture"
        assert gui.GetWindowLong(hwnd, con.GWL_EXSTYLE) & 0x08000000
        before = (gui.GetWindowRect(hwnd), gui.GetWindowPlacement(hwnd))
        with patch.object(gui, "SetForegroundWindow", side_effect=AssertionError("Unexpected focus")), \
             patch.object(core, "grab", side_effect=AssertionError("Unexpected screenshot")):
            actions.find(str(hwnd), "Shared")
            found = list(core._state[hwnd]["items"].values())
            assert len(found) == 2 and len({it.id for it in found}) == 2, "Search IDs collided"
            first_ids = {it.ctrl.NativeWindowHandle: it.id for it in found}
            assert set(first_ids) == set(state["buttons"]), "Wrong native targets"
            actions.find(str(hwnd), "Shared")
            found = list(core._state[hwnd]["items"].values())
            assert {it.ctrl.NativeWindowHandle: it.id for it in found} == first_ids, "Stable IDs changed"
            original = found[0]
            stale = core.Item(original.kind, original.name, original.rect, original.ctrl, "uia", True)
            stale.id = original.id
            stale.aid = (original.aid or "fixture") + "-previous"
            stale.parent = ("pane", "Previous panel")
            core._state[hwnd]["items"][stale.id] = stale
            core._state[hwnd]["title"] = "Previous document context"
            actions.find(str(hwnd), "Shared")
            cached = core._state[hwnd]
            assert cached["items"][stale.id] is stale, "Old ID was silently retargeted"
            replacements = [it for it in cached["items"].values() if it is not stale
                            and it.ctrl.NativeWindowHandle == original.ctrl.NativeWindowHandle]
            assert len(replacements) == 1 and replacements[0].id != stale.id
            assert cached["title"] == "Previous document context", "Document context was lost"
            if original.aid:
                assert core.identity_problem(stale) is not None, "Changed button id was accepted"
        assert (gui.GetWindowRect(hwnd), gui.GetWindowPlacement(hwnd)) == before
    finally:
        hwnd = state.get("hwnd", 0)
        if hwnd and gui.IsWindow(hwnd) and core.window_pid(hwnd) == os.getpid():
            gui.PostMessage(hwnd, con.WM_CLOSE, 0, 0)
        thread.join(3)
        core._state.pop(hwnd, None)
        assert not thread.is_alive(), "Owned fixture did not close"
        assert not errors, errors
    print("native find identity verification passed")


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--unit"]):
        raise SystemExit("Usage: test_find_identity.py [--unit]")
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(FindIdentityTests)
    result = unittest.TextTestRunner(verbosity=0).run(suite)
    if not result.wasSuccessful():
        raise SystemExit(1)
    if "--unit" not in sys.argv:
        live()
