"""Hosted-window protection and launch waits, without touching live applications."""
from contextlib import ExitStack
import itertools
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pc_control import core, focus


class HostedWindowTests(unittest.TestCase):
    def test_all_visible_window_threads_are_verified_once(self):
        identities = {1: (10, 100), 2: (20, 200), 3: (10, 100), 4: (30, 200), 5: (40, 300)}
        verified = []

        def children(root, callback, context):
            self.assertEqual(root, 2)
            for child in (1, 3, 4, 5):
                callback(child, context)

        with ExitStack() as stack:
            stack.enter_context(patch.object(focus, "library", return_value=MagicMock()))
            stack.enter_context(patch.object(focus, "process_arch", return_value="native"))
            refused = stack.enter_context(patch.object(focus, "refuse_anticheat"))
            stack.enter_context(patch.object(focus.FocusGuard, "attach", return_value=True))
            stack.enter_context(patch.object(focus.FocusGuard, "verify_window", side_effect=verified.append))
            stack.enter_context(patch("win32process.GetWindowThreadProcessId", side_effect=identities.__getitem__))
            stack.enter_context(patch("win32gui.GetAncestor", return_value=2))
            stack.enter_context(patch("win32gui.GetClassName", return_value="ApplicationFrameWindow"))
            stack.enter_context(patch("win32gui.EnumChildWindows", side_effect=children))
            stack.enter_context(patch("win32gui.IsWindowVisible", side_effect=lambda h: h != 5))
            stack.enter_context(patch.object(focus.threading, "Thread"))
            with focus.FocusGuard.for_window(1) as guard:
                self.assertEqual(verified, [1, 2, 4])
                self.assertEqual(guard.pids, {100, 200})
                self.assertEqual([call.args[0] for call in refused.call_args_list], [100, 200, 200])

    def test_unrelated_embedded_process_is_not_required_for_classic_window(self):
        with ExitStack() as stack:
            stack.enter_context(patch.object(focus, "library", return_value=MagicMock()))
            stack.enter_context(patch.object(focus, "process_arch", return_value="native"))
            stack.enter_context(patch.object(focus, "refuse_anticheat"))
            stack.enter_context(patch.object(focus.FocusGuard, "attach", return_value=True))
            verified = stack.enter_context(patch.object(focus.FocusGuard, "verify_window"))
            stack.enter_context(patch("win32process.GetWindowThreadProcessId", return_value=(10, 100)))
            stack.enter_context(patch("win32gui.GetAncestor", return_value=1))
            stack.enter_context(patch("win32gui.GetClassName", return_value="ClassicWindow"))
            children = stack.enter_context(patch("win32gui.EnumChildWindows"))
            stack.enter_context(patch.object(focus.threading, "Thread"))
            with focus.FocusGuard.for_window(1):
                verified.assert_called_once_with(1)
                children.assert_not_called()

    def test_failed_related_guard_closes_every_hook_before_any_action(self):
        verified = []

        def verify(target):
            verified.append(target)
            if target == 2:
                raise RuntimeError("related thread did not acknowledge")

        with ExitStack() as stack:
            stack.enter_context(patch.object(focus, "library", return_value=MagicMock()))
            stack.enter_context(patch.object(focus, "process_arch", return_value="native"))
            stack.enter_context(patch.object(focus, "refuse_anticheat"))
            stack.enter_context(patch.object(focus.FocusGuard, "attach", return_value=True))
            stack.enter_context(patch.object(focus.FocusGuard, "verify_window", side_effect=verify))
            closed = stack.enter_context(patch.object(focus.FocusGuard, "close"))
            stack.enter_context(patch("win32process.GetWindowThreadProcessId", side_effect=lambda h: (h, h)))
            stack.enter_context(patch("win32gui.GetAncestor", return_value=2))
            stack.enter_context(patch("win32gui.GetClassName", return_value="ApplicationFrameWindow"))
            stack.enter_context(patch("win32gui.EnumChildWindows"))
            with self.assertRaisesRegex(RuntimeError, "related thread"):
                focus.FocusGuard.for_window(1)
            closed.assert_called_once()
            self.assertEqual(verified, [1, 2])

    def test_incompatible_initial_window_is_also_cleaned_up(self):
        with patch.object(focus, "library", return_value=MagicMock()), \
             patch.object(focus, "refuse_anticheat"), \
             patch.object(focus, "process_arch", return_value=None), \
             patch("win32process.GetWindowThreadProcessId", return_value=(10, 100)), \
             patch.object(focus.FocusGuard, "close") as closed:
            with self.assertRaisesRegex(RuntimeError, "architectures"):
                focus.FocusGuard.for_window(1)
        closed.assert_called_once()


