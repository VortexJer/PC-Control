"""Typing into a Chromium page (VS Code, web editors): characters in order, Enter as a key, never into the user's window or a
password field. No window is opened: the Windows calls are replaced."""
from unittest.mock import patch

from pc_control import core

sent = []
secret = core.Item("edit", "Password", (0, 0, 50, 50))
with patch.object(core.win32gui, "GetWindowRect", return_value=(0, 0, 800, 600)), \
        patch.object(core.win32gui, "PostMessage", side_effect=lambda h, m, w, l: sent.append((h, m, w))), \
        patch.object(core, "chromium_input", return_value=99), patch.object(core, "_post_click", return_value="mouse") as click, \
        patch.object(core.time, "sleep"):
    with patch.object(core, "user_in", return_value=False):
        out = core._page_type(1, "a\nñ", (100, 100))
        chars = [(m, w) for h, m, w in sent]
        assert out.startswith("ok") and click.call_args.args == (1, 100, 100), out
        assert chars == [(0x102, ord("a")), (0x100, 0x0D), (0x101, 0x0D), (0x102, ord("ñ"))], chars
        sent.clear()
        core._state[1] = {"items": {1: secret}}
        try:
            with patch.object(core, "is_secret_field", return_value=True):
                assert core._page_type(1, "x", (10, 10)).startswith("did not type") and not sent
        finally:
            core._state.pop(1)
        sent.clear()
        core.post_chars(5, "a\U0001F600")                      # an emoji is two UTF-16 units, not one value beyond 16 bits
        assert [w for h, m, w in sent] == [ord("a"), 0xD83D, 0xDE00], sent
        sent.clear()
    with patch.object(core, "user_in", return_value=True):
        assert core._page_type(1, "x", (100, 100)).startswith("did not type") and not sent
print("PASS page typing")
