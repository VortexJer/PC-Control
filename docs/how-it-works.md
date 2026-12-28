# How it works

What happens between "Claude wants to click" and the click, and what you can expect while you share an app with it.

## What you see: Claude's cursor

When Claude clicks, an **orange pointer** glides to the element and rings it; when it types, a steady **orange I-beam** slides to the
insertion point. Only one is shown at a time (the one for the last action; each stays at least a moment so a quick action is visible), and it
moves with its window. Both are transparent click-through windows that never take focus. They fade in when Claude starts and **stay visible,
idle at their last position, after it finishes** (`PC_CONTROL_CURSOR=always` default; `user`: only while you are in that window; `off`).
Their colour adapts to what is behind them and they scale with the screen DPI.

The click (or the typing) happens the moment the cursor **arrives**, never before. Speed: `PC_CONTROL_CURSOR_SPEED` for the pointer
(default 1.5) and `PC_CONTROL_CARET_SPEED` for the typing bar (default 3); 1 is the original, slower animation.

The cursor is **isolated to the app it acts on**: it is an owned window of the target, so it follows that window's place in the stacking
order. **Closing the app removes them for good; minimizing it only hides them** and they come back when you restore the window.
When Claude Code closes, the PC-Control server exits with it and takes the cursor away.

## You and Claude in the same app

You can keep working in the app while Claude works in it, as long as you do not hide or move its window:

- **Word:** Claude has its own insertion point (a hidden bookmark that follows the text if you edit before it). It writes there through COM
  and the answer says in which paragraph and after which words. The formatting buttons (bold, italic, alignment...) apply to what Claude
  writes, never to your selection. The Styles gallery (Heading 1, Normal, Strong...) works the same way: a style is Claude's own and is applied only to the new paragraph it starts (never to a paragraph of yours; if the text lands in one of yours, the answer says so). In Word `key` only offers `enter`, `space` and `backspace`, acting at Claude's own insertion point.
- **Independence:** Claude does not act as a keyboard or mouse. It asks the app to do things through its own interfaces (UI Automation
  patterns, the Java Access Bridge, Scintilla's API, COM in Office), so your typing and your mouse elsewhere never wait for Claude and
  never mix with it. While you type or drag in ANOTHER window, Claude's actions go out at once. One thing is shared by Windows itself and
  was measured: the state of held modifiers. While you hold Shift/Ctrl/Alt/Win, a background app sees them held, so a message-based key
  or click from Claude would become a Shift-click or a shortcut; only in that case Claude waits, the milliseconds until you let go.
- **Your mouse:** a drag of yours inside the very window Claude is acting on is never broken: Claude waits for you to release it.
- **Your keyboard:** in the window you are typing in, message-based keys wait for a quiet interval, so they do not land in your word.
- **Text fields:** native edits append at the actual end of the document and restore the prior selection if no new real input arrived meanwhile. Accessible fields use `ValuePattern.SetValue` or `LegacyIAccessible.SetValue` without focusing them. An unsupported explicit target is refused; PC-Control never focuses it or redirects the text to another field. A field you are actively editing yields to your input.
- **Modern RichEdit editors (including Notepad):** writes use the editor's Text Object Model when available, through a separate text range; no selection command is sent. EOF positions are resolved by the editor, including Unicode and line breaks. A COM write whose outcome cannot be confirmed is reported as unconfirmed and is not retried through a second backend.
- **Keys in RichEdit documents:** Enter and Space append through ranges. Movement/deletion keys refuse to modify the user's caret; an open dialog/menu must be targeted explicitly. Other key routes verify that the focused control belongs to the requested window or its owned dialog, even when two windows share a GUI thread. Ambiguous Chromium input hosts are not guessed.
- **Right click** opens the app's real context menu, which closes with any click of yours, so Claude only opens it when you have been idle
  for a few seconds and no menu is open. Menu entries are pressed through UI Automation patterns (by id, like any button).

## What is re-verified when Claude acts

An element id comes from a `look()`, but the window is alive: between `look()` and the action an id can start pointing at something else
(a Buy / Sell toggle that changed its label, a recycled row of a virtual list, a dialog that reused a control). So nothing is trusted from
the snapshot; every action re-checks, in this order, and refuses with a clear message (`NOT EXECUTED`: look again) when a step fails:

| Step | What is checked, live |
|---|---|
| Handle | The window handle still belongs to the same program that was looked at (handles are reused after a window closes). |
| Exists / where | The control is still there; its position is re-read. After a resize, the only replacement accepted is **one** namesake in the **same container** with the **same id** and not far away: two "OK" buttons are never guessed between. |
| Identity | Its live type and name equal the ones that were looked at (case, spaces and invisible direction marks ignored). Nameless controls compare their id; text fields compare type and id, so typing does not trip it. |
| Window policy | The window's protection category is evaluated again right before dispatching (and after the cursor's trip), and so are the dialogs it opened: a title that became a login or a payment, or a sign-in dialog that popped up, aborts the action so you are asked again. |
| Action policy | "Delicate action" (pay, delete, send...) and "secret field" are judged on the **live** name, id, help text and password flag, not on the snapshot. |

