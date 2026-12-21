"""The same tool for every client; only what people see is adapted: the texts name the client (PC_CONTROL_CLIENT, set by its
registration) and its colour, which is also the cursor's. Applied to tool descriptions, answers, errors, permission questions
and on-screen notices; never to behaviour."""
import re
from . import envvars

# client -> (name people read, colour in English, colour in Spanish, cursor RGB)
BRANDS = {
    "claude": ("Claude", "orange", "naranja", (255, 122, 26)),
    "claude-desktop": ("Claude", "orange", "naranja", (255, 122, 26)),
    "codex": ("Codex", "cyan", "cian", (0, 229, 255)),
    "antigravity": ("Antigravity", "magenta", "magenta", (232, 62, 170)),
    "gemini": ("Gemini", "blue", "azul", (66, 133, 244)),
    "cursor": ("Cursor", "graphite", "grafito", (78, 84, 98)),
    "opencode": ("OpenCode", "green", "verde", (34, 197, 94)),
    "windsurf": ("Windsurf", "teal", "turquesa", (20, 184, 166)),
    "vscode": ("Copilot", "violet", "violeta", (137, 87, 229)),
    "qwen": ("Qwen", "indigo", "añil", (97, 92, 237)),
    "kiro": ("Kiro", "purple", "morado", (168, 85, 247)),
}


def client():
    c = envvars.get("CLIENT", "").strip().lower()
    return c if c in BRANDS else "claude"


def text(s):
    """`s` as the current client should read it (unchanged under Claude)."""
    name, colour, color, _ = BRANDS[client()]
    if not isinstance(s, str) or name == "Claude":
        return s
    article = "an" if colour[0] in "aeio" else "a"
    for rx, new in ((r"\b([Aa])n orange\b", lambda m: m.group(1) + article[1:] + " " + colour), (r"Claude Code", name),
                    (r"Claude's", name + "'s"), (r"\bClaude\b", name), (r"\borange\b", colour), (r"\bOrange\b", colour.title()),
                    (r"\bnaranja\b", color)):
        s = re.sub(rx, new, s)
    return s
