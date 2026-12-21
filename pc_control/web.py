"""Web pages through the client's own browser extension (Claude in Chrome / Codex in Chrome), with PC-Control's SAME tools.

When the extension's local hub is running, opening a web address gives a window "tab:ID" (in the client's own tab group, in the
background), and look / click / type / key / scroll / read on it are translated to the extension. Without the extension, or in
ask/strict mode (where each window is the user's to allow), nothing changes: the address opens as it always did."""
import base64
import json
import os
import re
import socket
import struct
import time
import urllib.request

import win32gui

from . import envvars, policy

PORTS = {"claude": 17334, "codex": 17333}
_UP = [0.0, False]                        # (checked at, result): asking the hub costs a connection
_SEEN = {}                                # tab -> {ref: its snapshot line}, to judge what is being pressed or typed into


def port():
    p = envvars.get("WEB_PORT", "")
    if p.isdigit():
        return int(p)
    return PORTS.get(envvars.get("CLIENT", "").strip().lower() or "claude")


def available():
    if envvars.get("WEB", "1") == "0" or not port() or policy.mode() not in ("auto", "bypass"):
        return False
    if time.monotonic() - _UP[0] > 5:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port()}/status", timeout=0.3) as r:
                _UP[1] = bool(json.load(r).get("ext"))
        except Exception:
            _UP[1] = False
        _UP[0] = time.monotonic()
    return _UP[1]


def _recv(s, n):
    data = b""
    while len(data) < n:
        part = s.recv(n - len(data))
        if not part:
            raise ConnectionError("the browser extension closed the connection")
        data += part
    return data


