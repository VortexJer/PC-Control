"""Sparse accessible windows stay readable without pixels; explicit UIA never captures."""
import os
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pc_control import core


cases = [
    ("uia", 1, True, "uia", 0),
    ("auto", 1, True, "uia", 1),
    ("uia", 1, False, "uia", 0),
    ("auto", 1, False, "uia", 1),
    ("uia", 0, False, "none", 0),
    ("auto", 0, False, "none", 1),
    ("uia", 4, True, "uia", 0),
    ("auto", 4, True, "uia", 1),
    ("image", 1, True, "none", 1),
]

for mode, count, clickable, expected, captures in cases:
    items = []
    for index in range(count):
        kind = "edit" if clickable else "text"
        item = core.Item(kind, f"Readable control {index}", (10, 10 + index * 40, 200, 40 + index * 40),
                         clickable=clickable)
        item.value = "Readable value" if clickable else ""
        items.append(item)
    with patch.object(core.win32gui, "GetWindowRect", return_value=(0, 0, 500, 300)), \
         patch.object(core.win32gui, "GetWindowText", return_value="Own sparse fixture"), \
         patch.object(core.win32gui, "IsIconic", return_value=False), \
         patch.object(core, "surface", return_value="native"), \
         patch.object(core, "slow_uia", return_value=False), \
         patch.object(core, "grab", return_value=None) as capture, \
         patch.object(core, "tree", return_value=items), \
         patch.object(core, "window_pid", return_value=123), \
         patch.object(core, "_state", {}):
        result = core._look(123, mode, 512)
        assert result["mode"] == expected, (mode, count, clickable, result)
        assert capture.call_count == captures, (mode, capture.call_count)
        if expected == "uia":
            assert "Readable control 0" in result["text"], result
            assert result["tokens"] > 0, result
            assert len(core._state[123]["items"]) == count
            if clickable:
                assert "Readable value" in result["text"], result
        if mode == "uia":
            assert "capture not available" not in result.get("note", ""), result

print(f"sparse tree verification passed ({len(cases)} cases, no real windows)")
