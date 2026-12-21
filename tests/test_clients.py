"""Other MCP clients: install/uninstall only touch PC-Control's entry (everything in a temporary profile), and each client has
its own name and cursor colour."""
import json, os, tempfile

home = tempfile.mkdtemp()
os.environ.update(USERPROFILE=home, HOME=home, APPDATA=os.path.join(home, "AppData", "Roaming"),
                  LOCALAPPDATA=os.path.join(home, "AppData", "Local"),       # never the real profile
                  PC_CONTROL_HOME=os.path.join(home, ".pc-control"))
from pc_control import brand, cli, clients, cursor, policy

cli.server_command = lambda python=None: ["C:\\x\\pc-control-mcp.exe"]       # no launcher copies from a test
for name, (label, where, key, shape) in clients.CLIENTS.items():
    path = where()
    assert path.startswith(home), path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mine = {"keep": 1, key: {"other": {"command": "x"}}}
    json.dump(mine, open(path, "w", encoding="utf-8"))
    clients.install(name)
    data = json.load(open(path, encoding="utf-8"))
    e = data[key][cli.SERVER_NAME]
    env = e["environment" if shape == "opencode" else "env"]
    assert env["PC_CONTROL_CLIENT"] == name and data["keep"] == 1 and "other" in data[key], (name, data)
    assert clients.status(name)["registered"]
assert set(clients.installed()) == set(clients.CLIENTS)
for name, (label, where, key, shape) in clients.CLIENTS.items():
    clients.uninstall(name, keep_data=True)
    assert json.load(open(where(), encoding="utf-8")) == {"keep": 1, key: {"other": {"command": "x"}}}, name
# a file with comments is left exactly as it was
path = clients.CLIENTS["vscode"][1]()
open(path, "w", encoding="utf-8").write('// mine\n{"servers": {}}\n')
try:
    clients.install("vscode"); raise AssertionError("rewrote a file with comments")
except RuntimeError as err:
    assert cli.SERVER_NAME in str(err)
assert open(path, encoding="utf-8").read() == '// mine\n{"servers": {}}\n'
# the Store build of Claude Desktop reads its own copy of the roaming folder, and Windsurf moved its file when it became Devin Desktop
where = lambda name: os.path.relpath(clients.CLIENTS[name][1](), home).replace(os.sep, "/")
store = os.path.join(home, "AppData", "Local", "Packages", "Claude_x", "LocalCache", "Roaming", "Claude")
assert where("claude-desktop") == "AppData/Roaming/Claude/claude_desktop_config.json"
os.makedirs(store)
assert where("claude-desktop") == "AppData/Local/Packages/Claude_x/LocalCache/Roaming/Claude/claude_desktop_config.json"
devin = os.path.join(home, "AppData", "Roaming", "devin")
import shutil
shutil.rmtree(devin)
assert where("windsurf") == "AppData/Roaming/devin/mcp_config.json"                  # nothing installed: the current app
os.makedirs(os.path.join(home, ".codeium", "windsurf"), exist_ok=True)
assert where("windsurf") == ".codeium/windsurf/mcp_config.json"                       # only the old app
os.makedirs(devin)
assert where("windsurf") == "AppData/Roaming/devin/mcp_config.json"
print("PASS clients")

for name, (label, colour, color, rgb) in brand.BRANDS.items():
    os.environ["PC_CONTROL_CLIENT"] = name
    said = brand.text("an orange pointer shows where Claude clicks")
    assert label in said and colour in said and ("a " + colour in said or "an " + colour in said), said
    assert cursor.accent()["base"] == (cursor.ACCENTS[colour]["base"] if colour in cursor.ACCENTS else rgb), name
    assert all(k in cursor.accent() for k in ("base", "dark", "mid", "light", "alt", "clash"))
    if name not in ("claude", "codex"):
        assert policy.follow_mode() == "auto", name
print("PASS brands")
