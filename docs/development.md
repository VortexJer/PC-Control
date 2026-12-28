# Development

Tests, demo and measuring tools.

## Tests

The tests never touch your real apps: they use throw-away windows (off screen or on a hidden desktop) and a simulated Word. `test_cursor`
shows the orange cursor for a few seconds. Run them one by one:

```powershell
python tests/test_decide.py       # cost/quality rules
python tests/test_static.py       # no intrusive API calls in the package
python tests/test_background.py   # clicks and typing without focus
python tests/test_hidden.py       # hidden desktop: never on your screen
python tests/test_taskbar.py      # minimized + taskbar button: never on your screen
python tests/test_tuck.py         # when a new window is (not) sent behind
python tests/test_server.py       # MCP server end to end, with its safety rules
python tests/test_policy.py       # permission modes and categories
python tests/test_hook.py         # the permission hooks
python tests/test_cursor.py       # the orange cursor (shows it for a few seconds)
python tests/test_mark.py         # show(): the circle is above its window and goes away when that spot changes
python tests/test_resize.py       # moving / resizing the window mid-action
python tests/test_word.py         # Word: Claude's own insertion point (simulated Word)
python tests/test_input_share.py  # you and Claude working in the same app
python tests/test_modern_input.py # focused-target refusal, value-pattern fallbacks, preserved selections and drag limits (simulated controls)
python tests/test_richedit.py     # independent ranges, Unicode/line breaks, COM errors and no unsafe retry (simulated document)
python tests/test_focus_guard.py  # real visible app: 24 startup + 24 runtime activation/focus attempts; WinEvent observer
python tests/test_focus_safety.py # no acknowledgement => no mutation; partial hooks removed (simulated failures)
python tests/test_libreoffice_live.py # LibreOffice Writer/Calc/Math through UNO (skipped without LibreOffice)
python tools/visible_input_demo.py # visible real Win32 edits/canvas; nonactivating, ordinary window; foreground/focus events monitored
python tools/probe_modern_input.py notepad --exercise # visible disposable document in the installed modern Notepad
python tools/probe_modern_input.py mspaint --exercise # visible disposable bitmap; compares canvas pixels and reports the unsupported drag
python tests/test_drag.py         # drag / draw
python tests/test_menu.py         # menu entries pressed through accessibility
python tests/test_menu_real.py    # ... against a real Windows menu
python tests/test_more.py         # scroll, read, shortcuts, drop-downs, find and wait
python tests/test_excel.py        # Excel: read and write cells, formulas, save (skipped without Excel)
python tests/test_powerpoint.py   # PowerPoint: read and write slides, tables and notes (skipped without PowerPoint)
python tests/test_winui.py        # WinUI 3 apps (Paint, Notepad, Explorer): their content is listed, once
python tests/test_web.py          # the same on a real web page in Edge (skipped without Edge)
python tests/test_unnamed_field.py # fields and buttons without an accessible name still get an id
python tests/test_launcher.py     # a launcher whose window belongs to a child process: found, minimized, focus kept
python tests/test_identity.py     # what is re-verified before acting (mocks + a real Buy/Sell toggle)
python tests/test_fuzz.py         # 59 bad or odd inputs through the real protocol: clear answers, no crashes
python tests/test_cli.py          # install / uninstall / status / pause, the package rename and its migration
python tests/test_hidden_cleanup.py   # apps on the hidden desktop end with the session (shutdown, kill, leftovers of older versions)
python tests/test_guard_descriptor.py # every tool has an inherit/review decision for HOL Guard (fails when a new tool has none)
python tests/test_back_on_create.py # open_app(behind=true): at the very back, not minimized, no focus taken, fast
python tests/test_hang.py         # a call stuck inside another program (Firefox on a huge page) does not freeze the server
python tests/test_terminal.py     # terminals: type, key, read and look through the console; the right tab; never the terminal Claude Code runs in
python tests/test_steps.py        # steps: several actions in one call, stops on failure or permission
python tests/test_lifecycle.py    # the server exits with Claude Code (EOF or abrupt death), whether launched as a module or as pc-control-mcp
python tests/test_hygiene.py      # license, README, no personal data
```

### HOL Guard

[HOL Guard](https://github.com/hashgraph-online/hol-guard) lists PC-Control in `contributions/mcp-servers/mcp.pc-control.json` (in its repository): which
tools it should ask about (`review`) and which it can let through (`inherit`). When a tool is added here that list goes stale, so it is generated from
the live server. The one decision per tool lives in `tools/guard_descriptor.py`; a new tool is `review` until it is classified there, and
`tests/test_guard_descriptor.py` fails until it is.

```
python tools/guard_descriptor.py --guard-repo PATH_TO_HOL_GUARD            # show what would change
python tools/guard_descriptor.py --guard-repo PATH_TO_HOL_GUARD --check    # exit 1 if it is out of date (release checklist)
python tools/guard_descriptor.py --guard-repo PATH_TO_HOL_GUARD --write    # update it and run Guard's own trust check
```

It only rewrites the tool list, the "keep ... on review" sentence and the pinned version. It never opens a pull request: sending the change to
Guard is a human decision.

## Demo

`python tools/demo.py` opens a small test window on your screen (it does not take the focus) and shows, with Claude's orange
cursor and a caption for each step: picking in a drop-down, scrolling, finding an entry out of view and clicking it, a shortcut run
through the app's menu, and reading the whole text. Then it closes the window.

## Diagnostics

`python tools/token_bench.py [other_checkout]` runs a fixed scenario through the MCP protocol and counts the tokens of the tool
definitions and of every answer (needs `pip install tiktoken`), to compare two versions before and after a change.

`python tools/input_monitor.py out.log stop.flag` logs focus changes, new windows, the desktop that receives input, mouse clipping and
capture, so you can check that PC-Control never takes your focus or input.
