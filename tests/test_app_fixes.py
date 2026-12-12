"""Fixes from real apps (no window is opened): alt+f4 is always a close request, missing content in a minimized app says what to do,
a selection that opened nothing says how to open it."""
import os, sys, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pc_control import actions, core, server


class AppFixes(unittest.TestCase):
    def test_close_never_goes_through_raw_keys(self):
        with mock.patch.object(core, "find_window", return_value=1), mock.patch.object(core, "reads_raw_keyboard", return_value=True), \
             mock.patch.object(core, "surface", return_value="uia"), mock.patch.object(core, "raw_key", return_value="raw") as raw, \
             mock.patch.object(core.win32gui, "GetClassName", return_value="XLMAIN"), \
             mock.patch.object(actions, "shortcut", return_value="closed") as short:
            self.assertEqual(core.key("x", "ctrl+a"), "raw")
            raw.reset_mock()
            self.assertEqual(core.key("x", "alt+f4"), "closed")
            raw.assert_not_called(); short.assert_called_once()

    def test_missing_content_in_a_fresh_minimized_app_says_what_to_do(self):
        self.assertIn("behind=true", server._minimized_hint("NOT found | 0 match(es)", True))
        self.assertEqual(server._minimized_hint("found | 1 match(es)", True), "")
        self.assertEqual(server._minimized_hint("NOT found", False), "")

    def test_recovered_documents_are_flagged(self):
        self.assertIn("WARNING", server._recovered_note([{"title": "informe  -  Autorecuperado - Word"}]))
        self.assertEqual(server._recovered_note([{"title": "Documento1 - Word"}]), "")

    def test_a_value_published_late_is_not_a_failed_typing(self):
        with mock.patch.object(core, "field_value", side_effect=["", "", "iana.org"]):
            self.assertIn("now contains the text", core._read_back(None, "iana.org", True))
        with mock.patch.object(core, "field_value", return_value=""):
            self.assertIn("does NOT contain", core._read_back(None, "iana.org", True))

    def test_a_late_reaction_is_reported(self):
        with mock.patch.object(server, "LATE_S", 0), mock.patch.object(server.win32gui, "IsWindow", return_value=True), \
             mock.patch.object(core, "snap", return_value=None), mock.patch.object(core, "pixel_change", return_value=""):
            with mock.patch.object(core, "changes", return_value="+ Loading"):
                self.assertEqual(server._late_change(1, None, None), "+ Loading")
            with mock.patch.object(core, "changes", return_value="no changes"):
                self.assertEqual(server._late_change(1, None, None), server.NOTHING)

    def test_a_disabled_control_is_recognised(self):
        self.assertTrue(core._greyed_out(mock.Mock(IsEnabled=False)))
        self.assertFalse(core._greyed_out(mock.Mock(IsEnabled=True)))
        self.assertFalse(core._greyed_out(object()))

    def test_permission_questions_follow_the_windows_language(self):
        e = server.policy.NeedsPermission("Claude wants to use a PROTECTED window (mail: 'x'). Do you allow it?", key="mail|x|0")
        args = {"window": "Bandeja", "target": "3"}
        with mock.patch.dict(os.environ, {"PC_CONTROL_LANG": "es"}):
            got = server._shown_question(e, "click", args)
            self.assertIn("Claude quiere", got); self.assertIn("correo", got); self.assertIn("¿Lo permites?", got)
        with mock.patch.dict(os.environ, {"PC_CONTROL_LANG": "en"}):
            self.assertEqual(server._shown_question(e, "click", args), e.question)

    def test_hint_only_when_nothing_happened(self):
        self.assertIn("double=true", actions._open_hint(' | read back: WARNING: it shows something else ("")'))
        self.assertNotIn("double=true", actions._open_hint(" | read back: the control now shows it"))


if __name__ == "__main__":
    unittest.main()
