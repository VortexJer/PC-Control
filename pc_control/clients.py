"""Other MCP clients (Antigravity, Gemini CLI, Cursor...): each keeps its servers in a JSON file of its own. `install` adds ONE
entry to it, `uninstall` removes only that entry; the rest of the file is kept, with a copy of the previous version next to it.
Claude Code and Codex have their own modules (they have a command line for it)."""
import glob
import json
import os

from . import cli


def _home(*parts):
    return os.path.join(os.path.expanduser("~"), *parts)


def _roaming(*parts):
    return os.path.join(os.environ.get("APPDATA") or _home("AppData", "Roaming"), *parts)


def _claude_desktop():
    """The Store (MSIX) build sees its OWN copy of the roaming folder: a file written to the plain one is not read by it."""
    local = os.environ.get("LOCALAPPDATA") or _home("AppData", "Local")
    for folder in sorted(glob.glob(os.path.join(local, "Packages", "Claude_*", "LocalCache", "Roaming", "Claude"))):
        return os.path.join(folder, "claude_desktop_config.json")
    return _roaming("Claude", "claude_desktop_config.json")


def _windsurf():
    """Windsurf became Devin Desktop and moved its file; a machine that only has the old folder still runs the old app."""
    old = _home(".codeium", "windsurf")
    if os.path.isdir(old) and not os.path.isdir(_roaming("devin")):
        return os.path.join(old, "mcp_config.json")
    return _roaming("devin", "mcp_config.json")


def _opencode():
    plain, commented = _home(".config", "opencode", "opencode.json"), _home(".config", "opencode", "opencode.jsonc")
    return commented if os.path.exists(commented) and not os.path.exists(plain) else plain


# client -> (name people see, where its configuration is, key that holds the servers, entry shape)
CLIENTS = {
    "antigravity": ("Antigravity", lambda: _home(".gemini", "config", "mcp_config.json"), "mcpServers", "std"),
    "gemini": ("Gemini CLI", lambda: _home(".gemini", "settings.json"), "mcpServers", "std"),
    "cursor": ("Cursor", lambda: _home(".cursor", "mcp.json"), "mcpServers", "std"),
    "opencode": ("OpenCode", _opencode, "mcp", "opencode"),
    "windsurf": ("Windsurf / Devin Desktop", _windsurf, "mcpServers", "std"),
    "vscode": ("VS Code (Copilot)", lambda: _roaming("Code", "User", "mcp.json"), "servers", "vscode"),
    "claude-desktop": ("Claude Desktop", _claude_desktop, "mcpServers", "std"),
    "qwen": ("Qwen Code", lambda: _home(".qwen", "settings.json"), "mcpServers", "std"),
    "kiro": ("Kiro", lambda: _home(".kiro", "settings", "mcp.json"), "mcpServers", "std"),
}


def record_path():
    return os.path.join(cli.data_home(), "clients.json")


def installed():
    """The clients PC-Control is registered with by this module: {client: {"mode":..., "config":...}}."""
    return cli._load(record_path(), {})


def entry(client, mode, python=None):
    cmd = cli.server_command(python)
    env = {"PC_CONTROL_MODE": mode, "PC_CONTROL_CLIENT": client, "PYTHONUTF8": "1"}
    shape = CLIENTS[client][3]
    if shape == "opencode":
        return {"type": "local", "command": cmd, "environment": env, "enabled": True}
    e = {"command": cmd[0], "args": cmd[1:], "env": env}
    return {"type": "stdio", **e} if shape == "vscode" else e


def _read_config(path, client, mode):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8-sig") as f:
        text = f.read()
    try:
        data = json.loads(text) if text.strip() else {}
        if not isinstance(data, dict):
            raise ValueError
    except ValueError:                        # comments or a shape we do not know: rewriting it would lose part of the user's file
        key = CLIENTS[client][2]
        snippet = json.dumps({key: {cli.SERVER_NAME: entry(client, mode)}}, indent=2)
        raise RuntimeError(cli._t("{path} is not plain JSON, so it was not touched. Add this yourself:\n{snippet}",
                                  "{path} no es JSON simple, así que no se ha tocado. Añade esto a mano:\n{snippet}",
                                  path=path, snippet=snippet))
    return data


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        with open(path, "rb") as src, open(path + ".pc-control-bak", "wb") as dst:
            dst.write(src.read())
    tmp = path + ".pc-control.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def install(client, mode="follow", python=None):
    if mode not in ("follow", "auto", "ask", "strict", "bypass"):
        raise ValueError(cli._t("unknown mode: {mode}", "modo desconocido: {mode}", mode=mode))
    name, where, key, _ = CLIENTS[client]
    path = where()
    data = _read_config(path, client, mode)
    servers = data.setdefault(key, {})
    servers[cli.SERVER_NAME] = entry(client, mode, python)
    _write(path, data)
    rec = installed()
    rec[client] = {"mode": mode, "config": path}
    cli._save(record_path(), rec)
    return [cli._t("MCP server added to {name} ({path}, mode {mode})", "servidor MCP añadido a {name} ({path}, modo {mode})",
                   name=name, path=path, mode=mode),
            cli._t("done: restart {name} to load PC-Control", "listo: reinicia {name} para cargar PC-Control", name=name)]


def uninstall(client, keep_data=False):
    name, where, key, _ = CLIENTS[client]
    rec = installed()
    path = rec.get(client, {}).get("config") or where()
    if os.path.exists(path):
        data = _read_config(path, client, "follow")
        if data.get(key, {}).pop(cli.SERVER_NAME, None) is not None:
            _write(path, data)
    rec.pop(client, None)
    cli._save(record_path(), rec)
    log = [cli._t("PC-Control removed from {name}", "PC-Control quitado de {name}", name=name)]
    from . import codex
    if rec or os.path.exists(cli._paths()["record"]) or os.path.exists(codex.paths()["record"]):
        return log + [cli._t("shared ~/.pc-control runtime data kept (used by another client)",
                             "datos compartidos de ~/.pc-control conservados (los usa otro cliente)")]
    return log + cli.remove_runtime(keep_data)


def status(client):
    name, where, key, _ = CLIENTS[client]
    path = where()
    try:
        registered = cli.SERVER_NAME in _read_config(path, client, "follow").get(key, {})
    except RuntimeError:
        registered = False
    return {"client": client, "registered": registered, "mode": installed().get(client, {}).get("mode"),
            "config": path, "paused": os.path.exists(os.path.join(cli.data_home(), "PAUSE"))}


def reinstall():
    log = []
    for client, rec in installed().items():
        if client in CLIENTS:
            log += install(client, rec.get("mode", "follow"))
    return log
