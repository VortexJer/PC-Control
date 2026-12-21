"""Read native values and nested hyperlinks without performing actions."""
from contextlib import ExitStack
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, PropertyMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pc_control import actions, core


def control(kind, name="", value=None, ranged=None):
    c = Mock()
    c.ControlTypeName = kind
    c.Name = name
    c.AutomationId = ""
    c.HelpText = ""
    c.NativeWindowHandle = 0
    c.IsPassword = False
    c.IsOffscreen = False
    c.BoundingRectangle = SimpleNamespace(left=10, top=20, right=110, bottom=40,
                                         width=lambda: 100, height=lambda: 20)
    c.GetChildren.return_value = []
    c.GetValuePattern.return_value = SimpleNamespace(Value=value)
    c.GetLegacyIAccessiblePattern.return_value = None
    c.GetRangeValuePattern.return_value = SimpleNamespace(Value=ranged)
    return c


class ValueControlsTests(unittest.TestCase):
    def test_slider_values(self):
        cases = [("10", None, "10"), (0, None, "0"), (None, 0.0, "0"),
                 (None, 12.5, "12.5"), ("", 42.0, "42"), (None, None, ""),
                 (None, float("nan"), ""), (None, float("inf"), ""), (None, "bad", "")]
        for value, ranged, expected in cases:
            with self.subTest(value=value, ranged=ranged):
                c = control("SliderControl", value=value, ranged=ranged)
                self.assertEqual(core.state_value(c, c.ControlTypeName), expected)
        c.IsPassword = True
        self.assertEqual(core.state_value(c, c.ControlTypeName), "")

    def test_slider_tree_and_secrets(self):
        cases = [("Volumen", "", False, False, "10"), ("", "", False, False, "10"),
                 ("API key", "", False, False, ""), ("Volumen", "PIN", False, False, ""),
                 ("Volumen", "", True, False, ""), ("Volumen", "", False, True, None)]
        for name, help_text, password, offscreen, expected in cases:
            with self.subTest(name=name, help_text=help_text, password=password, offscreen=offscreen):
                c = control("SliderControl", name, "10")
                c.HelpText = help_text
                c.IsPassword = password
                c.IsOffscreen = offscreen
                with patch.object(core.auto, "ControlFromHandle", return_value=c), \
                     patch.object(core, "_native", return_value=(0, "")), \
                     patch.object(core, "_covered", return_value=False):
                    items = core.walk_uia(1, (0, 0, 200, 200))
                if expected is None:
                    self.assertEqual(items, [])
                else:
                    self.assertEqual(len(items), 1)
                    self.assertEqual(items[0].value, expected)
                    self.assertEqual(items[0].kind, "slider")
                    self.assertTrue(items[0].name)
                    self.assertTrue(items[0].clickable)
                if password or name == "API key" or help_text == "PIN":
                    c.GetValuePattern.assert_not_called()
                    c.GetRangeValuePattern.assert_not_called()

    def test_text_contains_a_hyperlink(self):
        text = control("TextControl", "Ayuda")
        link = control("HyperlinkControl", "Ayuda")
        text.GetChildren.return_value = [link]
        with patch.object(core.auto, "ControlFromHandle", return_value=text), \
             patch.object(core, "_covered", return_value=False):
            items = core.walk_uia(1, (0, 0, 200, 200))
        self.assertEqual([it.kind for it in items], ["text", "hyperlink"])
        self.assertIs(items[1].ctrl, link)
        self.assertTrue(items[1].clickable)

    def test_native_dates(self):
        classic = "SysDateTimePick32"
        cases = [(classic, True, False, False, 1),
                 ("WindowsForms10.SysDateTimePick32.app.fake", True, False, False, 1),
                 ("OtherPane", True, False, False, 0), (classic, False, False, False, 0),
                 (classic, True, True, False, 0), (classic, True, False, True, 0),
                 ("RichEdit20W", True, False, False, 1)]
        for cls, visible, known, covered, count in cases:
            with self.subTest(cls=cls, visible=visible, known=known, covered=covered), ExitStack() as stack:
                c = control("PaneControl", "Fecha")
                c.NativeWindowHandle = 101
                c.AutomationId = "Fecha"
                c.GetLegacyIAccessiblePattern.return_value = SimpleNamespace(Value="2026-01-01")
                stack.enter_context(patch.object(core.win32gui, "EnumChildWindows",
                                                side_effect=lambda h, callback, data: callback(101, data)))
                stack.enter_context(patch.object(core.win32gui, "GetClassName", return_value=cls))
                stack.enter_context(patch.object(core.win32gui, "IsWindowVisible", return_value=visible))
                stack.enter_context(patch.object(core.win32gui, "GetWindowRect", return_value=(10, 20, 110, 40)))
                stack.enter_context(patch.object(core.win32gui, "GetWindowText", return_value="document"))
                stack.enter_context(patch.object(core.auto, "ControlFromHandle", return_value=c))
                stack.enter_context(patch.object(core, "_native", return_value=(0, "")))
                stack.enter_context(patch.object(core, "_covered", return_value=covered))
                stack.enter_context(patch("pc_control.scintilla.editors", return_value=[]))
                previous = [core.Item("combobox", "Fecha", (0, 0, 1, 1), c)] if known else []
                items = core.native_editors(1, (0, 0, 200, 200), previous)
                self.assertEqual(len(items), count)
                if count and cls != "RichEdit20W":
                    self.assertEqual(items[0].value, "2026-01-01")
                    self.assertEqual(items[0].aid, "Fecha")
                    self.assertEqual(items[0].host, 101)
                    self.assertEqual(items[0].kind, "pane")
                    self.assertIsNone(core.identity_problem(items[0], ("pane", "Fecha", "Fecha")))
                    for secret in ("password", "help"):
                        c.IsPassword = secret == "password"
                        c.HelpText = "PIN" if secret == "help" else ""
                        c.GetLegacyIAccessiblePattern.reset_mock()
                        masked = core.native_editors(1, (0, 0, 200, 200))
                        self.assertEqual(masked[0].value, "")
                        c.GetLegacyIAccessiblePattern.assert_not_called()
                    c.IsPassword = False
                    c.HelpText = ""
                    c.GetLegacyIAccessiblePattern.return_value = None
                    self.assertEqual(core.native_editors(1, (0, 0, 200, 200))[0].value, "")

    def test_changes_uses_same_readers(self):
        for minimized in (False, True):
            with self.subTest(minimized=minimized), ExitStack() as stack:
                date = core.Item("pane", "Fecha", (10, 20, 110, 40))
                date.value = "2026-01-01"
                state = {1: {"mode": "uia", "lines": {core.line_key(date)}}}
                stack.enter_context(patch.object(core, "_state", state))
                stack.enter_context(patch.object(core, "find_window", return_value=1))
                stack.enter_context(patch.object(core, "surface", return_value="native"))
                stack.enter_context(patch.object(core, "slow_uia", return_value=False))
                stack.enter_context(patch.object(core, "popup_windows", return_value=[]))
                walk = stack.enter_context(patch.object(core, "walk_uia", side_effect=lambda *a, **kw: []))
                native = stack.enter_context(patch.object(core, "native_editors", return_value=[date]))
                stack.enter_context(patch.object(core.win32gui, "IsWindow", return_value=True))
                stack.enter_context(patch.object(core.win32gui, "IsIconic", return_value=minimized))
                stack.enter_context(patch.object(core.win32gui, "GetWindowRect", return_value=(0, 0, 200, 200)))
                self.assertEqual(core.changes(1), "no changes")
                walk.assert_called_with(1, (0, 0, 200, 200), offscreen_ok=minimized, budget_s=6.0)
                date.value = "2026-02-02"
                changed = core.changes(1)
                self.assertIn("+ Fecha=2026-02-02", changed)
                self.assertIn("- Fecha=2026-01-01", changed)
                native.return_value = []
                self.assertEqual(core.changes(1), "- Fecha=2026-02-02")

    def test_native_field_reacquired_after_resize(self):
        for count, visible in ((0, True), (1, True), (2, True), (1, False)):
            with self.subTest(count=count, visible=visible), ExitStack() as stack:
                original = core.Item("pane", "Fecha", (10, 20, 110, 40), control("PaneControl", "Fecha"))
                original.aid = "Fecha"
                current = core.Item("pane", "Fecha", (20, 30, 120, 50), control("PaneControl", "Fecha"))
                current.aid = "Fecha"
                stack.enter_context(patch.object(core, "_state", {1: {"rect": (0, 0, 100, 100)}}))
                stack.enter_context(patch.object(core, "_native", return_value=(101, "sysdatetimepick32")))
                stack.enter_context(patch.object(core, "surface", return_value="native"))
                stack.enter_context(patch.object(core, "slow_uia", return_value=False))
                stack.enter_context(patch.object(core, "popup_windows", return_value=[]))
                stack.enter_context(patch.object(core, "walk_uia", side_effect=lambda *a, **kw: []))
                native = stack.enter_context(patch.object(core, "native_editors", return_value=[current] * count))
                stack.enter_context(patch.object(core.win32gui, "IsWindowVisible", return_value=visible))
                stack.enter_context(patch.object(core.win32gui, "GetWindowRect", return_value=(0, 0, 200, 200)))
                expected = current.rect if count == 1 and visible else None
                self.assertEqual(core.live_rel(1, original), expected)
                if expected:
                    self.assertIs(original.ctrl, current.ctrl)
                    self.assertEqual(original.aid, "Fecha")
                if not visible:
                    native.assert_not_called()

    def test_edit_and_document_privacy(self):
        cases = [({}, 0, False, False),
                 ({"HelpText": "PIN"}, 0, False, True),
                 ({"Name": "API key"}, 0, False, True),
                 ({"AutomationId": "api_key"}, 0, False, True),
                 ({"IsPassword": True}, 0, False, True),
                 ({}, 0x20, False, True),
                 ({}, 0, True, False),
                 ({"HelpText": None, "AutomationId": "api_key"}, 0, False, True),
                 ({"HelpText": None}, 0, False, False)]
        for kind in ("EditControl", "DocumentControl"):
            for properties, extra_style, readonly, secret in cases:
                if kind == "DocumentControl" and extra_style:
                    continue
                with self.subTest(kind=kind, properties=properties, style=extra_style), ExitStack() as stack:
                    c = control(kind, "Search", "synthetic-public-sentinel")
                    c.GetValuePattern.return_value.IsReadOnly = readonly
                    for key, value in properties.items():
                        setattr(c, key, value)
                    if c.HelpText is None:
                        unavailable = PropertyMock(side_effect=RuntimeError("HelpText unavailable"))
                        stack.enter_context(patch.object(type(c), "HelpText", unavailable, create=True))
                    cls = "richedit50w" if kind == "DocumentControl" else "edit"
                    style = extra_style | (0x0004 if kind == "DocumentControl" else 0)
                    stack.enter_context(patch.object(core.auto, "ControlFromHandle", return_value=c))
                    stack.enter_context(patch.object(core, "_native", return_value=(101, cls)))
                    stack.enter_context(patch.object(core, "_covered", return_value=False))
                    stack.enter_context(patch.object(core.win32gui, "GetWindowLong", return_value=style))
                    stack.enter_context(patch.object(core.win32api, "GetWindowLong", return_value=style))
                    items = core.walk_uia(1, (0, 0, 200, 200))
                    self.assertEqual(len(items), 1)
                    expected = "" if secret or readonly else "synthetic-public-sentinel"
                    self.assertEqual(items[0].value, expected)
                    if secret:
                        c.GetValuePattern.assert_not_called()
                        c.GetLegacyIAccessiblePattern.assert_not_called()

    def test_secret_metadata_partial(self):
        for value in (None, 42, False, [], {}, b"PIN", Mock()):
            with self.subTest(nontext=value):
                self.assertFalse(core.secret_name(value))
                self.assertTrue(core.secret_name(value, "PIN"))
        for missing in ("Name", "AutomationId", "HelpText"):
            with self.subTest(missing=missing):
                c = control("EditControl", "API key")
                c.AutomationId = "api_key"
                c.HelpText = "PIN"
                item = core.Item("edit", "Search", (0, 0, 10, 10), c)
                unavailable = PropertyMock(side_effect=RuntimeError("Metadata unavailable"))
                with patch.object(type(c), missing, unavailable, create=True), \
                     patch.object(core, "_native", return_value=(0, "")):
                    self.assertTrue(core.is_secret_field(item))
        for c in (None, control("EditControl")):
            item = core.Item("edit", "Search", (0, 0, 10, 10), c)
            item.aid = "api_key"
            with patch.object(core, "_native", return_value=(0, "")):
                self.assertTrue(core.is_secret_field(item))

    def test_combo_and_row_privacy(self):
        cases = [({}, False), ({"Name": "API key"}, True), ({"AutomationId": "api_key"}, True),
                 ({"HelpText": "PIN"}, True), ({"IsPassword": True}, True)]
        with patch.object(core, "_native", return_value=(0, "")), \
             patch.object(core, "_covered", return_value=False):
            for properties, secret in cases:
                for source in ("value", "selection"):
                    with self.subTest(properties=properties, source=source):
                        c = control("ComboBoxControl", "Search", "public value" if source == "value" else None)
                        for key, value in properties.items():
                            setattr(c, key, value)
                        selected = SimpleNamespace(Name="public selection")
                        c.GetSelectionPattern.return_value.GetSelection.return_value = [selected]
                        with patch.object(core.auto, "ControlFromHandle", return_value=c):
                            items = core.walk_uia(1, (0, 0, 200, 200))
                        expected = "" if secret else "public " + source
                        self.assertEqual(items[0].value, expected)
                        if secret:
                            c.GetValuePattern.assert_not_called()
                            c.GetLegacyIAccessiblePattern.assert_not_called()
                            c.GetSelectionPattern.assert_not_called()
                for kind in ("EditControl", "TextControl", "ImageControl"):
                    with self.subTest(properties=properties, source="row", kind=kind):
                        cell = control(kind, "Search", "public cell")
                        for key, value in properties.items():
                            setattr(cell, key, value)
                        row = control("DataItemControl", "Account")
                        row.GetChildren.return_value = [cell, control("TextControl", "Visible row")]
                        expected = "Visible row" if secret else "public cell · Visible row"
                        self.assertEqual(core.row_cells(row, "Account"), expected)
                        if secret:
                            cell.GetValuePattern.assert_not_called()
                            cell.GetLegacyIAccessiblePattern.assert_not_called()
                            row.GetChildren.return_value = [cell]
                            self.assertEqual(core.row_cells(row, "Account"), "")


    def test_document_and_confirmation_privacy(self):
        cases = [({}, None, 0, False), ({"Name": "API key"}, None, 0, True),
                 ({"AutomationId": "api_key"}, None, 0, True), ({"HelpText": "PIN"}, None, 0, True),
                 ({"IsPassword": True}, None, 0, True), ({}, None, 0x20, True),
                 ({"HelpText": "PIN"}, "AutomationId", 0, True),
                 ({"Name": "API key"}, "HelpText", 0, True), ({}, "HelpText", 0, False)]
        modes = [("text", "DocumentControl", "richedit50w", None),
                 ("value", "EditControl", "edit", "public value"),
                 ("native", "EditControl", "edit", None),
                 ("typing", "EditControl", "edit", "public value"),
                 ("choice", "ComboBoxControl", "combobox", "public value"),
                 ("selection", "ListControl", "listbox", None)]
        for mode, kind, cls, value in modes:
            for properties, missing, style, secret in cases:
                if style and cls != "edit":
                    continue
                with self.subTest(mode=mode, properties=properties, missing=missing), ExitStack() as stack:
                    c = control(kind, "Search", value)
                    for key, data in properties.items():
                        setattr(c, key, data)
                    text = SimpleNamespace(DocumentRange=SimpleNamespace(GetText=Mock(return_value="public value")))
                    c.GetTextPattern.return_value = text if mode == "text" else None
                    c.GetSelectionPattern.return_value.GetSelection.return_value = [SimpleNamespace(Name="public value")]
                    if missing:
                        unavailable = PropertyMock(side_effect=RuntimeError("Metadata unavailable"))
                        stack.enter_context(patch.object(type(c), missing, unavailable, create=True))
                    stack.enter_context(patch.object(core, "_native", return_value=(101, cls)))
                    stack.enter_context(patch.object(core.win32gui, "GetWindowLong", return_value=style))
                    stack.enter_context(patch.object(actions.time, "sleep"))
                    native = stack.enter_context(patch.object(actions, "_wm_text", return_value="public value"))
                    if mode == "typing":
                        result = core._read_back(c, "public value", True, wait_s=0)
                    elif mode in ("choice", "selection"):
                        result = actions._readback(c, "public value")
                    else:
                        result = actions._ctrl_text(c)
                    if secret:
                        self.assertIn(result, (None, ""))
                        c.GetTextPattern.assert_not_called()
                        c.GetValuePattern.assert_not_called()
                        c.GetLegacyIAccessiblePattern.assert_not_called()
                        c.GetSelectionPattern.assert_not_called()
                        native.assert_not_called()
                    else:
                        self.assertIn("public value", result)


