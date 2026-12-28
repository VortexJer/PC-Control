# Tested apps and known limits

What was checked on real apps, and what does not work.

## Tested with

"verified" = checked on the real app by a test in `tests/` or hands-on through the server (date), with your focus, mouse and keyboard
untouched. "limits" = what does not work there and is reported as such, never as success.

| App | Kind | Status | How |
|---|---|---|---|
| Word, Excel, PowerPoint | Office (COM) | verified | `test_word.py`, `test_excel.py`, `test_powerpoint.py` |
| Notepad, Calculator, Paint, Settings, Photos | Win32 / Store apps | verified | `test_store_focus.py` |
| Edge / Chrome pages | Chromium | verified | `test_web.py` |
| Brave | Chromium | verified 2026-11-22 | hands-on: page read, link clicked, back button; `alt+left` delivered without visible effect (reported) |
| Spotify | Chromium (CEF) | verified 2026-11-22 | hands-on: search typed, results read, play (hover-only button) and pause |
| VS Code | Electron | limits | hands-on 2026-11-22: opens readable, menus and status bar; typing into its editor is refused (no writable value) |
| LibreOffice Writer, Calc, Math | VCL (UNO) | verified | `test_libreoffice_live.py` (typed and read back, Calc cell by address, opened behind) |
| Blender | Raw Input / reads the cursor | verified | `test_rawinput_live.py` (select, delete/undo, rename with accents and emoji, Text Editor) |
| Adobe Acrobat Reader | CEF + custom | verified 2026-11-22 | hands-on: PDF text read (OCR of screen), search box, scroll; zoom shortcut without visible effect (reported) |
| Adobe Premiere Pro / After Effects | Adobe | not tested | needs an Adobe account; protected by the slow-tree guard |
| Windows Terminal, cmd, PowerShell | Terminals | verified | `test_terminal.py` |
| Java (Swing, Oracle SQL Developer, JMeter) | Java Access Bridge | verified | `test_java_live.py` |
| Remote Desktop | Pixels | verified | `test_rdp_live.py` |
| Taskbar (volume) | Shell | verified | `test_taskbar_target.py` |
| Games with anti-cheat | - | refused by design | `test_anticheat.py` |

Earlier releases were also driven, by Claude and by a cheaper model (Haiku) as a test user, in KiCad, OBS Studio, RStudio, Git GUI,
Character Map, Windows Media Player and Clock.

The full matrix of **37 installed apps** driven through the server (route the classifier picked, look/read/scroll, and click/type
actions checked by reading the app back) is in [docs/APP-MATRIX.md](APP-MATRIX.md), with the limits it found. Rerun it with
`python tools/app_matrix.py run apps.json --out report.md`.

## Known limits

- A browser or Electron app that is minimized hides its page: PC-Control says so instead of answering "not found". Browsers opened with `open_app` are placed behind your windows for that reason.
- Excel, Word and PowerPoint are reached through COM from their own window: Claude writes cells by address and text at its own insertion point, never through your selection. While you are editing a cell Excel refuses COM calls; PC-Control retries for a few seconds and then says so. Save (`ctrl+s`, or `ctrl+g` in a Spanish Office, where `ctrl+s` is underline) only works for files that already have a name.

- Shortcuts work only where the app exposes them as a command (a classic menu, a menu entry or element with that shortcut, or a text box). Modern menus (WinUI, WPF) only exist while open, so they are searched only for apps on the hidden desktop: opening them on your desktop could take the focus.
- Windows running as administrator cannot be read from a normal process (Windows blocks it).
- Modern Store/XAML apps (Calculator, Paint, Settings) may ignore background mouse messages. For buttons, PC-Control can use UI Automation patterns. These patterns are app-provided and are not a universal focus-isolation guarantee. The modern Paint canvas ignores background drags: PC-Control now refuses that unsupported operation instead of reporting a successful stroke. Other canvases still require visual verification.
- Some apps ignore "start minimized". A native, thread-specific CBT guard now vetoes programmatic activation/focus changes in compatible target threads, rather than restoring focus after it was stolen. It distinguishes top-level windows sharing a process, while allowing their own dialogs and user activation. A temporary, thread-specific message hook confirms delivery with a tagged `WM_NULL` heartbeat; it inspects no keyboard/mouse contents and is removed immediately. Startup GUI-queue initialization, new broker processes, protected apps and architecture differences still limit coverage; this is not a universal guarantee for every app.
- Chromium browsers and Chromium-based apps expose the page contents only while their accessibility support is on: `open_app` starts them with it; one you started yourself may show only its own controls until it is restarted by `open_app`.
- Shortcuts in apps with no menu entry for them are delivered as keys inside the app; some apps act on keys only while they are in front (Acrobat's zoom, a browser's back): the answer then says there was no visible effect. Web fields are filled through UI Automation (no focus), and web buttons and checkboxes are pressed the same way.
- Apps without an accessibility tree rely on OCR; apps that draw everything themselves (some games) may need images. On an image,
  the numbered marks are the app's elements and the lines OCR read; a button that is only an icon has no mark and is clicked by `x,y`.
- Editors that publish no writable field (VS Code, web editors) are typed into by clicking a point and sending characters to the page: reported as unconfirmed until read back. PyCharm's editor is still refused. A write that comes back unconfirmed is never retried by itself.
- Store apps (Calculator, Clock, Settings) do not draw their content while the display is off, or while they are minimized or
  covered: they are suspended until visible.
- Notepad++ 8.9 refuses the guard DLL: PC-Control does not start it guarded and says so.
- A minimized window is read through its UI tree only: no screenshot, no scrolling, no clicks by coordinates (it would have to be shown).
  Open it from the taskbar when that is needed.
- Store (UWP) apps cannot run on a hidden desktop.
- Background `WM_CHAR` typing is not accepted by every app. Targeted typing uses native editor messages or writable accessibility value patterns, including the modern Notepad editor. Fields that expose neither are refused rather than focused.
- Protected/incompatible target processes may refuse the native hook. Guarded actions then refuse instead of silently using an unprotected fallback. Startup aliases that hand off to another process require monitoring and are not guaranteed race-free. The visible tests record transient foreground/focus events as well as final state.

The [input limitations audit](INPUT_LIMITS.md) records what was fixed, what was tested in real visible windows, and what remains unsupported. It does not claim independent input support in every Windows application.
