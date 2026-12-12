"""Public write status and batch stopping, without changing any real window."""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class WriteConfirmationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory(prefix="pcc-write-status-")
        cls.environment = patch.dict(os.environ, {"PC_CONTROL_HOME": cls.home.name, "PC_CONTROL_CURSOR": "off"})
        cls.environment.start()
        from pc_control import server
        cls.server = server

    @classmethod
    def tearDownClass(cls):
        cls.environment.stop()
        cls.home.cleanup()

    def test_write_failures_stop_before_the_next_action(self):
        replies = (
            "ok (UI Automation SetValue) | read back: WARNING: the field does NOT contain the typed text",
            "(typed into the only text field «Notes») ok (SetValue) | WARNING: the typed text is not in the field",
            "unconfirmed: the MSAA setter returned but exact readback did not match; look before retrying",
            "did not confirm typing: this MSAA control rejected the value setter; check before retrying",
            "ok (3 characters through WM_CHAR; unconfirmed)",
            "ok (LegacyIAccessible.SetValue) | WARNING: NOT CONFIRMED: no visible change",
        )
        server = self.server
        for reply in replies:
            with self.subTest(reply=reply), patch.object(server, "_on", return_value=reply) as write, \
                 patch.object(server, "_fingerprint", return_value="own-test"), \
                 patch.dict(server._FAILS, {}, clear=True), patch.dict(server.RAW) as raw:
                later = unittest.mock.Mock(return_value="ok")
                raw["click"] = later
                result = server.RAW["steps"]("own-test", [
                    {"do": "type", "target": "7", "text": "marker"},
                    {"do": "click", "target": "send"},
                ])
                write.assert_called_once()
                later.assert_not_called()
                self.assertIn("typing UNCONFIRMED", result)
                self.assertIn("STOPPED", result)
                self.assertNotIn("2. click", result)
                self.assertNotRegex(result, r"(?:^|\) )ok\b")
                self.assertFalse(server._FAST["skip"])

    def test_confirmed_text_is_not_mistaken_for_a_status_marker(self):
        server = self.server
        reply = ('ok (SetValue) | read back: the field now contains the text ("NOT CONFIRMED")'
                 ' | changes: + field="unconfirmed:; NOT EXECUTED" | typing confirmed by reading the field back')
        with patch.object(server, "_on", return_value=reply), \
             patch.dict(server._FAILS, {}, clear=True), patch.dict(server.RAW) as raw:
            later = unittest.mock.Mock(return_value="ok")
            raw["click"] = later
            result = server.RAW["steps"]("own-test", [
                {"do": "type", "target": "7", "text": "unconfirmed"},
                {"do": "click", "target": "send"},
            ])
            later.assert_called_once()
            self.assertNotIn("STOPPED", result)
            self.assertIn("2. click", result)

    def test_uncertain_verdict_never_claims_an_observed_typing_effect(self):
        for reply in ("unconfirmed: mismatch", "did not confirm typing: rejected"):
            with self.subTest(reply=reply):
                self.assertEqual(self.server.verdict(reply, "+ unrelated animation"),
                                 "UNCONFIRMED: do not retry automatically")

    def test_accessible_setter_requires_the_entire_expected_value(self):
        from pc_control import core
        cases = (
            ("already here", "already", False, "already here", False),
            ("seed", " ", False, "seed", False),
            ("seed", "seed", True, "seed ", False),
            (None, "new", True, None, False),
            ("seed", "", True, "", True),
            ("seed", " α🙂", False, "seed α🙂", True),
            ("seed", "WARNING: NOT CONFIRMED", False, "seedWARNING: NOT CONFIRMED", True),
            ("old", "a\nb", True, "a\r\nb", True),
            ("old", "a\nb", True, "ab", False),
        )
        for old, text, replace, actual, confirmed in cases:
            with self.subTest(old=old, text=text, replace=replace, actual=actual), patch.object(core.time, "sleep"):
                pattern = SimpleNamespace(Value=old, IsReadOnly=False, State=0)
                pattern.SetValue = unittest.mock.Mock(side_effect=lambda value: setattr(pattern, "Value", actual))
                control = SimpleNamespace(IsPassword=False, GetValuePattern=lambda: pattern,
                                          GetLegacyIAccessiblePattern=lambda: None, SetFocus=unittest.mock.Mock())
                result = core._set_accessible_text(control, text, replace)
                self.assertEqual(result.startswith("ok"), confirmed)
                if not confirmed:
                    self.assertTrue(result.startswith("unconfirmed:"))
                pattern.SetValue.assert_called_once_with(text if replace else old + text)
                control.SetFocus.assert_not_called()

    def test_expected_value_waits_for_the_provider_to_publish_it(self):
        from pc_control import core
        with patch.object(core, "field_value", side_effect=["seed", "seed", "seednew"]) as read, \
             patch.object(core.time, "sleep") as sleep:
            result = core._read_back(object(), "new", False, wait_s=0.4, expected="seednew")
            self.assertIn("the field now contains", result)
            self.assertEqual(read.call_count, 3)
            self.assertEqual(sleep.call_count, 2)


if __name__ == "__main__":
    result = unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromTestCase(WriteConfirmationTests))
    if result.wasSuccessful():
        print("write confirmation verification passed")
    sys.exit(not result.wasSuccessful())
