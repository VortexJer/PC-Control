"""General MSAA value routing: deterministic safety checks and --live disposable Win32 controls."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.stdout.reconfigure(encoding="utf-8")
from pc_control import core, msaa


class Field:
    def __init__(self, value="seed", state=0, name="Text"):
        self.accValue = {0: value}
        self.accState = {0: state}
        self.accName = {0: name}


class SafetyTests(unittest.TestCase):
    def test_append_replace_empty_and_unicode(self):
        for value, text, replace, expected in (("seed", " α🙂", False, "seed α🙂"),
                                               (None, "new", True, "new"), ("seed", "", True, "")):
            with self.subTest(expected=expected):
                field = Field(value)
                with patch.object(msaa, "_at_point", return_value=(field, 0)):
                    self.assertTrue(msaa.write_at(1, (2, 3), text, replace).startswith("ok"))
                self.assertEqual(field.accValue[0], expected)

    def test_protected_readonly_hidden_and_disabled_are_not_written(self):
        for state, name in ((1, "Text"), (0x40, "Text"), (0x8000, "Text"),
                             (0x10000, "Text"), (0x20000000, "Text"), (0, "Password"), (0, "API key")):
            with self.subTest(state=state, name=name):
                field = Field(state=state, name=name)
                with patch.object(msaa, "_at_point", return_value=(field, 0)):
                    self.assertTrue(msaa.write_at(1, (2, 3), "new").startswith("did not"))
                self.assertEqual(field.accValue[0], "seed")

    def test_unknown_append_and_busy_field_are_not_written(self):
        for value, busy in ((None, False), ("seed", True)):
            field = Field(value)
            with patch.object(msaa, "_at_point", return_value=(field, 0)):
                result = msaa.write_at(1, (2, 3), "new", busy=lambda: busy)
            self.assertTrue(result.startswith("did not"))
            self.assertEqual(field.accValue[0], value)

    def test_unknown_target_and_bad_arguments_do_not_succeed(self):
        with patch.object(msaa, "_at_point", return_value=None):
            self.assertIsNone(msaa.write_at(1, (2, 3), "new"))
            for point in (None, (1,), (1, 2, 3), (float("nan"), 2)):
                self.assertTrue(msaa.write_at(1, point, "new").startswith("did not"))
        with patch.object(msaa, "_at_point", side_effect=ValueError("different window")):
            self.assertIn("different window", msaa.write_at(1, (2, 3), "new"))

    def test_setter_without_effect_is_not_reported_as_success(self):
        class NoEffect(dict):
            def __setitem__(self, key, value):
                pass
        field = Field()
        field.accValue = NoEffect({0: "seed"})
        with patch.object(msaa, "_at_point", return_value=(field, 0)), patch.object(msaa.time, "sleep"):
            self.assertTrue(msaa.write_at(1, (2, 3), "new").startswith("unconfirmed"))

    def test_core_passes_replace_and_stops_before_keyboard_fallback(self):
        with patch.object(core, "reads_raw_keyboard", return_value=False), \
             patch.object(core, "_top_child_at", return_value=2), \
             patch.object(msaa, "write_at", return_value="ok (MSAA)") as write, \
             patch.object(core.win32gui, "PostMessage") as post:
            self.assertEqual(core.type_at(1, "new", (2, 3), True), "ok (MSAA)")
        self.assertEqual(write.call_args.args, (1, (2, 3), "new", True))
        post.assert_not_called()

    def test_replace_does_not_send_select_all_or_characters_when_unsupported(self):
        with patch.object(core, "reads_raw_keyboard", return_value=False), \
             patch.object(core, "_top_child_at", return_value=2), \
             patch.object(msaa, "write_at", return_value=None), \
             patch.object(core.win32gui, "PostMessage") as post:
            self.assertTrue(core.type_at(1, "new", (2, 3), True).startswith("did not replace"))
        post.assert_not_called()

    def test_shared_page_host_never_receives_unverified_characters(self):
        for native_class in ("Chrome_RenderWidgetHostHWND", "Internet Explorer_Server"):
            with self.subTest(native_class=native_class), \
                 patch.object(core, "reads_raw_keyboard", return_value=False), \
                 patch.object(core, "_top_child_at", return_value=2), \
                 patch.object(msaa, "write_at", return_value=None), \
                 patch.object(core.win32gui, "GetClassName", return_value=native_class), \
                 patch.object(core.win32gui, "PostMessage") as post:
                self.assertIn("whole page", core.type_at(1, "new", (2, 3)))
                post.assert_not_called()

    def test_native_field_fallback_remains_scoped_to_its_own_window(self):
        with patch.object(core, "reads_raw_keyboard", return_value=False), \
             patch.object(core, "_top_child_at", return_value=2), \
             patch.object(msaa, "write_at", return_value=None), \
             patch.object(core.win32gui, "GetClassName", return_value="NativeTextField"), \
             patch.object(core, "wait_free_keys", return_value=True), \
             patch.object(core.win32gui, "PostMessage") as post:
            self.assertTrue(core.type_at(1, "ab", (2, 3)).startswith("ok"))
            self.assertEqual([call.args[:3] for call in post.call_args_list],
                             [(2, core.win32con.WM_CHAR, ord("a")), (2, core.win32con.WM_CHAR, ord("b"))])


class LiveTests(unittest.TestCase):
    def test_real_text_readonly_password_and_disabled_controls(self):
        import win32con as C
        import win32gui as G
        from PIL import Image
        from input_watch import InputWatch

        root = G.CreateWindowEx(0x08000000, "STATIC", "PC-Control general MSAA test", C.WS_OVERLAPPEDWINDOW,
                                80, 80, 520, 280, 0, 0, 0, None)
        fg0 = G.GetForegroundWindow()
        try:
            fields = []
            for index, extra in enumerate((0, C.ES_READONLY, C.ES_PASSWORD, 0)):
                field = G.CreateWindowEx(0, "EDIT", "seed", C.WS_CHILD | C.WS_VISIBLE | C.WS_BORDER | extra,
                                         20, 20 + 45 * index, 450, 30, root, index + 1, 0, None)
                fields.append(field)
            G.EnableWindow(fields[-1], False)
            G.ShowWindow(root, C.SW_SHOWNOACTIVATE)
            with InputWatch() as watch:
                for text, replace, expected in ((" α🙂", False, "seed α🙂"), ("new", True, "new"), ("", True, "")):
                    rect = G.GetWindowRect(fields[0])
                    point = (rect[0] + 30, rect[1] + 15)
                    result = msaa.write_at(root, point, text, replace, host=fields[0])
                    self.assertTrue(result and result.startswith("ok"), result)
                    self.assertEqual(G.GetWindowText(fields[0]), expected)
                for field in fields[1:]:
                    rect = G.GetWindowRect(field)
                    result = msaa.write_at(root, (rect[0] + 30, rect[1] + 15), "changed", True, host=field)
                    self.assertTrue(result and result.startswith("did not"), result)
                    self.assertEqual(G.GetWindowText(field), "seed")
                self.assertTrue(msaa.write_at(root, (-100, -100), "wrong").startswith("did not"))
                self.assertEqual(G.GetForegroundWindow(), fg0)
                self.assertFalse(any(hwnd in fields + [root] for _, hwnd, _ in watch.events))
                image = core.grab(root, G.GetWindowRect(root))
                self.assertIsNotNone(image)
                path = Path(tempfile.gettempdir()) / "pcc-msaa-live.png"
                Image.fromarray(image[:, :, ::-1]).save(path)
                print(f"Visual capture: {path}")
        finally:
            G.DestroyWindow(root)


if __name__ == "__main__":
    live = "--live" in sys.argv
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(LiveTests if live else SafetyTests)
    result = unittest.TextTestRunner().run(suite)
    if result.wasSuccessful():
        print(f"MSAA {'live' if live else 'unit'} verification passed")
    sys.exit(not result.wasSuccessful())
