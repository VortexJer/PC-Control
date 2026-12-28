# Installing, updating and removing

The short version is in the [README](../README.md#install). This is everything the commands touch.

**What `pc-control install` changes, and nothing else** (all of it is recorded, so `uninstall` removes exactly that):

| Step | Where |
|---|---|
| Registers the MCP server as **PC-Control** (tools `mcp__PC-Control__*`) | `claude mcp add` (scope `user` by default) |
| Writes the usage skill | `~/.claude/skills/pc-control/SKILL.md` |
| Adds a short managed block pointing to the skill | `~/.claude/CLAUDE.md` (between `<!-- pc-control:begin ... -->` and `<!-- pc-control:end -->`) |
| Registers the permission hooks (`PreToolUse`, `PermissionRequest`) | `~/.claude/settings.json` (backed up once to `settings.json.pc-control-bak`) |
| Keeps a record of all of the above | `~/.claude/pc-control-install.json` |
| Copies of the launcher and of the native focus guard, so an update works while sessions are open | `~/.pc-control/bin`, `~/.pc-control/native` |

Options: `--mode follow|auto|ask|strict|bypass` (default `follow`, see [Permission modes](permissions.md#permission-modes)),
`--scope user|project|local`, `--allow-reads` (let `windows` and `look` run without asking). `pc-control reinstall` repeats the
install with the options recorded last time; `pc-control uninstall --keep-data` keeps the `~/.pc-control` data folder.

**From a clone** (for development): `git clone https://github.com/VortexJer/PC-Control.git`, then run `install.ps1` in it
(options `-Mode`, `-AllowReads`, `-Editable`, `-Client codex`); `update.ps1` and `uninstall.ps1` (`-KeepData`, `-KeepPackage`) do the
same as the commands above.

**Web pages:** if Claude in Chrome or Codex in Chrome is connected, `open_app` with a web address opens it in the background
through that extension and the same tools (look, click, type, key, scroll, read) work on the `tab:ID` window it returns. No extra
tools; without the extension, or in `ask`/`strict` mode, the address opens as before. `PC_CONTROL_WEB=0` turns it off.

**Other agents:** `pc-control install --client antigravity` (or `gemini`, `cursor`, `opencode`, `windsurf`, `vscode`,
`claude-desktop`, `qwen`, `kiro`) adds one entry to that app's MCP file and keeps a copy of the previous one; `uninstall --client`
removes only that entry. Each has its own cursor colour and name. A file with comments is not rewritten: you get the lines to paste.

**Codex:** `pc-control install --client codex` registers the server with `codex mcp add`, installs the skill in
`~/.agents/skills/pc-control` and a managed block in `$CODEX_HOME/AGENTS.md`. Permission requests reach you through MCP elicitation
(if Codex cannot show one, the action is refused). Its tools are registered pre-approved in Codex (`default_tools_approval_mode =
"approve"`): with `approval_policy = "never"` Codex rejects every MCP tool that needs approval, so PC-Control's own mode decides
instead. Only user scope; `--allow-reads` is Claude-only. Both clients can be installed at
once; uninstalling one keeps what the other needs.

**Native focus guard:** included in the package (x64, ARM64 and x86 binaries; no compiler needed). The ARM64 build is cross-compiled
and has not been run on ARM hardware.

**Older versions:** `pc-control update` works from any earlier version, including the first one (`pcsight`) and installs made before
the package was renamed from `pc-control` to `claude-pc-control` (0.6). It removes whatever an older version left behind (server,
skill, CLAUDE.md block, hooks, `ask` rules for PC-Control's tools) and only that.

## Update

From **any** version you have, to the latest release:

```powershell
pc-control update
```

It keeps your settings, removes what older versions left behind and updates Claude Code and Codex if both are installed. It works with
sessions open: they keep their version until you open a new session. (Sessions of a version older than 0.8.4.6 are stopped once,
because Windows cannot replace the launcher they run; they reconnect when used.) The update itself never needs changing: it only
installs the new release and lets the NEW code configure itself. Only releases published on PyPI are installed automatically; there is no fallback to the unsigned `main` branch.

If your version is so old that it has no `update` command, this works from any of them:

```powershell
pip uninstall -y pc-control pcsight
pip install --upgrade claude-pc-control
pc-control reinstall
```

## Uninstall

```powershell
pc-control uninstall
pip uninstall -y claude-pc-control
```

`pc-control status` says whether it is installed, connected and paused; `pc-control pause` / `pc-control resume` is the kill switch.
