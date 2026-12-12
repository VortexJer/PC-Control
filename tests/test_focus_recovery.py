"""Scoped recovery and z-order regressions. --live uses only disposable Win32 windows."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from pc_control import focus


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.guard = focus.FocusGuard.__new__(focus.FocusGuard)
        self.guard.pids = {30}
        self.guard.targets = {}
        self.guard._scope_probe = None
        self.guard.stop = threading.Event()
        self.guard.fg0 = 10
        self.guard.windows0 = {20}
        self.guard.above0 = {20: 40}
        self.guard._tried = {}
        self.guard.user_recent = MagicMock(return_value=False)
        self.guard._user_switched = MagicMock(return_value=False)
        self.guard._give_back_attached = MagicMock(return_value=True)
        self.user32 = MagicMock()
        self.user32.GetForegroundWindow.return_value = 20
        self.user32.GetAncestor.return_value = 20
        self.user32.GetWindowLongW.return_value = 0

    def test_recovery_scope(self):
        cases = [
            (30, {}, set(), True),
            (31, {}, {31}, True),
            (90, {20: (7, 90)}, set(), True),
            (90, {20: (7, 91)}, set(), False),
            (90, {}, set(), False),
        ]
        for pid, targets, descendants, expected in cases:
            with self.subTest(pid=pid, targets=targets, expected=expected):
                self.guard.targets = targets
                self.guard._scope_probe = None
                self.guard._tried.clear()
                self.guard._give_back_attached.reset_mock()
                with patch.object(focus.ctypes.windll, "user32", self.user32), \
                     patch("win32process.GetWindowThreadProcessId", return_value=(7, pid)), \
                     patch.object(focus, "snapshot", return_value=(descendants, {})), \
                     patch.object(focus, "_ACTIVE", []):
                    self.assertEqual(self.guard._give_back(), expected)
                self.assertEqual(self.guard._give_back_attached.called, expected)
                if not expected:
                    self.assertEqual(self.guard._tried, {})

    def test_missing_window_is_not_reclaimed(self):
        with patch("win32process.GetWindowThreadProcessId", side_effect=RuntimeError("window closed")):
            self.assertFalse(self.guard._owns_foreground(20))

    def test_unknown_scope_is_cached_but_explicit_registration_wins(self):
        with patch("win32process.GetWindowThreadProcessId", return_value=(7, 90)), \
             patch.object(focus, "snapshot", return_value=(set(), {})) as snapshot:
            self.assertFalse(self.guard._owns_foreground(20))
            self.assertFalse(self.guard._owns_foreground(20))
            snapshot.assert_called_once_with("", (30,))
            self.guard.targets[20] = (7, 90)
            self.assertTrue(self.guard._owns_foreground(20))

    def test_user_choice_and_newer_guard_take_precedence(self):
        for user_choice, active in ((True, []), (False, [object()])):
            with self.subTest(user_choice=user_choice):
                self.guard.user_recent.return_value = user_choice
                with patch.object(focus.ctypes.windll, "user32", self.user32), \
                     patch.object(focus, "publish_restore"), patch.object(focus, "_ACTIVE", active):
                    self.assertFalse(self.guard._give_back())
                self.guard._give_back_attached.assert_not_called()

    def test_identified_frame_is_registered_even_without_compatible_guard(self):
        with patch("win32process.GetWindowThreadProcessId", return_value=(7, 90)), \
             patch.object(focus, "process_arch", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "cannot install"):
                self.guard.verify_window(20)
        self.assertEqual(self.guard.targets, {20: (7, 90)})

    def test_tuck_handles_anchors_without_promoting_or_activating(self):
        cases = [(40, 0, True, 40), (40, 8, True, 0), (40, 0, False, 1), (0, 8, True, 0)]
        self.user32.GetForegroundWindow.return_value = 10
        with patch.object(focus.ctypes.windll, "user32", self.user32):
            for above, style, valid, expected in cases:
                with self.subTest(above=above, style=style, valid=valid):
                    self.guard.above0[20] = above
                    self.user32.GetWindowLongW.return_value = style
                    self.user32.IsWindow.return_value = valid
                    self.guard.tuck(20)
                    args = self.user32.SetWindowPos.call_args.args
                    self.assertEqual(args[1], expected)
                    self.assertEqual(args[-1] & (0x0010 | 0x0200), 0x0010 | 0x0200)
            self.guard.tuck(21)
            self.assertEqual(self.user32.SetWindowPos.call_args.args[1], 1)

    def test_tuck_yields_to_new_foreground(self):
        with patch.object(focus.ctypes.windll, "user32", self.user32):
            self.guard.tuck(20)
        self.user32.SetWindowPos.assert_not_called()


class LiveRecoveryTests(unittest.TestCase):
    def test_topmost_anchor_owner_and_foreground(self):
        import win32con as C
        import win32gui as G
        from input_watch import InputWatch
        from pc_control import core
        from PIL import Image

        windows = []
        fg0 = G.GetForegroundWindow()
        flags = C.SWP_NOSIZE | C.SWP_NOMOVE | C.SWP_NOACTIVATE | C.SWP_NOOWNERZORDER

        def create(title, x, owner=0):
            hwnd = G.CreateWindowEx(0x08000000, "STATIC", title, C.WS_OVERLAPPEDWINDOW,
                                    x, 80, 440, 150, owner, 0, 0, None)
            windows.append(hwnd)
            G.ShowWindow(hwnd, C.SW_SHOWNOACTIVATE)
            return hwnd

        child = None
        with tempfile.TemporaryDirectory(prefix="pc-control-scope-") as tmp, InputWatch() as watch:
            try:
                anchor = create("PC-Control test: topmost anchor (temporary)", 60)
                target = create("PC-Control test: normal window must stay normal", 520)
                owner = create("PC-Control test: owner stays behind", 60)
                owned = create("PC-Control test: owned window", 520, owner)
                import win32process
                scope = focus.FocusGuard.__new__(focus.FocusGuard)
                scope.pids = set()
                scope.targets = {target: tuple(win32process.GetWindowThreadProcessId(target))}
                scope._scope_probe = None
                self.assertTrue(scope._owns_foreground(target))
                self.assertFalse(scope._owns_foreground(anchor))
                self.assertFalse(scope._owns_foreground(0))
                log = Path(tmp) / "child.jsonl"
                child = subprocess.Popen([sys.executable, str(ROOT / "tests" / "input_probe_app.py"),
                                          "PC-Control child scope probe", str(log), "60", "300", "440", "150"],
                                         creationflags=0x08000000)
                child_window = None
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if log.exists():
                        for line in log.read_text(encoding="utf-8").splitlines():
                            if '"ready"' in line:
                                child_window = json.loads(line)["hwnd"]
                    if child_window:
                        break
                    time.sleep(0.01)
                self.assertIsNotNone(child_window, "child process did not create its probe window")
                windows.append(child_window)
                scope.pids = {os.getpid()}
                self.assertTrue(scope._owns_foreground(child_window), "real child process must belong to the target")
                G.SetWindowPos(anchor, C.HWND_TOPMOST, 0, 0, 0, 0, flags)
                self.assertTrue(G.GetWindowLong(anchor, -20) & C.WS_EX_TOPMOST)
                self.assertFalse(G.GetWindowLong(target, -20) & C.WS_EX_TOPMOST)
                G.SetWindowPos(target, anchor, 0, 0, 0, 0, flags)
                self.assertTrue(G.GetWindowLong(target, -20) & C.WS_EX_TOPMOST,
                                "positive control: inserting after a topmost anchor must reproduce the old bug")
                G.SetWindowPos(target, C.HWND_NOTOPMOST, 0, 0, 0, 0, flags)
                guard = focus.FocusGuard.__new__(focus.FocusGuard)
                guard.windows0 = {target, owned}
                guard.above0 = {target: anchor, owned: 0}
                guard.fg0 = fg0
                guard.tuck(target)
                self.assertFalse(G.GetWindowLong(target, -20) & C.WS_EX_TOPMOST)
                G.SetWindowPos(owner, C.HWND_BOTTOM, 0, 0, 0, 0, flags)
                below_owner = G.GetWindow(owner, C.GW_HWNDNEXT)
                guard.tuck(owned)
                self.assertEqual(G.GetWindow(owner, C.GW_HWNDNEXT), below_owner)
                image = core.grab(target, G.GetWindowRect(target))
                self.assertIsNotNone(image)
                capture = Path(tempfile.gettempdir()) / "pc-control-focus-recovery.png"
                Image.fromarray(image[:, :, ::-1]).save(capture)
                print(f"Visual capture: {capture}")
                time.sleep(0.1)
                self.assertEqual(G.GetForegroundWindow(), fg0)
                self.assertFalse(any(hwnd in windows for _, hwnd, _ in watch.events))
            finally:
                if child is not None:
                    child.terminate()
                    child.wait(timeout=3)
                for hwnd in reversed(windows):
                    if G.IsWindow(hwnd):
                        G.DestroyWindow(hwnd)


if __name__ == "__main__":
    live = "--live" in sys.argv
    case = LiveRecoveryTests if live else RecoveryTests
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(case)
    result = unittest.TextTestRunner().run(suite)
    if result.wasSuccessful():
        print(f"focus recovery {'live' if live else 'unit'} verification passed")
    sys.exit(not result.wasSuccessful())