def live(executable, positions=False, privacy=False, readers=False):
    executable = Path(executable).resolve(strict=True)
    hwnd = core.win32gui.FindWindow(None, "PCC casos nativos")
    assert hwnd, "The existing native fixture is not open; do not launch or restore it here"
    pid = core.win32process.GetWindowThreadProcessId(hwnd)[1]
    actual = Path(core.process_path(pid)).resolve(strict=True)
    assert actual == executable, "Refusing an unrelated window"
    before_rect = core.win32gui.GetWindowRect(hwnd)
    before_placement = core.win32gui.GetWindowPlacement(hwnd)
    with patch.object(core, "grab", side_effect=AssertionError("Unexpected screenshot")), \
         patch.object(core.win32gui, "SetForegroundWindow", side_effect=AssertionError("Unexpected focus")), \
         patch.object(core.win32api, "SetCursorPos", side_effect=AssertionError("Unexpected pointer movement")):
        core._look(hwnd, "uia", 512)
    items = list(core._state[hwnd]["items"].values())
    reference = json.loads(executable.with_name("state.json").read_text(encoding="utf-8-sig"))
    for name in ("Fecha", "Volumen"):
        matching = [it for it in items if it.name == name]
        assert len(matching) == 1, (name, "missing or duplicate")
        assert matching[0].value == str(reference[name]), (name, matching[0].value, reference[name])
        assert core.identity_problem(matching[0]) is None, (name, "incorrect provider identity")
        print(f"{name}={matching[0].value}")
    links = [it for it in items if it.name == "Ayuda" and it.kind == "hyperlink"]
    assert len(links) == 1 and links[0].clickable, "Missing actionable child hyperlink"
    r = links[0].ctrl.BoundingRectangle
    l, t = before_rect[:2]
    assert links[0].rect == (r.left - l, r.top - t, r.right - l, r.bottom - t)
    assert r.width() > 0 and r.height() > 0
    assert core.win32gui.GetWindowRect(hwnd) == before_rect, "Fixture geometry changed"
    assert core.win32gui.GetWindowPlacement(hwnd) == before_placement, "Fixture state changed"
    print(f"Ayuda=hyperlink {r.width()}x{r.height()}")
    delta = core.changes(hwnd)
    assert "Fecha" not in delta and "Volumen" not in delta, delta
    if positions:
        cached_rect = core._state[hwnd]["rect"]
        l, t, r, b = cached_rect
        core._state[hwnd]["rect"] = (l, t, r + 1, b)
        try:
            fields = [it for it in items if it.name in ("Fecha", "Volumen")]
            for item in fields + links:
                expected_rect = item.rect
                assert core.live_rel(hwnd, item) == expected_rect, (item.name, "not reacquired")
                assert core.identity_problem(item) is None, (item.name, "identity changed")
        finally:
            core._state[hwnd]["rect"] = cached_rect
        assert core.win32gui.GetWindowRect(hwnd) == before_rect, "Fixture geometry changed"
        assert core.win32gui.GetWindowPlacement(hwnd) == before_placement, "Fixture state changed"
        print("native positions verification passed (cached resize only; real window unchanged)")
    if privacy or readers:
        public = [it for it in items if it.name == "Nombre"]
        protected = [it for it in items if it.name == "Clave"]
        assert len(public) == 1 and len(protected) == 1, "Missing privacy fixture controls"
        expected = reference["Nombre"].replace("\r", " ").replace("\n", " ").strip()[:80]
        assert public[0].value == expected, "Public edit value was lost"
        assert core.is_secret_field(protected[0]) and protected[0].value == "", "Protected value exposed"
        for name in ("Color", "Ciudad"):
            combo = [it for it in items if it.name == name and it.kind == "combobox"]
            expected = "" if reference[name] is None else str(reference[name]).strip()[:60]
            assert len(combo) == 1 and combo[0].value == expected, (name, "Public choice was lost")
        print("native edit privacy verification passed")
        if readers:
            expected = reference["Nombre"]
            actual = actions._ctrl_text(public[0].ctrl)
            assert (actual or "").strip() == expected.strip(), "Public document reader changed its value"
            assert "now contains" in core._read_back(public[0].ctrl, expected, True, wait_s=0, expected=expected)
            assert "now shows it" in actions._readback(public[0].ctrl, expected)
            assert actions._ctrl_text(protected[0].ctrl) is None
            assert core._read_back(protected[0].ctrl, "", True, wait_s=0) == ""
            assert actions._readback(protected[0].ctrl, "") == ""
            print("native confirmation privacy verification passed")
    print("live native control verification passed")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in (
            "--live", "--changes", "--positions", "--privacy", "--secrets", "--readers"):
        if sys.argv[1] == "--changes":
            suite = unittest.TestSuite([ValueControlsTests("test_changes_uses_same_readers"),
                                        ValueControlsTests("test_native_dates")])
            result = unittest.TextTestRunner(verbosity=0).run(suite)
            if not result.wasSuccessful():
                raise SystemExit(1)
        if sys.argv[1] == "--positions":
            suite = unittest.TestSuite([ValueControlsTests("test_native_field_reacquired_after_resize")])
            result = unittest.TextTestRunner(verbosity=0).run(suite)
            if not result.wasSuccessful():
                raise SystemExit(1)
        if sys.argv[1] == "--privacy":
            suite = unittest.TestSuite([ValueControlsTests("test_edit_and_document_privacy")])
            result = unittest.TextTestRunner(verbosity=0).run(suite)
            if not result.wasSuccessful():
                raise SystemExit(1)
        if sys.argv[1] == "--secrets":
            suite = unittest.TestSuite([ValueControlsTests("test_secret_metadata_partial"),
                                        ValueControlsTests("test_combo_and_row_privacy"),
                                        ValueControlsTests("test_edit_and_document_privacy"),
                                        ValueControlsTests("test_slider_tree_and_secrets"),
                                        ValueControlsTests("test_native_dates")])
            result = unittest.TextTestRunner(verbosity=0).run(suite)
            if not result.wasSuccessful():
                raise SystemExit(1)
        if sys.argv[1] == "--readers":
            suite = unittest.TestSuite([ValueControlsTests("test_document_and_confirmation_privacy")])
            result = unittest.TextTestRunner(verbosity=0).run(suite)
            if not result.wasSuccessful():
                raise SystemExit(1)
        live(sys.argv[2], positions=sys.argv[1] == "--positions",
             privacy=sys.argv[1] in ("--privacy", "--secrets"), readers=sys.argv[1] == "--readers")
        if sys.argv[1] == "--changes":
            print("native change comparison verification passed")
        if sys.argv[1] == "--secrets":
            print("native secret readers verification passed")
    elif len(sys.argv) != 1:
        raise SystemExit("Usage: test_value_controls.py [--live|--changes|--positions|--privacy|--secrets|--readers EXE]")
    else:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(ValueControlsTests)
        result = unittest.TextTestRunner(verbosity=0).run(suite)
        if not result.wasSuccessful():
            raise SystemExit(1)
        print("native control unit verification passed")
