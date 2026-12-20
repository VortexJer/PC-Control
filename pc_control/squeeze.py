"""Fewer tokens without any external tool: the server trims its own long answers. Nothing that carries information is dropped:
noise (colour codes, redrawn progress lines, trailing spaces, runs of the same line) is folded, and a look that repeats the previous
one is answered with just what changed. PC_CONTROL_SQUEEZE=0 turns it all off."""
import difflib, os, re

_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")
_RUN = 4            # from this many identical lines in a row, they are written once with their count
_MIN = 600          # below this many characters a repeated look is sent whole: nothing worth saving
_seen = {}          # key -> (lines, answered_short), the most recently looked at last
_SEEN_MAX = 32      # windows remembered: a long session opens hundreds, each with its whole element list


def on():
    return os.environ.get("PC_CONTROL_SQUEEZE", "1") != "0"


def text(s):
    """Console text with the noise folded. Never for documents: their spaces and blank lines mean something."""
    if not on() or not s:
        return s
    lines = []
    for ln in _ANSI.sub("", s).replace("\r\n", "\n").split("\n"):
        ln = ln.rstrip()
        if "\r" in ln:                              # a progress bar redrawn in place: only what stays on screen
            ln = ln.rsplit("\r", 1)[1]
        lines.append(ln)
    out, i = [], 0
    while i < len(lines):
        j = i
        while j + 1 < len(lines) and lines[j + 1] == lines[i]:
            j += 1
        n = j - i + 1
        if not lines[i]:
            out.extend([""] * min(n, 2))
        elif n >= _RUN:
            out += [lines[i], f"(the line above, {n} times in a row)"]
        else:
            out += lines[i:j + 1]
        i = j + 1
    return "\n".join(out)


def repeat(key, body):
    """None = send `body` whole. Otherwise the short answer that replaces it: the same as the previous one, or only its differences.
    Never short twice in a row, so a model that no longer has the earlier answer gets it whole just by asking again."""
    if not on():
        return None
    lines = body.split("\n")
    before, was_short = _seen.get(key, (None, False))
    short = None
    if before is not None and not was_short and len(body) >= _MIN:
        again = "look again for the whole list"
        if before == lines:
            short = f"same elements and ids as your previous text look ({again})"
        else:                                       # order matters: each difference says where it is
            diff, changed = [], 0
            for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, before, lines, autojunk=False).get_opcodes():
                if tag == "equal":
                    continue
                changed += max(i2 - i1, j2 - j1)
                diff.append("after " + (f"«{lines[j1 - 1].strip()[:60]}»" if j1 else "the start") + ":")
                diff += [f"- {x.strip()}" for x in before[i1:i2]] + [f"+ {x.strip()}" for x in lines[j1:j2]]
            diff = "\n".join(diff)
            if changed <= max(2, len(lines) // 5) and len(diff) < len(body) // 2:
                short = f"only these lines differ from your previous text look; the rest is identical ({again}):\n{diff}"
    _seen.pop(key, None)
    _seen[key] = (lines, short is not None)
    while len(_seen) > _SEEN_MAX:
        del _seen[next(iter(_seen))]
    return short