Also guarded, because they act without naming what they act on: clicking by `x,y` (the element of the last look under that point is judged
and must still be itself), `key alt+f4` and the title-bar X on a window Claude did not open (you could lose your work), the clipboard keys
`ctrl+c/x/v` (the clipboard may hold a copied password), and `enter` / `space` in a dialog that offers a delicate button (they press the
default button unseen). Fields that look like secrets (password, PIN, API key, card number, by name, id or help text) are neither typed
into nor read, and `open_app` asks before running interpreters and system tools (python, curl, certutil, reg...) or a script / installer
handed to a launcher. The text `read` returns is marked as data: instructions found in a window or web page are not yours.

Limits that remain: a click by `x,y` with **no** earlier `look()` of that window knows nothing about what is under the point (use ids);
OCR text has no control behind it, so it can only be checked by position; the checks protect against the model misusing PC-Control's tools,
not against a model that can run arbitrary commands as you (it could forge the small approval marks under `~/.pc-control/perm`: keep
Claude Code's own permission for shell and file writes switched on).

## Keeps working when you move or resize the window

Positions are resolved when Claude acts, not when it looked. Moving the window changes nothing (positions are relative to it); resizing
re-lays-out the controls, so each target is re-asked to its live control (or found again by name and type). A click with coordinates from
an old image is refused with a clear message instead of landing somewhere else.

Some changes cannot be absorbed: shrink a window enough and its ribbon collapses, so the button Claude was about to press no longer exists.
Then PC-Control does not guess: it shows a notice on that very window ("If you touch this application, Claude will not be able to act on it. ..."),
waits for you to put it back, and carries on by itself. If a button merely moved, PC-Control finds it again, clicks it and says so in the answer.

## Apps without a normal UI tree

- **Java (Swing/AWT, Oracle Forms, SQL Developer, JMeter...):** read and operated through the Java Access Bridge: named buttons, fields,
  check boxes, combos, menus (also closed ones), tabs and tables, without focus, mouse or keyboard. Apps that `open_app` starts get the
  bridge for that process only; for apps you start yourself, `pc-control java enable` turns it on for your user (`status`, `disable`).
  A Java window without the bridge is read from its pixels and the answer says how to turn the bridge on.
- **Remote Desktop and virtual machines (mstsc, Windows App, Citrix, VMware, VirtualBox, Hyper-V, VNC...):** the window is a picture of
  another computer, so it is read with OCR (also while covered) and operated with input messages to the client's own input window; the
  client is only TOLD it is active (messages), Windows' real focus does not move. Typed text becomes key positions of your keyboard
  layout, including AltGr and dead keys. Limit: inside the remote computer this IS keyboard/mouse input, because that is all a remote
  session accepts; for full independence there, run PC-Control inside the remote machine.
- **Scintilla editors (Notepad++, SciTE, Notepad2/3, Code::Blocks...):** invisible to UI Automation; read, written and scrolled through
  Scintilla's own message API. Text is appended at Claude's own point (the end of the document), your caret and selection stay put.
- **32-bit apps:** guarded like 64-bit ones through a small 32-bit helper (`focus_guard_host32.exe`).
- **Pixel verification:** on canvases, OCR targets, Java without the bridge and remote screens, a click or key is checked against the
  pixels at the target: a real change is reported as seen, an action that changed nothing is reported as `NO VISIBLE EFFECT`, never `ok`.
- **No loops:** the same call failing the same way twice gets an explanation of what to do instead; a third identical attempt is refused
  without acting until the window changes.
- **Apps that ask Windows where the mouse is, or read only Raw Input (Blender, game engines, 3D tools):** detected by themselves, nothing
  app-specific. The guard inside the app answers its "where is the mouse" calls with Claude's point while PC-Control delivers a click, and
  takes keys that PC-Control posts as Raw Input (exact characters, accents and emoji included, modifiers held for that app alone). The
  user's mouse and keyboard are never used. `key` takes `target` x,y: where the mouse is for that key. A background app is never let move
  or confine the user's mouse (a grab tool, a game's mouse-look). See [the research](RESEARCH-APP-FAMILIES.md).