def call(method, params, timeout=60):
    """One request to the hub over its WebSocket (a few lines of RFC 6455: PC-Control adds no dependency for this). Returns the
    text of the answer; an image comes back as (mime, bytes)."""
    with socket.create_connection(("127.0.0.1", port()), timeout=3) as s:
        s.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        s.sendall(("GET /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while not head.endswith(b"\r\n\r\n"):
            head += _recv(s, 1)
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise ConnectionError("the browser extension's hub refused the connection")
        msg = json.dumps({"id": 1, "method": method, "params": params,
                          "session": {"id": f"pc-control-{os.getpid()}", "label": "PC-Control"}}).encode()
        n, mask = len(msg), os.urandom(4)
        size = bytes([0x80 | n]) if n < 126 else (bytes([254]) + struct.pack(">H", n) if n < 65536 else bytes([255]) + struct.pack(">Q", n))
        s.sendall(b"\x81" + size + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(msg)))
        whole = b""
        while True:
            b0, b1 = _recv(s, 2)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", _recv(s, 2))[0]
            elif n == 127:
                n = struct.unpack(">Q", _recv(s, 8))[0]
            part = _recv(s, n)
            if b0 & 0x0F in (8,):
                raise ConnectionError("the browser extension closed the connection")
            if b0 & 0x0F in (0, 1, 2):
                whole += part
                if b0 & 0x80:
                    break
    answer = json.loads(whole)
    if answer.get("error"):
        raise RuntimeError(str(answer["error"]))
    res = answer.get("result") or {}
    content = res.get("content") or []
    text = "\n".join(c.get("text", "") for c in content if c.get("type") == "text")
    if res.get("isError"):
        raise RuntimeError(text or "the browser extension reported an error")
    for c in content:
        if c.get("type") == "image":
            return c.get("mimeType", "image/jpeg"), base64.b64decode(c["data"])
    return text


def is_url(command):
    return bool(re.fullmatch(r"\s*https?://\S+\s*", command or "", re.I))


def _tab(window):
    m = re.fullmatch(r"\s*tab:(\d+)\s*", str(window))
    return int(m.group(1)) if m else None


def _remember(tab, snapshot):
    seen = _SEEN.setdefault(tab, {})
    for line in snapshot.splitlines():
        m = re.match(r"\s*[+~]?\s*(e\d+)\b(.*)", line)
        if m:
            seen[m.group(1)] = m.group(2)
    return snapshot


def _ref(tab, target):
    """'e7' or an element's exact name -> ('e7', its line)."""
    seen = _SEEN.get(tab, {})
    t = str(target).strip()
    if re.fullmatch(r"e\d+", t):
        return t, seen.get(t, "")
    hits = [r for r, line in seen.items() if re.search(r'"%s"' % re.escape(t), line, re.I)]
    if len(hits) != 1:
        raise RuntimeError(f"{len(hits)} elements are named «{t}» in the last look: use the id (e1, e2...)")
    return hits[0], seen[hits[0]]


def _name(line):
    m = re.search(r'"([^"]*)"', line)
    return m.group(1) if m else ""


def _do(tab, *steps):
    return _remember(tab, call("do", {"tab": tab, "steps": list(steps), "snap": "diff"}))


def _category(tab):
    """The protection category the page of that tab falls under NOW (a bank, a password manager...; or ask mode), or None. A tab
    changes page under our feet, so it is judged before and after each call, by its title and address, like a window by its title."""
    for line in str(call("tabs", {"fullTitles": True}, timeout=5)).splitlines():
        m = re.match(r"(\d+)\*?\s+(.*?)(?: \[active\])?$", line)
        if m and int(m.group(1)) == tab:
            return policy.needs_ask(policy.mode(), "chrome", m.group(2))
    return None


def _name_at(tab, x, y):
    """What a click at that point would press (the label of the button or link there), so it is judged like a click by id."""
    code = ("(()=>{let e=document.elementFromPoint(%d,%d);if(!e)return '';e=e.closest('button,a,input,summary,label,[role]')||e;"
            "return (e.getAttribute('aria-label')||e.value||e.innerText||e.title||'').trim().slice(0,80)})()" % (x, y))
    return str(call("js", {"tab": tab, "code": code}, timeout=5))


def tabs():
    """Lines for windows(): the pages this client already has open through the extension."""
    out = []
    for line in str(call("tabs", {}, timeout=5)).splitlines():
        m = re.match(r"(\d+)\*?\s+(.*)", line)
        if m:
            out.append(f"tab:{m.group(1)} | browser tab | {m.group(2)}")
    return "\n".join(out)


def open_url(url, confirm=False):
    url = url.strip()
    why = policy.blocked_category("", url)
    if why and policy.mode() != "bypass" and not confirm:
        raise policy.NeedsPermission(f"Claude wants to open a page in a protected category ({why}): {url[:80]}. Do you allow it?")
    out = call("go", {"url": url, "new": True})
    m = re.match(r"tab (\d+)\n?(.*)", str(out), re.S)
    if not m:
        return str(out)
    tab = int(m.group(1))
    _SEEN[tab] = {}
    head = f"window=tab:{tab} (browser extension, in the background)\n"
    cat = _category(tab)                        # the address may have led somewhere else
    if cat and not confirm:
        return head + f"the page is a protected one ({cat}): its content is withheld; look() asks the user"
    return head + _remember(tab, m.group(2))


def handles(tool, args):
    """True if this call belongs to the extension."""
    if tool == "open_app":
        return is_url(args.get("command")) and not args.get("hidden") and available()
    if _tab(args.get("window", "")) is not None:
        return True
    return _adopt_window(args)


def _adopt_window(args):
    """A Chrome window showing one of this client's own extension pages is that tab: the call is served by the extension without
    the agent choosing anything. A title alone proves nothing (the user may have the same page open), so it takes both: the
    extension says that tab is the ACTIVE one of its window, and only ONE browser window carries that title. Any doubt: the
    normal route, which acts on exactly the window asked for."""
    if not _SEEN or not args.get("window") or not available():          # nothing opened yet: no cost at all
        return False
    from . import core
    try:
        hwnd = core.find_window(str(args["window"]))
        title = _page_title(hwnd)
        if not title or sum(_page_title(h) == title for h in _browser_windows()) != 1:
            return False
        mine = []
        for line in str(call("tabs", {"fullTitles": True}, timeout=5)).splitlines():
            m = re.match(r"(\d+)\*?\s+(.*) · [^·]*? \[active\]$", line)
            if m and m.group(2).strip() == title:
                mine.append(int(m.group(1)))
    except Exception:
        return False
    if len(mine) != 1:
        return False
    args["window"] = f"tab:{mine[0]}"
    return True


def _page_title(hwnd):
    """The page a Google Chrome window shows, from its title; "" for any other window."""
    if not win32gui.GetClassName(hwnd).startswith("Chrome_WidgetWin"):
        return ""
    m = re.match(r"(.*) - Google Chrome(?:$| .*)", win32gui.GetWindowText(hwnd))
    return m.group(1).strip() if m else ""


def _browser_windows():
    found = []
    win32gui.EnumWindows(lambda h, _: found.append(h) if win32gui.IsWindowVisible(h) else None, None)
    return found


def run(tool, args, confirm=False, guard=lambda: None):
    """One PC-Control call on a tab. `guard` raises while PC-Control is paused: it runs before every step."""
    guard()
    if tool == "open_app":
        return open_url(args["command"], confirm)
    if tool == "steps":
        out = []
        for one in args.get("todo") or []:
            one = dict(one)
            kind = one.pop("do", "")
            if kind == "wait" and not one.get("target"):
                time.sleep(min(float(one.get("seconds") or 1), 10))
                continue
            out.append(f"{kind}: " + str(run(kind if kind != "wait" else "wait_for", {**one, "window": args["window"]}, confirm, guard)))
        return "\n".join(out)
    if not available():
        raise RuntimeError("the browser extension is not reachable now (or the mode asks per window): open the address again")
    tab = _tab(args["window"])
    cat = _category(tab)
    if cat and not confirm:
        raise policy._ask(cat, "browser tab", tab)
    out = _run(tool, tab, args, confirm)
    now = _category(tab)                        # the call may have led to another page
    if now and now != cat and not confirm:
        return f"ok (done) | the page is now a protected one ({now}): its content is withheld; look() asks the user"
    return out


def _run(tool, tab, args, confirm):
    target, mode = str(args.get("target") or ""), policy.mode()
    if tool in ("look", "wait_for"):
        find = args.get("find", "") if tool == "look" else target
        if args.get("mode") == "image":
            return call("shot", {"tab": tab})
        end = time.monotonic() + min(float(args.get("wait") or args.get("timeout") or 0), 120)
        while True:
            snap = _remember(tab, call("snap", {"tab": tab, "all": bool(find)}))
            if not find:
                return snap
            gone, words = find.startswith("!"), [w.lower() for w in find.lstrip("!").split("|") if w]
            hits = [l for l in snap.splitlines() if any(w in l.lower() for w in words)]
            if bool(hits) != gone or time.monotonic() >= end:
                return "\n".join(hits) if hits else ("gone: " + find.lstrip("!") if gone else "not found: " + find)
            time.sleep(0.3)
    if tool == "click":
        if re.fullmatch(r"\s*\d+\s*,\s*\d+\s*", target):
            x, y = target.split(",")
            policy.check_click(mode, _name_at(tab, int(x), int(y)), confirm)
            return _do(tab, f"click {x.strip()},{y.strip()}")
        ref, line = _ref(tab, target)
        policy.check_click(mode, _name(line), confirm)
        return _do(tab, f"{'dblclick' if args.get('double') else 'rclick' if args.get('right') else 'click'} {ref}")
    if tool == "type":
        ref, line = _ref(tab, target)
        policy.check_type(mode, _name(line), "[secret]" in line or '="•' in line)
        text = str(args.get("text", ""))
        if "\n" in text or "\r" in text:
            text = text.replace("\r\n", "\n")
        if " combobox " in f" {line} " or " listbox " in f" {line} ":
            try:
                return _do(tab, f"select {ref} {text}")
            except Exception as e:                  # a search box (role=combobox, an <input>) looks just like a <select> in the snapshot
                if "is not a select" not in str(e):
                    raise
        verb = "type" if args.get("replace") else "append"
        if text.endswith("\n"):                # a final line break is Enter, as in an app window: inserted text alone does not submit
            return _do(tab, f"{verb} {ref} {text[:-1]}", "key Enter")
        return _do(tab, f"{verb} {ref} {text}")
    if tool == "key":
        name = "+".join({"ctrl": "Control", "esc": "Escape", "del": "Delete", "up": "ArrowUp", "down": "ArrowDown", "left": "ArrowLeft",
                         "right": "ArrowRight", "pgup": "PageUp", "pgdn": "PageDown", "win": "Meta"}.get(p.lower(), p if len(p) == 1 else p.capitalize())
                        for p in str(args.get("name", "")).split("+"))
        return _do(tab, f"key {name}")
    if tool == "scroll":
        way = args.get("direction", "down")
        return _do(tab, *([f"scroll {target or way}"] if way in ("top", "bottom") or target else [f"scroll {way}"] * max(1, int(args.get("amount") or 1))))
    if tool == "drag":                  # from each point to the next, in CSS pixels of the last image (or element refs)
        pts = [p.strip().replace(" ", "") for p in str(args.get("points", "")).split(";") if p.strip()]
        if len(pts) < 2:
            raise RuntimeError("give at least two points: x1,y1;x2,y2")
        return _do(tab, *[f"drag {p} {q}" for p, q in zip(pts, pts[1:])])
    if tool == "show":                  # the user asks where something is: bring that tab forward with the element in view
        if target:
            _do(tab, f"scroll {_ref(tab, target)[0]}")
            _do(tab, f"hover {_ref(tab, target)[0]}")
        call("tabs", {"action": "show", "tab": tab})
        return "ok (the tab is in front of the user, pointing at it)" if target else "ok (the tab is in front of the user)"
    if tool == "read":
        start, length = int(args.get("start") or 0), int(args.get("length") or 6000)
        find = args.get("find", "")
        params = {"tab": tab, "from": 0 if find else start, "max": 200000 if find else length}
        if target:
            params["ref"] = _ref(tab, target)[0]
        text = str(call("read", params))
        if find:
            words = [w.lower() for w in find.split("|") if w]
            hits = [f"{i}: {l}" for i, l in enumerate(text.splitlines(), 1) if any(w in l.lower() for w in words)]
            return "\n".join(hits)[:length] or "not found: " + find
        return text
    raise RuntimeError(f"'{tool}' is not available on a browser tab")
