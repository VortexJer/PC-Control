<p align="center"><img src="https://raw.githubusercontent.com/VortexJer/PC-Control/main/docs/pc-control-cover.png" alt="PC-Control: Claude uses your Windows apps in the background, you keep your mouse"></p>

<p align="center">
  <a href="https://pypi.org/project/claude-pc-control/"><img alt="PyPI" src="https://img.shields.io/pypi/v/claude-pc-control?style=flat-square&color=ff6a00&label=pypi"></a>
  <img alt="Windows 10 and 11" src="https://img.shields.io/badge/Windows-10%20%C2%B7%2011-1d2330?style=flat-square">
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-1d2330?style=flat-square">
  <img alt="MIT licence" src="https://img.shields.io/badge/licence-MIT-1d2330?style=flat-square">
</p>

<p align="center">
  <a href="#install"><b>Install</b></a> ·
  <a href="#what-you-can-ask-for">What you can ask for</a> ·
  <a href="#you-decide">Permissions</a> ·
  <a href="#tested-with">Tested apps</a> ·
  <a href="#documentation">Documentation</a>
</p>

PC-Control is an MCP server that lets **Claude Code**, **Codex** and other agents read and operate the apps on your Windows PC. It talks to each app through its own interfaces instead of taking your mouse and keyboard, so you can keep working while it does.

<p align="center"><img src="https://raw.githubusercontent.com/VortexJer/PC-Control/main/docs/demo.webp" alt="An orange pointer goes down a column of Excel, writing a formula in each cell and then the total" width="860"></p>
<p align="center"><sub>PC-Control filling in a real Excel sheet that was off screen the whole time. The orange pointer is Claude, drawn where each action landed.</sub></p>

## Install

You need Windows 10 or 11, 64-bit Python 3.10+, and Claude Code or the Codex CLI. In PowerShell:

```powershell
pip install claude-pc-control
pc-control install                      # for Codex: pc-control install --client codex
```

Open a **new** session and ask *"what do I have open in Word?"*.

It also installs into Antigravity, Gemini, Cursor, OpenCode, Windsurf, VS Code, Claude Desktop, Qwen and Kiro with `--client NAME`. [What the installer changes](https://github.com/VortexJer/PC-Control/blob/main/docs/install.md).

## What you can ask for

- *"Read this PDF I have open and tell me what it says about refunds."*
- *"Fill in the Total column in the spreadsheet."*
- *"Put this paragraph in my Word document, as a Heading 2."*
- *"Search for that album in Spotify and play it."*
- *"Where do I click to change the margins?"* It circles the button on your screen and waits for you.

## Why it feels different

- **Your mouse stays yours.** No focus stealing, no cursor jumping. You see what Claude is doing through its own orange cursor.
- **You can share an app.** In Word, Claude has its own insertion point and never writes over your selection.
- **It checks before it clicks.** Between looking and acting, a button can change. PC-Control looks at the live control again and refuses if it is no longer the same one.
- **It says when something did not work.** An action with no visible effect is reported that way, not as a success.
- **It is cheap to run.** Each window is sent as text or as an image, whichever costs fewer tokens. After an action, only what changed.

## What an action looks like

You ask for the total. The agent writes in the cell and gets back what the sheet shows now, not just "done":

```
type  D7  =SUM(D2:D6)
→ ok (Excel through COM: D7 of «Sheet1» now shows «335.35»)
```

If it goes wrong, it says so: `WARNING: the formula gives an error`, or `did not type`, with the reason.

## You decide

By default PC-Control follows the permission mode of your agent. Windows such as password managers, banking, terminals and mail are **protected**: you get a question, and the model cannot answer it for you.

| Mode | In short |
|---|---|
| `follow` (default) | As careful as your agent's own mode |
| `auto` | Asks only for protected windows |
| `ask` | Asks for every window |
| `strict` | Like `auto`, and acts only on the apps you list |
| `bypass` | No questions |

`pc-control pause` stops everything at once; `pc-control resume` brings it back. [All the detail about permissions](https://github.com/VortexJer/PC-Control/blob/main/docs/permissions.md).

## Tested with

| App | |
|---|---|
| Word, Excel, PowerPoint | ✅ |
| LibreOffice Writer, Calc, Math | ✅ |
| Notepad, Calculator, Paint, Settings, Photos | ✅ Drawing on Paint's canvas is not supported |
| Edge, Chrome and Brave pages | ✅ |
| Spotify, Acrobat Reader, Blender | ✅ |
| Windows Terminal, cmd, PowerShell | ✅ Always asks first |
| Java apps, Remote Desktop | ✅ |
| VS Code | ◐ Readable; typing in the editor is limited |
| Premiere Pro, After Effects | Not tested |
| Games with anti-cheat | Refused on purpose: it could get your account banned |

37 apps were driven in total. [How each one was tested, and the known limits](https://github.com/VortexJer/PC-Control/blob/main/docs/tested-apps.md).

Two limits worth knowing first: apps running **as administrator** cannot be reached, and a **minimized browser** hides its page.

## If something goes wrong

- **The agent does not see the tools.** Open a new session after installing. `pc-control status` tells you whether it is connected.
- **It cannot reach a window.** If that app runs as administrator, close it and open it normally.
- **It reads a browser as empty.** Restore it: a minimized browser hides its page.
- **It asks too often, or too little.** Change the [mode](#you-decide).
- **You want it to stop right now.** `pc-control pause`.

## Update and uninstall

```powershell
pc-control update                       # from any version; keeps your settings

pc-control uninstall                    # removes only what it added
pip uninstall -y claude-pc-control
```

`pc-control status` tells you whether it is installed, connected or paused.

## Documentation

| | |
|---|---|
| [How it works](https://github.com/VortexJer/PC-Control/blob/main/docs/how-it-works.md) | The cursor, sharing an app, the checks before each action, special apps, cost |
| [Tools](https://github.com/VortexJer/PC-Control/blob/main/docs/tools.md) | What each MCP tool does |
| [Permissions](https://github.com/VortexJer/PC-Control/blob/main/docs/permissions.md) | Modes, protected windows, terminals |
| [Tested apps and limits](https://github.com/VortexJer/PC-Control/blob/main/docs/tested-apps.md) | Evidence for the table above |
| [Installing](https://github.com/VortexJer/PC-Control/blob/main/docs/install.md) | What changes on your PC, options, older versions |
| [Development](https://github.com/VortexJer/PC-Control/blob/main/docs/development.md) | Tests and measuring tools |

## Security

It is a local server and opens no network port. Report vulnerabilities privately through **Security → Report a vulnerability**; see [SECURITY.md](https://github.com/VortexJer/PC-Control/blob/main/SECURITY.md).

PC-Control lets an AI operate your computer. The permission system lowers the risk but does not remove it: check what you allow and keep backups. It comes with no warranty, and the author is not responsible for what a model does through it.

## License

MIT