class LaunchWaitTests(unittest.TestCase):
    def test_only_a_bare_windows_shell_activation_can_be_repeated(self):
        target = '"shell:AppsFolder\\Package_x!App"'
        cases = (
            (f"explorer.exe {target}", True),
            (f"explorer.exe {target} C:/document.txt", False),
            (f"cmd.exe /c explorer.exe {target}", False),
            (f"C:/other/explorer.exe {target}", False),
            (f'explorer.exe {target[:-1]}', False),
            ('explorer.exe "ms-settings:about"', False),
            ("", False),
        )
        for command, expected in cases:
            with self.subTest(command=command):
                self.assertEqual(core._bare_store_launch(command), expected)

    def test_packaged_commands_reuse_the_nonactivating_launch_path(self):
        command = 'explorer.exe "shell:AppsFolder\\Package_x!App"'
        expected = {"pid": 100, "windows": []}
        with patch.object(core, "open_behind", return_value=expected) as opened:
            result = core.open_minimized(command, wait_s=4, creationflags=0x40, env={"TEST": "1"})
        self.assertIs(result, expected)
        opened.assert_called_once_with(command, "explorer", wait_s=4, env={"TEST": "1"}, creationflags=0x40)

    def test_behind_waits_for_content_not_just_the_splash_frame(self):
        for mode in ("ready", "recover", "user", "existing", "arguments", "repeat_failure"):
            recover = mode in ("recover", "repeat_failure")
            with self.subTest(mode=mode), ExitStack() as stack:
                closed = set()
                gui = MagicMock()
                gui.IsWindow.side_effect = lambda h: h not in closed
                gui.GetForegroundWindow.return_value = 10
                gui.GetWindowText.return_value = "Packaged test"
                gui.GetClassName.return_value = "ApplicationFrameWindow"
                gui.PostMessage.side_effect = lambda h, *_: closed.add(h)
                guard = MagicMock()
                guard.start.return_value = guard
                started = [MagicMock(pid=100), MagicMock(pid=101)]
                for process in started:
                    process.poll.return_value = None
                guard.launch.side_effect = started
                guard.user_recent.return_value = False
                guard.user_selected.return_value = mode == "user"
                guard.targets = {}
                clock = itertools.count(0, 0.1)
                stack.enter_context(patch.object(core, "win32gui", gui))
                stack.enter_context(patch.object(core.win32process, "GetWindowThreadProcessId", return_value=(2, 100)))
                stack.enter_context(patch.object(core, "_already_open", return_value=None))
                before = {99} if mode == "existing" else set()
                stack.enter_context(patch.object(core, "_all_windows", return_value=before))
                existing = 99 if mode == "existing" else 0
                stack.enter_context(patch.object(core, "_open_window_of", return_value=existing))
                stack.enter_context(patch.object(core, "_is_that_app", return_value=True))
                tops = lambda: [21] if closed else [20]
                stack.enter_context(patch.object(core, "top_windows", side_effect=tops))
                stack.enter_context(patch.object(core, "_descendants", return_value=set()))
                stack.enter_context(patch.object(core, "process_path", return_value="C:/test.exe"))
                stack.enter_context(patch.object(core, "psutil_name", return_value="test"))
                stack.enter_context(patch.object(core, "_reused_window", return_value=0))
                stack.enter_context(patch.object(core, "_BackOnCreate"))
                stack.enter_context(patch.object(focus, "FocusGuard", return_value=guard))
                values = itertools.chain([100, 100, 100], itertools.repeat(200))
                app_pid = lambda h: 100
                if mode == "ready":
                    app_pid = lambda h: next(values)
                elif mode == "recover":
                    app_pid = lambda h: 100 if h == 20 else 200
                stack.enter_context(patch.object(core, "_app_pid", side_effect=app_pid))
                stack.enter_context(patch.object(core.time, "time", side_effect=lambda: next(clock)))
                stack.enter_context(patch.object(core.time, "sleep"))
                stack.enter_context(patch("threading.Timer"))
                command = 'explorer.exe "shell:AppsFolder\\Package_x!App"'
                if mode == "ready":
                    command = "test.exe"
                elif mode == "arguments":
                    command += ' "C:/document.txt"'
                if mode in ("ready", "recover"):
                    result = core.open_behind(command, "test", wait_s=5, creationflags=0x40)
                    expected = 21 if recover else 20
                    self.assertEqual(result["windows"], [{"hwnd": expected, "title": "Packaged test"}])
                else:
                    with self.assertRaisesRegex(RuntimeError, "did not load content"):
                        core.open_behind(command, "test", wait_s=5, creationflags=0x40)
                self.assertEqual(guard.launch.call_count, 2 if recover else 1)
                for call in guard.launch.call_args_list:
                    self.assertEqual(call.kwargs["creationflags"], 0x40)
                if recover:
                    gui.PostMessage.assert_called_once_with(20, 0x10, 0, 0)
                else:
                    gui.PostMessage.assert_not_called()

    def test_initialization_wait_is_preserved_and_targets_precede_acknowledgement(self):
        for kind, exists, should_wait in (
            ("ApplicationFrameWindow", True, True),
            ("Windows.UI.Core.CoreWindow", True, True),
            ("ClassicWindow", True, True),
            ("ClassicWindow", False, False),
        ):
            with self.subTest(kind=kind, exists=exists), ExitStack() as stack:
                gui = MagicMock()
                gui.IsWindow.return_value = True
                gui.IsWindowVisible.return_value = True
                gui.IsIconic.return_value = True
                gui.GetForegroundWindow.return_value = 10
                gui.GetWindowText.return_value = "Test window"
                gui.GetClassName.return_value = kind
                gui.EnumWindows.side_effect = lambda callback, context: callback(20, context) if exists else None
                guard = MagicMock()
                guard.user_recent.return_value = False
                guard.user_selected.return_value = False
                guard.launch.return_value.pid = 100
                guard.launch.return_value.poll.return_value = None
                guard.reclaimed = []
                guard.targets = {}

                def verify(hwnd, timeout):
                    self.assertEqual(guard.targets[hwnd], (2, 100))
                    guard.give_back.assert_called()

                guard.verify_window.side_effect = verify
                clock = itertools.count(0, 0.1)
                stack.enter_context(patch.object(core, "win32gui", gui))
                stack.enter_context(patch.object(core.win32process, "GetWindowThreadProcessId", return_value=(2, 100)))
                stack.enter_context(patch.object(core, "_all_windows", return_value=set()))
                stack.enter_context(patch.object(core, "_descendants", return_value=set()))
                stack.enter_context(patch.object(core, "_proc_name", return_value="test"))
                stack.enter_context(patch.object(core, "process_path", return_value="C:/test.exe"))
                stack.enter_context(patch.object(core, "_reused_window", return_value=0))
                stack.enter_context(patch.object(core.time, "time", side_effect=lambda: next(clock)))
                sleep = stack.enter_context(patch.object(core.time, "sleep"))
                result = core._open_minimized("test.exe", 2, 0, guard)
                self.assertEqual(bool(result["windows"]), exists)
                startup = guard.launch.call_args.kwargs["startupinfo"]
                self.assertEqual(startup.wShowWindow, 7)
                waited = any(call.args == (0.05,) for call in sleep.call_args_list)
                self.assertEqual(waited, should_wait)
                if not exists:
                    self.assertIn("no window", result["note"])


if __name__ == "__main__":
    result = unittest.main(exit=False)
    if result.result.wasSuccessful():
        print("store launch unit verification passed")
    sys.exit(not result.result.wasSuccessful())
