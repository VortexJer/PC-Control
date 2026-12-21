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

    def test_a_list_with_an_empty_value_is_read_back_from_its_selection(self):
        from pc_control import actions
        chosen = SimpleNamespace(GetSelection=lambda: [SimpleNamespace(Name="kiwi")])
        listbox = SimpleNamespace(GetSelectionPattern=lambda: chosen)
        with patch.object(actions.core, "field_value", return_value=""):
            self.assertIn("the control now shows it", actions._readback(listbox, "kiwi"))
            self.assertIn("WARNING", actions._readback(listbox, "pera"))
        empty = SimpleNamespace()                       # no selection to ask: an empty value stays a mismatch
        with patch.object(actions.core, "field_value", return_value=""):
            self.assertIn("WARNING", actions._readback(empty, "kiwi"))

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

    def test_a_setter_that_wrote_nothing_lets_the_next_one_try(self):
        from pc_control import core
        for failure in ("returns False", "raises"):
            with self.subTest(failure=failure), patch.object(core.time, "sleep"):
                first = SimpleNamespace(Value="seed", IsReadOnly=False, State=0)
                first.SetValue = (unittest.mock.Mock(return_value=False) if failure == "returns False"
                                  else unittest.mock.Mock(side_effect=RuntimeError("not supported")))
                second = SimpleNamespace(Value="seed", IsReadOnly=False, State=0)
                second.SetValue = unittest.mock.Mock(side_effect=lambda value: setattr(second, "Value", value))
                control = SimpleNamespace(GetValuePattern=lambda: first, GetLegacyIAccessiblePattern=lambda: second)
                with patch.object(core, "field_value", side_effect=lambda *a, **k: second.Value):
                    result = core._set_accessible_text(control, "new", False)
                self.assertTrue(result.startswith("ok (UI Automation LegacyIAccessible"), result)
                self.assertEqual(second.Value, "seednew")

    def test_a_late_provider_never_gets_the_text_twice(self):
        from pc_control import core
        field = {"value": "seed"}
        first = SimpleNamespace(Value="seed", IsReadOnly=False, State=0)        # writes, raises, and still publishes the old value

        def write_then_fail(value):
            field["value"] = value
            raise RuntimeError("disconnected")

        class Second:
            IsReadOnly, State = False, 0
            Value = property(lambda self: field["value"])

            def SetValue(self, value):
                field["value"] = value

        first.SetValue = write_then_fail
        control = SimpleNamespace(GetValuePattern=lambda: first, GetLegacyIAccessiblePattern=Second)
        with patch.object(core, "field_value", side_effect=lambda *a, **k: field["value"]), patch.object(core.time, "sleep"):
            core._set_accessible_text(control, "new", False)
        self.assertEqual(field["value"], "seednew")

    def test_what_the_user_typed_between_two_setters_is_not_overwritten(self):
        from pc_control import core
        first = SimpleNamespace(Value="seed", IsReadOnly=False, State=0)
        first.SetValue = unittest.mock.Mock(side_effect=RuntimeError("lost"))
        second = SimpleNamespace(Value="seednewUSER", IsReadOnly=False, State=0)      # it took the write, then the user typed
        second.SetValue = unittest.mock.Mock()
        control = SimpleNamespace(GetValuePattern=lambda: first, GetLegacyIAccessiblePattern=lambda: second)
        with patch.object(core.time, "sleep"):
            result = core._set_accessible_text(control, "new", False)
        self.assertTrue(result.startswith("unconfirmed:"), result)
        second.SetValue.assert_not_called()

    def test_setter_mutation_then_error_never_retries_another_provider(self):
        from pc_control import core
        for fails_readback in (False, True):
            with self.subTest(fails_readback=fails_readback):
                pattern = SimpleNamespace(Value="seed", IsReadOnly=False, State=0)

                def set_value(value):
                    pattern.Value = value
                    if not fails_readback:
                        raise RuntimeError("provider wrote then disconnected")

                pattern.SetValue = unittest.mock.Mock(side_effect=set_value)
                legacy = unittest.mock.Mock()
                control = SimpleNamespace(GetValuePattern=lambda: pattern, GetLegacyIAccessiblePattern=legacy)
                with patch.object(core, "_read_back", side_effect=RuntimeError("readback disconnected")):
                    result = core._set_accessible_text(control, "new", False)
                self.assertTrue(result.startswith("unconfirmed:"), result)
                self.assertEqual(pattern.Value, "seednew")
                pattern.SetValue.assert_called_once_with("seednew")
                legacy.assert_not_called()

    def test_java_requires_exact_append_replace_empty_and_unicode(self):
        from pc_control import java
        cases = (
            ("seed", "seed", False, "seed", False),
            ("seed", " ", False, "seed", False),
            ("old", "a\nb", True, "ab", False),
            ("old", "new", True, " new ", False),
            ("seed", " α🙂", False, "seed α🙂", True),
            ("seed", "", True, "", True),
            ("old", "a\nb", True, "a\r\nb", True),
            (None, "new", False, None, False),
        )
        ref = SimpleNamespace(vm=1, ac=2)
        for old, text, replace, actual, confirmed in cases:
            with self.subTest(old=old, text=text, replace=replace, actual=actual):
                dll = SimpleNamespace(setTextContents=unittest.mock.Mock(return_value=True))
                reads = [actual] * 5 if replace else [old] + [actual] * 5
                with patch.object(java.BRIDGE, "call", side_effect=lambda job: job(dll)), \
                     patch.object(java, "_text", side_effect=reads), patch.object(java.time, "sleep"):
                    result = java.set_text(ref, text, replace)
                self.assertEqual(result.startswith("ok"), confirmed, result)
                if old is None and not replace:
                    dll.setTextContents.assert_not_called()
                else:
                    dll.setTextContents.assert_called_once_with(1, 2, text if replace else old + text)

    def test_java_rejected_exception_and_bad_text_are_definitive(self):
        from pc_control import java
        ref = SimpleNamespace(vm=1, ac=2)
        for side_effect in (None, RuntimeError("written then disconnected")):
            dll = SimpleNamespace(setTextContents=unittest.mock.Mock(return_value=False, side_effect=side_effect))
            with patch.object(java.BRIDGE, "call", side_effect=lambda job: job(dll)), \
                 patch.object(java, "_text", return_value="seed"):
                result = java.set_text(ref, "new", False)
            self.assertFalse(result.startswith("ok"), result)
            dll.setTextContents.assert_called_once()
        with patch.object(java.BRIDGE, "call") as bridge:
            for text in (None, 42, "new\0tail"):
                self.assertTrue(java.set_text(ref, text, True).startswith("did not type"))
            bridge.assert_not_called()

    def test_java_complete_reads_fail_on_partial_ranges_limit_or_document_change(self):
        from pc_control import java
        for count, fails, short, changes, expected in (
            (0, False, False, False, ""),
            (5, False, False, False, "abcde"),
            (5, True, False, False, None),
            (5, False, True, False, None),
            (1000001, False, False, False, None),
            (-1, False, False, False, None),
            (5, False, False, True, None),
        ):
            with self.subTest(count=count, fails=fails, short=short, changes=changes):
                info_reads = []

                def info(vm, ac, pointer, x, y):
                    pointer._obj.charCount = count + bool(info_reads and changes)
                    info_reads.append(True)
                    return True

                def read(vm, ac, start, end, buffer, length):
                    buffer.value = "abc" if short else "abcde"
                    return not fails

                dll = SimpleNamespace(getAccessibleTextInfo=info, getAccessibleTextRange=read)
                self.assertEqual(java._text(dll, 1, 2, 10 ** 6, complete=True), expected)


if __name__ == "__main__":
    result = unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromTestCase(WriteConfirmationTests))
    if result.wasSuccessful():
        print("write confirmation verification passed")
    sys.exit(not result.wasSuccessful())
