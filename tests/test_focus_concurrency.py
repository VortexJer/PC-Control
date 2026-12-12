"""Focus lifecycle races; --excel/--calculator use fresh MCP and disposable application windows."""
import asyncio
import os
from pathlib import Path
import re
import sys
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from pc_control import focus


def guard():
    item = focus.FocusGuard.__new__(focus.FocusGuard)
    item.stop = threading.Event()
    item.lock = threading.RLock()
    item.thread = None
    item.hooks = {}
    item.arch = {}
    item.backends = {}
    item.fg0 = 10
    item.handed_back = 0
    item.user_recent = MagicMock(return_value=False)
    item.user_selected = MagicMock(return_value=False)
    item.refresh = MagicMock()
    return item


class ConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.guard = guard()
        self.user32 = MagicMock()
        self.user32.GetForegroundWindow.return_value = 0
        self.user32.IsWindow.return_value = True
        self.user32.IsWindowVisible.return_value = True
        self.user32.GetAsyncKeyState.return_value = 0
        self.active = [self.guard]
        self.enterContext(patch.object(focus.ctypes.windll, "user32", self.user32))
        self.enterContext(patch.object(focus, "_ACTIVE", self.active))
        self.sleep = self.enterContext(patch.object(focus.time, "sleep"))

    def test_closed_guard_cannot_enter_registry(self):
        self.active.clear()
        self.guard.stop.set()
        with self.assertRaisesRegex(RuntimeError, "closed"):
            self.guard.start()
        self.assertEqual(self.active, [])

    def test_start_is_idempotent(self):
        self.active.clear()
        with patch.object(focus.threading, "Thread") as thread:
            self.assertIs(self.guard.start(), self.guard)
            self.assertIs(self.guard.start(), self.guard)
            self.assertEqual(thread.call_count, 3)
        self.assertEqual(self.active, [self.guard])
        self.guard.refresh.assert_called_once()

    def test_only_newest_running_guard_restores_empty_foreground(self):
        self.assertTrue(self.guard.hand_back())
        self.user32.SetForegroundWindow.assert_called_once_with(10)
        for stopped in (False, True):
            with self.subTest(stopped=stopped):
                self.user32.SetForegroundWindow.reset_mock()
                if stopped:
                    self.guard.stop.set()
                else:
                    self.active.append(guard())
                self.assertFalse(self.guard.hand_back())
                self.user32.SetForegroundWindow.assert_not_called()

    def test_switch_keys_and_side_mouse_buttons_are_respected(self):
        for key in (0x01, 0x02, 0x04, 0x05, 0x06, 0x12, 0x5B, 0x5C):
            with self.subTest(key=key):
                self.user32.GetAsyncKeyState.side_effect = lambda vk: 0x8000 if vk == key else 0
                self.assertFalse(self.guard.hand_back())
        self.user32.SetForegroundWindow.assert_not_called()

    def test_switch_started_during_wait_is_respected(self):
        def switch(_):
            self.user32.GetAsyncKeyState.side_effect = lambda vk: 0x8000 if vk == 0x12 else 0
        self.sleep.side_effect = switch
        self.assertFalse(self.guard.hand_back())
        self.user32.SetForegroundWindow.assert_not_called()

    def test_released_input_during_wait_is_respected(self):
        self.sleep.side_effect = lambda _: setattr(self.guard.user_recent, "return_value", True)
        self.assertFalse(self.guard.hand_back())
        self.user32.SetForegroundWindow.assert_not_called()

    def test_disappearing_restore_target_is_respected(self):
        self.sleep.side_effect = lambda _: setattr(self.user32.IsWindow, "return_value", False)
        self.assertFalse(self.guard.hand_back())
        self.user32.SetForegroundWindow.assert_not_called()

    def test_new_guard_during_wait_cancels_stale_restoration(self):
        self.sleep.side_effect = lambda _: self.active.append(guard())
        self.assertFalse(self.guard.hand_back())
        self.user32.SetForegroundWindow.assert_not_called()

    def test_old_guard_does_not_overwrite_shared_native_target(self):
        self.active.append(guard())
        self.user32.GetForegroundWindow.return_value = 22
        self.user32.GetAncestor.return_value = 22
        self.guard.user_recent.return_value = True
        with patch.object(focus, "publish_restore") as publish:
            self.assertFalse(self.guard._give_back())
        publish.assert_not_called()
        self.assertEqual(self.guard.fg0, 22)

    def test_close_hands_latest_user_window_to_older_guard(self):
        newer = guard()
        newer.fg0 = 40
        newer.hand_back = MagicMock()
        self.active.append(newer)
        newer.close()
        newer.close()
        self.assertEqual(self.active, [self.guard])
        self.assertEqual(self.guard.fg0, 40)
        self.assertTrue(self.guard._may_restore())
        newer.hand_back.assert_called_once()


def live(app):
    import win32gui
    import win32process
    from input_watch import InputWatch
    from mcp_batch import run_calls
    from pc_control import core

    names = {"excel"} if app == "excel" else {"calculatorapp", "calculator"}
    before = set(core.top_windows())
    existing = [h for h in before if core.psutil_name(win32process.GetWindowThreadProcessId(h)[1]) in names]
    if existing:
        raise RuntimeError(f"{app} already has windows; do not close or reuse the user's application: {existing}")
    fg0 = win32gui.GetForegroundWindow()
    tick0 = core._input_tick()
    opened = []
    calls = [["open_app", {"command": "excel /x" if app == "excel" else "calc.exe"}]]
    if app == "excel":
        calls *= 2
    try:
        with InputWatch() as watch:
            def receive(record):
                print(record["text"][:500])
                match = re.search(r"pid (\d+) \| (\d+) ", record["text"])
                if match:
                    hwnd = int(match.group(2))
                    if hwnd not in before:
                        opened.append(hwnd)
                if record["error"]:
                    raise AssertionError(record["text"])
            results = asyncio.run(run_calls(calls, env={"PC_CONTROL_CURSOR": "off"}, on_result=receive))
            time.sleep(0.25)
            user_input = core._input_tick() != tick0
            assert fg0, "inconclusive: no user foreground window existed before the measurement"
            assert len(opened) == len(calls), "launch did not return distinct new application windows"
            assert not any("NOTE: the app took the keyboard focus" in record["text"] for record in results)
            steals = [hwnd for event, hwnd, _ in watch.events if event == 3 and hwnd in opened]
            print(f"foreground events targeting {app}: {len(steals)}; final foreground matches: "
                  f"{win32gui.GetForegroundWindow() == fg0}; user input changed: {user_input}")
            if user_input and (steals or win32gui.GetForegroundWindow() != fg0):
                raise AssertionError("inconclusive: user input coincided with a window transition")
            assert not steals, f"transient application foreground events: {steals}"
            assert win32gui.GetForegroundWindow() == fg0, "the application retained keyboard focus"
    finally:
        for hwnd in opened:
            if win32gui.IsWindow(hwnd) and hwnd not in before:
                win32gui.PostMessage(hwnd, 0x0010, 0, 0)
    print(f"{app} focus live verification passed")


if __name__ == "__main__":
    if "--excel" in sys.argv or "--calculator" in sys.argv:
        live("excel" if "--excel" in sys.argv else "calculator")
    else:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(ConcurrencyTests)
        result = unittest.TextTestRunner().run(suite)
        if result.wasSuccessful():
            print("focus concurrency unit verification passed")
        sys.exit(not result.wasSuccessful())