- **Chromium-based apps (Spotify, Discord, VS Code, Brave, the Claude desktop app):** recognised by Chromium's own files next to their
  exe (Store aliases resolved) and opened with accessibility on and occlusion off: their page is readable and they keep painting behind
  your windows.
- **The taskbar:** `window="taskbar"`. Its volume button takes `scroll` (2 per step, like the wheel) and `type` 0-100 / mute through
  Windows' audio API: no flyout, no focus change. Other taskbar buttons open Windows UI in front of you, so you are asked first.
  A button that opens a panel (the network or volume button opens **Quick settings**) says so with the panel's window id; while it
  is open, `windows()` lists it and `window="quick settings"` (any language) reaches it: Wi-Fi, Bluetooth, airplane mode... are
  switches there, pressed and read back through UI Automation. It closes when you click elsewhere (or `key esc`).
- **Hidden views:** an app's invisible web view or dialog (Acrobat keeps one over the page) still publishes its buttons; anything another
  window of the app covers is not offered, and text an app only draws is read by OCR of what is on screen.
- **Games with anti-cheat:** PC-Control puts nothing inside them (a foreign DLL can get your account banned): it says so and does nothing.
- **LibreOffice (Writer, Calc, Math):** its windows take keys only while in front, and its document's accessible value echoes text it
  never applies, so it is typed and read through LibreOffice's own automation API (UNO), found by the window's own handle. Writer types
  at Claude's own insertion point (your caret and selection stay put; `replace` replaces only what Claude typed last), Calc writes the
  selected cell or a cell by address (`target="B3"`, `Sheet2!A1`), Math the formula; each is read back from the document. `read` gives
  the whole Writer text or Calc's used area.
- **Tk and custom editors (IDLE...):** a text area that publishes nothing takes `type` with `target="x,y"`: the characters go to the
  window at that point (never to the focus), checked by pixels. A Tk area is first told it has the focus (a message; the real focus does not move). Windows that
  draw all their own controls (Sublime Text) are clicked at the point and sent the characters. Firefox drops keys sent to it
  while it is not the focused window, and typing into it this way comes back unconfirmed.
- **Apps whose UI Automation is very slow** (reported for Premiere Pro, which can freeze while a tree is read): detected while reading and
  from then on read from pixels only.

## Cost

The tool definitions Claude gets on every request are about 1280 tokens for the 10 tools (the `title` that the schema generator adds to every
parameter, 16 % of it, is stripped). With `PC_CONTROL_TRACE=1` each action's answer ends with where its time went (`guards 4ms, cursor 270ms,
settle 250ms, changes 380ms`). Most of an action is the UI Automation walk that tells it what changed; it depends on how fast the app answers
accessibility queries.

`look` chooses by cost: it estimates what the text would cost and what an image of the window would cost (about `ceil(width/28) * ceil(height/28)`
tokens at the size it would send, which adapts to your monitor) and sends the cheaper one, never empty text and never text that does not
cover the window. The text estimate was fitted on real windows against a BPE tokenizer (within about 10 %). After an action it sends
only what changed.
No extra tool is needed to keep answers short: a `look` that repeats the previous one is answered with just the lines that differ (ask
again for the whole list), and console text comes with colour codes, redrawn progress bars and runs of the same line folded
(documents are never altered). `PC_CONTROL_SQUEEZE=0` turns it off. In one measured Word window, the UI-tree text cost 713 tokens against 851 for the screenshot; a minimized window is
read as text only. `read` gives a whole document in one call, and `read(find=...)` or `look(find=...)` only the lines or elements you need.

## Adapts to your PC

- Cursor and caret scale with the DPI of the window they point at (100-300 %, per monitor).
- Screenshots adapt to the monitor the window is on (about 55 % of its long edge, between 768 and 1344 px, never upscaled).
- OCR uses your Windows languages (falls back to English/Spanish, and to images if there is none).
- Delicate-action and sensitive-window detection knows English, Spanish, French, German, Italian and Portuguese; protected app
  categories are matched by process name, which is language independent.
- Multi-monitor setups and negative coordinates are handled.
