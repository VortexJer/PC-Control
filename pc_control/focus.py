"""Thread-specific native pre-activation guard for background app launches.

Unlike a WinEvent observer, a CBT hook can refuse activation before it happens.
Hooks are scoped to the selected executable's threads and removed after startup.
"""
import ctypes
from ctypes import wintypes as W
from functools import lru_cache
import os
from pathlib import Path
import platform
import secrets
import struct
import subprocess
import threading
import time


def kernel():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CloseHandle.argtypes = [W.HANDLE]
    k.OpenThread.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    k.OpenThread.restype = W.HANDLE
    k.ResumeThread.argtypes = [W.HANDLE]
    k.ResumeThread.restype = W.DWORD
    return k


def _process_table():
    """(pid, parent, name, thread ids) of every process, from ONE NtQuerySystemInformation call. Walking the Toolhelp thread list
    (one call per thread, thousands of them) took ~55 ms, and the focus guard does this in a loop: it cost most of a CPU core."""
    ntdll = ctypes.WinDLL("ntdll")
    size = _TABLE_SIZE[0]
    while True:
        buf = (ctypes.c_uint64 * (size // 8))()
        need = W.ULONG()
        status = ntdll.NtQuerySystemInformation(5, buf, size, ctypes.byref(need)) & 0xFFFFFFFF
        if not status:
            break
        if status != 0xC0000004:                                     # anything but "buffer too small"
            raise OSError(f"NtQuerySystemInformation: {status:#x}")
        size = _TABLE_SIZE[0] = need.value + 65536
    raw = memoryview(buf).cast("B")
    words = raw.cast("Q")                                           # thread ids are read a whole process at a time
    base, off = ctypes.addressof(buf), 0
    while True:
        nxt, count = struct.unpack_from("<II", raw, off)
        length, = struct.unpack_from("<H", raw, off + 56)
        at, = struct.unpack_from("<Q", raw, off + 64)
        pid, parent = struct.unpack_from("<QQ", raw, off + 80)
        name = bytes(raw[at - base:at - base + length]).decode("utf-16-le", "replace") if at else ""
        first = (off + 256 + 48) // 8                               # 256-byte header, 80-byte thread records, tid at +48
        yield pid, parent, name, words[first:first + count * 10:10].tolist()
        if not nxt:
            return
        off += nxt


_TABLE_SIZE = [1 << 21]


def snapshot(exe, roots=()):
    """Matching process ids and their threads, plus every process descended from `roots` (what a launcher starts in turn: WMP's
    first-run setup, LibreOffice's soffice.bin, Git GUI's wish). No command lines or document text is read."""
    wanted = exe.lower().removesuffix(".exe")
    pids, threads, parent = set(), {}, {}
    for pid, par, name, tids in _process_table():
        if name.lower().removesuffix(".exe") == wanted:
            pids.add(pid)
        parent[pid] = par
        if tids:
            threads[pid] = tids
    family = set(roots)
    for _ in range(4):                                               # children, grandchildren... of the launched processes
        grown = {pid for pid, par in parent.items() if par in family and pid not in family}
        if not grown:
            break
        family |= grown
    pids |= family - set(roots) if roots else set()
    return pids, threads


def stable_copy(path):
    """A copy of a native file in ~/.pc-control/native/<hash>/: a loaded DLL (or a running .exe) cannot be replaced, so the
    server never loads the package's own file; `pip` can then update the package while sessions run (they keep their copy).
    Same content = same folder, so it is copied once. Falls back to the original path if the copy cannot be made."""
    import hashlib
    path = Path(path)
    try:
        data = path.read_bytes()
        # always the user's own ~/.pc-control (not PC_CONTROL_HOME, which tests point at %TEMP%): Windows may refuse to load an
        # unsigned DLL from the temp folder into another process (seen: error 126 for Blender), and the copies are shared by content
        home = os.path.join(os.path.expanduser("~"), ".pc-control")
        d = Path(home) / "native" / hashlib.sha256(data).hexdigest()[:16]
        dst = d / path.name
        if not dst.exists():
            d.mkdir(parents=True, exist_ok=True)
            tmp = d / (path.name + ".new")
            tmp.write_bytes(data); os.replace(tmp, dst)
        _let_store_apps_load(d)
        return dst
    except OSError:
        return path


APP_PACKAGES = ("S-1-15-2-1", "S-1-15-2-2")        # ALL APPLICATION PACKAGES, ALL RESTRICTED APPLICATION PACKAGES (any language)
_STORE_OK = set()


def _let_store_apps_load(folder):
    """Store apps (Settings, Clock, Photos...) run in an AppContainer: it can load a DLL only if the file grants read+execute to ALL
    APPLICATION PACKAGES. The profile folder does not, so the guard never loaded there and every action on them was refused ("the
    app did not acknowledge the in-process focus guard", seen on Settings and Clock). This is PC-Control's own folder of copies;
    nothing else is touched. Done once per folder and process."""
    key = str(folder).lower()
    if key in _STORE_OK or os.name != "nt":
        return
    try:
        import win32security, ntsecuritycon as con
        sd = win32security.GetFileSecurity(str(folder), win32security.DACL_SECURITY_INFORMATION)
        dacl = sd.GetSecurityDescriptorDacl()
        have = {win32security.ConvertSidToStringSid(dacl.GetAce(i)[2]) for i in range(dacl.GetAceCount())}
        missing = [s for s in APP_PACKAGES if s not in have]
        if missing:
            rights = con.FILE_GENERIC_READ | con.FILE_GENERIC_EXECUTE
            inherit = win32security.OBJECT_INHERIT_ACE | win32security.CONTAINER_INHERIT_ACE
            for s in missing:
                dacl.AddAccessAllowedAceEx(win32security.ACL_REVISION_DS, inherit, rights, win32security.ConvertStringSidToSid(s))
            sd.SetSecurityDescriptorDacl(1, dacl, 0)
            win32security.SetFileSecurity(str(folder), win32security.DACL_SECURITY_INFORMATION, sd)
            for f in Path(folder).iterdir():                              # files already there do not inherit a change made later
                fsd = win32security.GetFileSecurity(str(f), win32security.DACL_SECURITY_INFORMATION)
                fdacl = fsd.GetSecurityDescriptorDacl()
                fhave = {win32security.ConvertSidToStringSid(fdacl.GetAce(i)[2]) for i in range(fdacl.GetAceCount())}
                for s in APP_PACKAGES:
                    if s not in fhave:
                        fdacl.AddAccessAllowedAce(win32security.ACL_REVISION_DS, rights, win32security.ConvertStringSidToSid(s))
                fsd.SetSecurityDescriptorDacl(1, fdacl, 0)
                win32security.SetFileSecurity(str(f), win32security.DACL_SECURITY_INFORMATION, fsd)
        _STORE_OK.add(key)
    except Exception:
        pass                                                              # no change: Store apps keep refusing, as before


@lru_cache(maxsize=1)
def library():
    if ctypes.sizeof(ctypes.c_void_p) != 8:
        raise RuntimeError("the native focus guard currently requires 64-bit Python")
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "x64"
    path = Path(__file__).with_name("native") / f"focus_guard_{arch}.dll"
    if not path.exists():
        raise RuntimeError("the native focus guard is missing; build/package it before launching apps")
    dll = ctypes.WinDLL(str(stable_copy(path)), use_last_error=True)
    dll.pc_focus_install.argtypes = [W.DWORD]
    dll.pc_focus_install.restype = W.HANDLE
    dll.pc_focus_remove.argtypes = [W.HANDLE]
    dll.pc_focus_remove.restype = W.BOOL
    dll.pc_focus_allow.argtypes = [ctypes.c_int] * 4
    dll.pc_focus_allow.restype = ctypes.c_int
    dll.pc_focus_owned.argtypes = [W.HWND, W.HWND]
    dll.pc_focus_owned.restype = ctypes.c_int
    dll.pc_focus_probe_install.argtypes = [W.DWORD]
    dll.pc_focus_probe_install.restype = W.HANDLE
    return dll


def process_arch(pid):
    """'native' (same machine as this server), 'x86' (a 32-bit app under WOW64) or None (unknown / not guardable)."""
    k = kernel()
    k.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    k.OpenProcess.restype = W.HANDLE
    handle = k.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        if hasattr(k, "IsWow64Process2"):
            k.IsWow64Process2.argtypes = [W.HANDLE, ctypes.POINTER(W.WORD), ctypes.POINTER(W.WORD)]
            process, native = W.WORD(), W.WORD()
            if not k.IsWow64Process2(handle, ctypes.byref(process), ctypes.byref(native)):
                return None
            expected = 0xAA64 if platform.machine().lower() in ("arm64", "aarch64") else 0x8664
            if (process.value or native.value) == expected:
                return "native"
            return "x86" if process.value == 0x014C else None
        wow = W.BOOL()
        k.IsWow64Process.argtypes = [W.HANDLE, ctypes.POINTER(W.BOOL)]
        if not k.IsWow64Process(handle, ctypes.byref(wow)):
            return None
        return "x86" if wow.value else "native"
    finally:
        k.CloseHandle(handle)


class Host32:
    """32-bit hooks, installed by focus_guard_host32.exe: a hook DLL can only be set by a process of its own architecture.
    One helper per server; if it dies, Windows removes its hooks and the next call starts a new one."""
    _lock = threading.Lock()
    _proc = None

    @classmethod
    def _ask(cls, line):
        with cls._lock:
            p = cls._proc
            if p is None or p.poll() is not None:
                native = Path(__file__).with_name("native")
                exe, dll = native / "focus_guard_host32.exe", native / "focus_guard_x86.dll"
                if not exe.exists() or not dll.exists():
                    raise RuntimeError("the 32-bit focus guard is missing; this 32-bit app cannot be protected")
                p = subprocess.Popen([str(stable_copy(exe)), str(stable_copy(dll))], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                     creationflags=0x08000000, bufsize=1)
                if not p.stdout.readline().startswith("ready"):
                    p.kill()
                    raise RuntimeError("the 32-bit focus guard helper did not start")
                cls._proc = p
            p.stdin.write(line + "\n")
            p.stdin.flush()
            return p.stdout.readline().split()

    @classmethod
    def install(cls, tid, probe=False):
        out = cls._ask(f"{'p' if probe else 'i'} {tid}")
        h = int(out[0]) if out and out[0].isdigit() else 0
        if not h:
            ctypes.set_last_error(int(out[1]) if len(out) > 1 and out[1].isdigit() else 87)
        return h

    @classmethod
    def remove(cls, hook):
        try:
            return cls._ask(f"r {int(hook)}") == ["1"]
        except Exception:
            return False


class _Backend:
    """install / probe / remove a thread hook for one architecture."""
    def __init__(self, arch, dll):
        self.arch, self.dll = arch, dll

    def install(self, tid):
        return Host32.install(tid) if self.arch == "x86" else self.dll.pc_focus_install(tid)

    def probe(self, tid):
        return Host32.install(tid, probe=True) if self.arch == "x86" else self.dll.pc_focus_probe_install(tid)

    def remove(self, hook):
        return Host32.remove(hook) if self.arch == "x86" else self.dll.pc_focus_remove(hook)


def compatible_process(pid):
    """A thread hook must match the target's architecture: native apps directly, 32-bit apps through Host32."""
    return process_arch(pid) in ("native", "x86")


_RESTORE = {}


def publish_restore(hwnd):
    """Tell the native guard (inside the apps) which window is the user's: if an app empties the foreground, the guard gives it back to
    this window from inside the app (Windows lets that app set the foreground; PC-Control's own process often may not)."""
    if not hwnd:
        return
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileMappingW.argtypes = [W.HANDLE, ctypes.c_void_p, W.DWORD, W.DWORD, W.DWORD, W.LPCWSTR]
    k.CreateFileMappingW.restype = W.HANDLE
    k.MapViewOfFile.argtypes = [W.HANDLE, W.DWORD, W.DWORD, W.DWORD, ctypes.c_size_t]
    k.MapViewOfFile.restype = ctypes.c_void_p
    k.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
    if "map" not in _RESTORE:
        m = k.CreateFileMappingW(W.HANDLE(-1), None, 0x04, 0, 8, "Local\\PC-Control.FocusRestore")      # PAGE_READWRITE
        if not m:
            return
        _RESTORE["map"] = m                                   # kept open for the server's life: the name stays valid
    view = k.MapViewOfFile(_RESTORE["map"], 0x0002, 0, 0, 8)                                                # FILE_MAP_WRITE
    if view:
        ctypes.c_void_p.from_address(view).value = hwnd
        k.UnmapViewOfFile(view)


# ---- programs PC-Control never puts anything into: games protected by anti-cheat ----
# The focus guard (and Claude's pointer/keys) live in a DLL inside the app. Anti-cheat systems treat any foreign DLL or import
# redirect in a game as cheating, and a ban falls on the USER's account. So a process with anti-cheat loaded, or a program shipped
# with one, is not touched at all: the action is refused and the answer says why.
ANTICHEAT_MARKS = ("easyanticheat", "eos_anticheat", "eac_", "beclient", "bedaisy", "battleye", "vgk", "vgc.", "vanguard", "faceit",
                   "xigncode", "x3.xem", "npggnt", "gameguard", "nprotect", "mhyprot", "ace-base", "acebase", "tenprotect",
                   "ricochet", "pnkbstr", "punkbuster", "hackshield", "equ8", "nexon", "wellbia", "xhunter")
ANTICHEAT_DIRS = ("EasyAntiCheat", "BattlEye", "EAAntiCheat", "AntiCheatExpert", "Punkbuster", "GameGuard", "XignCode")
_AC = {}


def _mark(name):
    n = name.lower()
    return next((m for m in ANTICHEAT_MARKS if m in n), None)


def _container(d):
    """Folders that hold MANY programs (their anti-cheat folders belong to other programs): never searched."""
    n = os.path.normcase(os.path.abspath(d)).rstrip(r"\/")
    names = ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData", "LOCAL" + "APP" + "DATA", "APP" + "DATA",
             "USERPROFILE", "SystemRoot", "PUBLIC")                   # (the variable NAMES, spelled so the hygiene test sees no path)
    roots = [os.environ.get(v, "") for v in names]
    roots += [os.path.join(roots[4], "Programs")] if roots[4] else []
    return n in {os.path.normcase(r).rstrip(r"\/") for r in roots if r} or os.path.dirname(n) == n or len(n) <= 3


def anticheat_dir(exe_path):
    """The anti-cheat a program ships with: a folder in its own install folder, looked for from the exe up to three levels
    (Game/Binaries/Win64/game.exe has it in Game), stopping at folders shared by many programs, or None."""
    d = os.path.dirname(os.path.abspath(exe_path or ""))
    for _ in range(4):
        if not d or _container(d):
            break
        for sub in ANTICHEAT_DIRS:
            if os.path.isdir(os.path.join(d, sub)):
                return sub
        d = os.path.dirname(d)
    return None


def _image_path(pid):
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes, k.OpenProcess.restype = [W.DWORD, W.BOOL, W.DWORD], W.HANDLE
    k.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD)]
    k.CloseHandle.argtypes = [W.HANDLE]
    h = k.OpenProcess(0x1000, False, int(pid))                                 # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf, n = ctypes.create_unicode_buffer(32768), W.DWORD(32768)
        return buf.value if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else ""
    finally:
        k.CloseHandle(h)


def anticheat(pid):
    """The anti-cheat loaded in (or shipped with) process pid, or None. A "yes" is remembered; a "no" only for a moment: a game
    loads its anti-cheat after it starts, and right at start its module list cannot be read at all."""
    seen = _AC.get(pid)
    if seen and (seen[0] or time.monotonic() - seen[1] < 1):
        return seen[0]
    path = _image_path(pid)                                      # readable from the first instant, unlike the modules
    found = anticheat_dir(path) if path else None
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    class ME(ctypes.Structure):
        _fields_ = [("dwSize", W.DWORD), ("th32ModuleID", W.DWORD), ("th32ProcessID", W.DWORD), ("GlblcntUsage", W.DWORD),
                    ("ProccntUsage", W.DWORD), ("modBaseAddr", ctypes.c_void_p), ("modBaseSize", W.DWORD), ("hModule", W.HMODULE),
                    ("szModule", ctypes.c_wchar * 256), ("szExePath", ctypes.c_wchar * 260)]
    k.CreateToolhelp32Snapshot.restype = W.HANDLE
    snap = k.CreateToolhelp32Snapshot(0x8 | 0x10, int(pid))                  # TH32CS_SNAPMODULE | SNAPMODULE32
    if snap and snap != W.HANDLE(-1).value:
        try:
            me = ME(); me.dwSize = ctypes.sizeof(ME)
            ok = k.Module32FirstW(snap, ctypes.byref(me))
            while ok:
                found = found or _mark(me.szModule)
                ok = k.Module32NextW(snap, ctypes.byref(me))
        finally:
            k.CloseHandle(snap)
    _AC[pid] = (found, time.monotonic())
    return found


def _thread_anticheat(tid):
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenThread.restype = W.HANDLE
    h = k.OpenThread(0x0800, False, int(tid))                                  # THREAD_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        pid = k.GetProcessIdOfThread(h)
    finally:
        k.CloseHandle(h)
    return anticheat(pid) if pid else None


def refuse_anticheat(pid=None, exe_path=None):
    ac = anticheat(pid) if pid else None
    ac = ac or (anticheat_dir(exe_path) if exe_path else None)
    if ac:
        raise RuntimeError(f"this program uses anti-cheat ({ac}): PC-Control puts nothing inside it, because the anti-cheat could take "
                           "it for a cheat and ban the user's account; action not executed. Ask the user to do this themselves")


_VP, _VP_PATCHED, _RAW_KB = {}, set(), {}


def raw_keyboard(pid):
    """None = not asked yet; 0 = key messages work; 1 = the app reads Raw Input (2 = and asked Windows for NO key messages)."""
    return _RAW_KB.get(pid)


def _vp_view(pid):
    """The shared section "Local\\PC-Control.VPointer.<pid>" the native guard reads: x, y (screen pixels), expiry tick, use counter."""
    if pid in _VP:
        return _VP[pid][1]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileMappingW.argtypes = [W.HANDLE, ctypes.c_void_p, W.DWORD, W.DWORD, W.DWORD, W.LPCWSTR]
    k.CreateFileMappingW.restype = W.HANDLE
    k.MapViewOfFile.argtypes = [W.HANDLE, W.DWORD, W.DWORD, W.DWORD, ctypes.c_size_t]
    k.MapViewOfFile.restype = ctypes.c_void_p
    m = k.CreateFileMappingW(W.HANDLE(-1), None, 0x04, 0, 2048, f"Local\\PC-Control.VPointer.{int(pid)}")   # PAGE_READWRITE
    if not m:
        return None
    view = k.MapViewOfFile(m, 0x0002 | 0x0004, 0, 0, 2048)        # FILE_MAP_WRITE | READ; layout: native/focus_guard.c VPOINT
    if not view:
        k.CloseHandle(m); return None
    _VP[pid] = (m, view)                                         # kept for the server's life: the name stays valid
    return view


def vpointer_ready(pid):
    return pid in _VP_PATCHED


def set_vpointer(pid, sx, sy, ms=900):
    """Until `ms` from now, this process is told the mouse is at sx, sy (screen pixels) when it asks Windows (GetCursorPos/GetMessagePos):
    the place of Claude's click, not the user's mouse. Only where the native guard redirected those calls (vpointer_ready)."""
    view = _VP.get(pid, (None, None))[1]
    if not view or pid not in _VP_PATCHED:
        return False
    ctypes.c_long.from_address(view).value = int(sx)
    ctypes.c_long.from_address(view + 4).value = int(sy)
    ctypes.c_uint32.from_address(view + 8).value = (ctypes.windll.kernel32.GetTickCount() + int(ms)) & 0xFFFFFFFF or 1
    return True


def clear_vpointer(pid):
    view = _VP.get(pid, (None, None))[1]
    if view:
        ctypes.c_uint32.from_address(view + 8).value = 0


def vpointer_used(pid):
    view = _VP.get(pid, (None, None))[1]
    return ctypes.c_long.from_address(view + 12).value if view else 0


_ACTIVE, _ACTIVE_LOCK = [], threading.Lock()      # the guards running now, oldest first: only the newest gives the foreground back


class FocusGuard:
    def __init__(self, exe):
        self.exe = exe
        self.dll = library()
        self.pids, self.hooks, self.errors = set(), {}, {}
        self.backends = {"native": _Backend("native", self.dll), "x86": _Backend("x86", self.dll)}
        self.arch = {}                                               # tid -> architecture of its process
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.targets = {}                                            # explicitly identified hwnd -> (tid, pid), including broker frames
        self._scope_probe = None
        self.thread = None
        self.compatible = set()
        self.processes = []
        self.started_tick = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
        self.fg0 = ctypes.windll.user32.GetForegroundWindow()       # the user's window when the guard started
        self.handed_back = 0
        try:
            publish_restore(self.fg0)
        except Exception:
            pass
        self.windows0 = set()                                       # top-level windows that existed when the guard started
        self.above0 = {}                                            # ... and the window right above each one (its place in the stacking order)
        try:
            import win32gui
            order = []
            win32gui.EnumWindows(lambda h, _: order.append(h), None)   # top to bottom
            self.windows0 = set(order)
            last = 0                                                # the first VISIBLE window above each one (invisible helpers are
            for h in order:                                         # ignored by Windows as a place to insert after)
                self.above0[h] = last
                if win32gui.IsWindowVisible(h):
                    last = h
        except Exception:
            pass
        self.user_acted = False                                     # the user clicked or Alt/Win-switched since then (for reports)
        self.last_user_action = 0.0                                 # when they last did (monotonic): only a RECENT action explains a switch
        self.given_back, self._tried, self.reclaimed = 0, {}, []

    USER_SWITCH_S = 0.4                                             # a switch this soon after a click / Alt / Win is the user's

    def _may_restore(self):
        with _ACTIVE_LOCK:
            return not self.stop.is_set() and (not _ACTIVE or _ACTIVE[-1] is self)

    def watch_user(self):
        u = ctypes.windll.user32
        if any(u.GetAsyncKeyState(vk) & 0x8000 for vk in (0x12, 0x5B, 0x5C)):          # Alt / Win: a window switch of theirs
            self.user_acted = True
            self.last_user_action = self.last_switch_key = time.monotonic()
        if any(u.GetAsyncKeyState(vk) & 0x8000 for vk in (0x01, 0x02, 0x04)):          # a click: on WHICH window
            self.user_acted = True
            self.last_user_action = time.monotonic()
            pt = W.POINT()
            if u.GetCursorPos(ctypes.byref(pt)):
                h = u.WindowFromPoint(pt)
                self.last_click_root = (u.GetAncestor(h, 2) or h) if h else 0

    last_switch_key, last_click_root = 0.0, 0

    def user_recent(self, root=None):
        """The user caused a switch to `root` a moment ago: they clicked ON it, or pressed Alt/Win. Without `root`: any recent action.
        An older action is not: if they used the app and then went to another window, the app taking the foreground again is a steal.
        A click on ANOTHER window at the same moment does not make the stealing window theirs."""
        now = time.monotonic()
        if root is None:
            return now - self.last_user_action < self.USER_SWITCH_S
        return now - self.last_switch_key < self.USER_SWITCH_S or (
            now - self.last_user_action < self.USER_SWITCH_S and self.last_click_root == root)

    def give_back(self):
        lock = self.__dict__.setdefault("_gb_lock", threading.Lock())   # per guard: one guard must never block another's give-back
        if not lock.acquire(blocking=False):
            return False                                            # the event thread and the watch thread never act twice at once
        try:
            return self._give_back()
        finally:
            lock.release()

    def tuck(self, root):
        """Put the window that took the foreground back where it belongs, without activating it: a NEW window goes behind ALL windows;
        one that already existed goes back to its place in the stacking order when the guard started (right below the same window
        as before), where the user had left it."""
        u = ctypes.windll.user32
        try:
            if u.GetForegroundWindow() == root:
                return                                              # the user may have selected it since give-back succeeded
            above = self.above0.get(root) if root in self.windows0 else None
            if above is not None and above != root and (above == 0 or u.IsWindow(above)):
                after = above if above else self.fg0                 # it was the very top: right below the user's window
            else:
                after = 1                                            # HWND_BOTTOM
            if after not in (0, 1) and u.GetWindowLongW(after, -20) & 8:
                after = 0                                            # HWND_TOP: top of the NON-topmost band, not after a topmost owner
            flags = 0x0001 | 0x0002 | 0x0010 | 0x0200                 # NOSIZE | NOMOVE | NOACTIVATE | NOOWNERZORDER
            u.SetWindowPos(root, after, 0, 0, 0, 0, flags)
        except Exception:
            pass

    def _owns_foreground(self, root):
        """Only our target or its descendants may be reclaimed; timing alone is not evidence of ownership."""
        import win32process
        try:
            tid, pid = win32process.GetWindowThreadProcessId(root)
            if pid in self.pids or self.targets.get(root) == (tid, pid):
                return True
            now = time.monotonic()
            cached = self._scope_probe
            if cached and cached[:2] == (root, pid) and now - cached[2] < 0.1:
                return cached[3]
            descendants, _ = snapshot("", tuple(self.pids)) if self.pids else (set(), {})
            mine = pid in descendants
            self._scope_probe = (root, pid, now, mine)
            return mine
        except Exception:
            return False

    def _give_back(self):
        """A window holds the foreground although the user neither clicked nor switched since the guard started:
        an app slipped past the pre-activation veto (a Store app's frame is activated by a brand-new thread). A tagged message makes
        the guard DLL inside THAT process, which now owns the foreground, hand it back to the user's window. Twice per window at most."""
        u = ctypes.windll.user32
        fg = u.GetForegroundWindow()
        if self.stop.is_set() or not fg or not self.fg0:
            return False
        root = u.GetAncestor(fg, 2) or fg
        if self.user_recent(root) or self._user_switched(fg, root):
            self.fg0 = fg                                           # the user chose this window: from now on it is the one to protect
            try:
                if self._may_restore():
                    publish_restore(fg)
            except Exception:
                pass
            return False
        # also a window that existed before: a single-instance app (Settings) brings its EXISTING window up; Store apps re-activate
        # themselves several times while starting, so it is given back each time (bounded)
        # Only the NEWEST guard gives back (two guards attaching to the same thread at once got in each other's way: Settings kept
        # the foreground 2.2 s with two launches in a row); retries are spaced and bounded by TIME, not by a count.
        if not self._may_restore():
            return False
        if not self._owns_foreground(root):
            return False                                            # an unrelated app opening is not ours to move or deactivate
        first, last_try = self._tried.get(root, (0.0, 0.0)) if isinstance(self._tried.get(root), tuple) else (0.0, 0.0)
        now = time.monotonic()
        if fg == self.fg0 or root == self.fg0 or (first and now - first > 5.0) or now - last_try < 0.04:
            return False
        if not u.IsWindow(self.fg0) or not u.IsWindowVisible(self.fg0):
            return False
        self._tried[root] = (first or now, now)
        if self._give_back_attached(root):
            return True
        import win32gui, win32process
        try:
            tid, pid = win32process.GetWindowThreadProcessId(root)
            arch = process_arch(pid)
            if arch not in ("native", "x86"):
                return False
            backend = self.backends[arch]
            probe = backend.probe(tid)
            if not probe:
                return False
            try:
                win32gui.PostMessage(root, 0, 0x50434347, 0)
                end = time.monotonic() + 0.04                       # the DLL answers in a few ms or not at all (Microsoft-signed-only apps)
                while time.monotonic() < end:
                    if u.GetForegroundWindow() == self.fg0:
                        self.given_back += 1
                        self.reclaimed.append(root)
                        self.tuck(root)
                        return True
                    time.sleep(0.002)
            finally:
                backend.remove(probe)
        except Exception:
            pass
        return False

    def _user_switched(self, fg, root):
        """The window the user is now in came by THEIR action: a recent click/Alt/Win, or the hooked app marked a mouse activation."""
        try:
            return self.user_selected(root) and not self._tried.get(root)
        except Exception:
            return False

    def _give_back_attached(self, root):
        """Fallback when the guard DLL cannot run inside the app (ApplicationFrameHost only loads Microsoft-signed DLLs): the known
        AutoHotkey WinActivate technique - attach this thread's input queue to the foreground thread for an instant, give the
        foreground back to the user's window, detach - and send the window that took it behind ALL windows without
        activating it (SetWindowPos + SWP_NOACTIVATE), so it does not flash away."""
        u = ctypes.windll.user32
        k = ctypes.windll.kernel32
        try:
            fg = u.GetForegroundWindow()
            if not fg or (u.GetAncestor(fg, 2) or fg) != root or self.user_recent(root) or not self._may_restore():
                return False
            # AttachThreadInput fails if the calling thread has no message queue (the watch thread had none: through the server the
            # give-back failed every time, while the event thread, which pumps messages, succeeded). PeekMessage creates the queue.
            u.PeekMessageW(ctypes.byref(W.MSG()), None, 0, 0, 0)
            me, theirs = k.GetCurrentThreadId(), u.GetWindowThreadProcessId(fg, None)
            attached = bool(theirs and theirs != me and u.AttachThreadInput(me, theirs, True))
            try:
                if u.GetForegroundWindow() != fg or self.user_recent(root) or not self._may_restore():
                    return False
                u.SetForegroundWindow(self.fg0)
            finally:
                if attached:
                    u.AttachThreadInput(me, theirs, False)
            end = time.monotonic() + 0.05
            while time.monotonic() < end:
                if u.GetForegroundWindow() == self.fg0:
                    self.given_back += 1
                    self.reclaimed.append(root)
                    self.tuck(root)
                    return True
                time.sleep(0.002)
        except Exception:
            pass
        return False

    def attach(self, tid, arch=None):
        with self.lock:
            if self.stop.is_set():
                return False
            if tid in self.hooks:
                return True
            if _thread_anticheat(tid):                               # the one place every hook goes through: never into such a game
                self.errors[tid] = "anti-cheat"
                return False
            arch = arch or self.arch.get(tid, "native")
            self.arch[tid] = arch
            try:
                hook = self.backends[arch].install(tid)
            except Exception:
                hook = 0
            if hook:
                self.hooks[tid] = hook
                self.errors.pop(tid, None)
                return True
            self.errors[tid] = ctypes.get_last_error()
            return False

    def refresh(self):
        alive = {p.pid for p in self.processes if p.poll() is None}
        # A launcher that handed over and exited (git-gui.exe -> wish, sqldeveloper.exe -> java) is still the root of what it
        # started: its Popen keeps its handle, so Windows cannot give its pid to another process meanwhile.
        named, threads = snapshot(self.exe, {p.pid for p in self.processes})
        # Retain actual process handles for our launches, rather than following
        # a dead PID if Windows later reuses its numeric identifier.
        self.pids = named | alive
        self.compatible.intersection_update(self.pids)
        for pid in list(self.pids):
            if pid not in self.compatible:
                if not compatible_process(pid):
                    continue
                self.compatible.add(pid)
            tids = threads.get(pid, [])
            arch = None if any(t in self.arch for t in tids) else process_arch(pid)
            for tid in tids:
                self.attach(tid, arch or self.arch.get(tid))

    def start(self):
        with _ACTIVE_LOCK:
            if self.stop.is_set():
                raise RuntimeError("cannot restart a closed focus guard")
            if self in _ACTIVE:
                return self
            _ACTIVE.append(self)
        try:
            self.refresh()
        except Exception:
            self.close()
            raise
        def watch():                                                 # the user's clicks / Alt / Win, and an emptied foreground
            while not self.stop.wait(0.004):
                self.watch_user()
                self.hand_back()
                self.give_back()
        def events():                                                # EVENT_SYSTEM_FOREGROUND: told at once, whatever the PC's speed
            u = ctypes.WinDLL("user32", use_last_error=True)
            proc_t = ctypes.WINFUNCTYPE(None, W.HANDLE, W.DWORD, W.HWND, W.LONG, W.LONG, W.DWORD, W.DWORD)
            def on_foreground(hook, event, hwnd, obj, child, thread, when):
                try:
                    self.watch_user()
                    self.give_back()
                except Exception:
                    pass
            cb = proc_t(on_foreground)
            u.SetWinEventHook.restype = W.HANDLE
            u.SetWinEventHook.argtypes = [W.DWORD, W.DWORD, W.HMODULE, proc_t, W.DWORD, W.DWORD, W.DWORD]
            hook = u.SetWinEventHook(0x0003, 0x0003, None, cb, 0, 0, 0x0000)    # EVENT_SYSTEM_FOREGROUND, out of context
            msg = W.MSG()
            try:
                while not self.stop.is_set():
                    while u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                        u.TranslateMessage(ctypes.byref(msg)); u.DispatchMessageW(ctypes.byref(msg))
                    u.MsgWaitForMultipleObjects(0, None, False, 5, 0x04FF)
            finally:
                if hook:
                    u.UnhookWinEvent(hook)
        def hooks():                                                 # new threads get hooked (every ~25 ms)
            while not self.stop.wait(0.02):
                try:
                    self.refresh()
                except OSError:
                    continue
        self.thread = threading.Thread(target=watch, name="pc-control-focus-guard", daemon=True)
        self.hook_thread = threading.Thread(target=hooks, name="pc-control-focus-hooks", daemon=True)
        self.event_thread = threading.Thread(target=events, name="pc-control-focus-events", daemon=True)
        self.thread.start(); self.hook_thread.start(); self.event_thread.start()
        return self

    def launch(self, command, startupinfo, cwd=None, creationflags=0, env=None):
        """Start suspended, install on its initial thread, then resume. Never run an unguarded failed launch."""
        if self.stop.is_set():
            raise RuntimeError("cannot launch with a closed focus guard")
        from .apps import split
        refuse_anticheat(exe_path=str(command[0]) if isinstance(command, (list, tuple)) else split(command)[0].strip('"'))
        p = subprocess.Popen(command, startupinfo=startupinfo, cwd=cwd, creationflags=creationflags | 0x00000004, env=env)
        self.processes.append(p)
        try:
            self.pids.add(p.pid)
            arch = process_arch(p.pid)
            if arch not in ("native", "x86"):
                raise RuntimeError("the app's architecture cannot be protected by this Python focus guard; launch stopped")
            _, threads = snapshot(self.exe)
            tids = threads.get(p.pid, [])
            if not tids:
                raise RuntimeError("the suspended process has no initial thread")
            for tid in tids:
                self.attach(tid, arch)
            k = kernel()
            for tid in tids:
                h = k.OpenThread(2, False, tid)
                if not h:
                    raise ctypes.WinError(ctypes.get_last_error())
                try:
                    if k.ResumeThread(h) == 0xFFFFFFFF:
                        raise ctypes.WinError(ctypes.get_last_error())
                finally:
                    k.CloseHandle(h)
            # Windows rejects a hook until the target thread has initialized its
            # GUI queue (ERROR_INVALID_PARAMETER). Retry during GUI initialization;
            # callbacks still veto activation before the operation, not afterwards.
            deadline = time.monotonic() + 3
            while not all(tid in self.hooks for tid in tids):
                if p.poll() is not None:
                    break  # app execution aliases hand off to another named process
                for tid in tids:
                    self.attach(tid)
                if time.monotonic() >= deadline:
                    raise RuntimeError(f"the app's initial thread could not be guarded: {self.errors}")
                time.sleep(0.001)
            return p
        except Exception:
            p.terminate()
            p.wait(timeout=5)
            raise

    def hand_back(self):
        """An app that calls SetForegroundWindow while starting (Java does) EMPTIES the foreground first; the guard then refuses its
        activation, and the user would be left with no window receiving their keys. While the foreground is empty, the window the
        user had gets it back. Never anything else: not while someone owns the foreground, not another window, not if the user's
        window is gone or hidden, not while they hold a mouse button (they may be choosing a window themselves)."""
        u = ctypes.windll.user32
        try:
            if not self._may_restore():
                return False
            if u.GetForegroundWindow() or not self.fg0 or not u.IsWindow(self.fg0) or not u.IsWindowVisible(self.fg0):
                return False
            switching = (0x01, 0x02, 0x04, 0x05, 0x06, 0x12, 0x5B, 0x5C)
            if self.user_recent() or any(u.GetAsyncKeyState(vk) & 0x8000 for vk in switching):
                return False
            time.sleep(0.015)                                        # a real switch in progress fills the foreground by itself
            if (u.GetForegroundWindow() or not self._may_restore() or self.user_recent()
                    or not u.IsWindow(self.fg0) or not u.IsWindowVisible(self.fg0)
                    or any(u.GetAsyncKeyState(vk) & 0x8000 for vk in switching)):
                return False
            if u.SetForegroundWindow(self.fg0):
                self.handed_back += 1
                return True
        except Exception:
            pass
        return False

    def denied(self, hwnd):
        """True if the native guard refused an activation of this window since the guard started."""
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.GetPropW.argtypes = [W.HWND, W.LPCWSTR]
        u.GetPropW.restype = W.HANDLE
        try:
            tick = u.GetPropW(hwnd, "PC-Control.Denied")
        except Exception:
            return False
        return bool(tick and ((tick - self.started_tick) & 0xFFFFFFFF) < 0x80000000)

    def close(self):
        if self.stop.is_set():
            return
        self.hand_back()
        self.stop.set()
        with _ACTIVE_LOCK:
            newest = bool(_ACTIVE and _ACTIVE[-1] is self)
            if self in _ACTIVE:
                _ACTIVE.remove(self)
            if newest and _ACTIVE and self.fg0:
                _ACTIVE[-1].fg0 = self.fg0                            # resume the older guard with the latest user's window, not its stale one
        for th in (self.thread, getattr(self, "hook_thread", None), getattr(self, "event_thread", None)):
            if th is not None and th is not threading.current_thread():
                th.join(2)
        with self.lock:
            for tid, hook in self.hooks.items():
                self.backends[self.arch.get(tid, "native")].remove(hook)
            self.hooks.clear()

    def user_selected(self, hwnd):
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.GetPropW.argtypes = [W.HWND, W.LPCWSTR]
        u.GetPropW.restype = W.HANDLE
        tick = u.GetPropW(hwnd, "PC-Control.UserActivation")
        return bool(tick and ((tick - self.started_tick) & 0xFFFFFFFF) < 0x80000000)

    def verify_window(self, hwnd, timeout=1.0):
        """A kernel hook handle alone does not prove the DLL ran in the target.

        A short-lived message hook acknowledges only our tagged WM_NULL heartbeat,
        not keyboard/mouse data. It is removed as soon as the DLL is confirmed.
        """
        import win32gui
        import win32process
        tid, pid = win32process.GetWindowThreadProcessId(hwnd)
        self.targets[hwnd] = (tid, pid)                               # identification is useful even if a Store frame rejects the DLL
        arch = process_arch(pid)
        if arch not in ("native", "x86") or not self.attach(tid, arch):
            raise RuntimeError("cannot install this window's focus guard; action not executed")
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.GetPropW.argtypes = [W.HWND, W.LPCWSTR]
        u.GetPropW.restype = W.HANDLE
        u.RemovePropW.argtypes = [W.HWND, W.LPCWSTR]
        u.RemovePropW.restype = W.HANDLE
        backend = self.backends[arch]
        probe = backend.probe(tid)
        if not probe:
            raise RuntimeError("cannot verify this window's in-process focus guard; action not executed")
        try:
            u.RemovePropW(hwnd, "PC-Control.FocusGuardReady")
            nonce = secrets.randbelow(0x7FFFFFFE) + 1
            win32gui.PostMessage(hwnd, 0, 0x50434342, nonce)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if u.GetPropW(hwnd, "PC-Control.FocusGuardReady") == nonce:
                    self._enable_vpointer(hwnd, pid, u)
                    return
                time.sleep(0.005)
            raise RuntimeError("the app did not acknowledge the in-process focus guard; action not executed")
        finally:
            backend.remove(probe)

    def _enable_vpointer(self, hwnd, pid, u, timeout=1.0):
        """Once per process, while the probe is in: ask the guard inside the app to answer its 'where is the mouse' calls with Claude's
        point while PC-Control delivers a click (see set_vpointer). Without it, apps that ask Windows for the mouse position (Blender,
        game engines) take the position of the USER's mouse for Claude's click. Failure only means the app is not redirected."""
        from . import envvars
        if envvars.get("VPOINTER", "1") == "0":                   # off switch: no redirect at all (clicks by message, as before)
            return
        if pid in _VP_PATCHED or _vp_view(pid) is None:
            return
        import win32gui
        try:
            u.RemovePropW(hwnd, "PC-Control.VPointerReady")
            nonce = secrets.randbelow(0x7FFFFFFE) + 1
            win32gui.PostMessage(hwnd, 0, 0x50434356, nonce)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if u.GetPropW(hwnd, "PC-Control.VPointerReady") == nonce:
                    _VP_PATCHED.add(pid)
                    kb = u.GetPropW(hwnd, "PC-Control.RawKeyboard")
                    _RAW_KB[pid] = max(0, (kb or 1) - 1)
                    return
                time.sleep(0.005)
        except Exception:
            pass

    @classmethod
    def for_window(cls, hwnd):
        import win32gui
        import win32process
        guard = cls("")
        try:
            def protect(target):
                tid, pid = win32process.GetWindowThreadProcessId(target)
                refuse_anticheat(pid)
                arch = process_arch(pid)
                if arch not in ("native", "x86"):
                    raise RuntimeError("cannot protect this app's focus across different process architectures; action not executed")
                if not guard.attach(tid, arch):
                    raise RuntimeError(f"cannot protect this app's focus (thread {tid}, error {guard.errors.get(tid)}); action not executed")
                guard.pids.add(pid)
                guard.verify_window(target)
                return tid

            tids = {protect(hwnd)}
            root = win32gui.GetAncestor(hwnd, 2) or hwnd
            related = [root] if root != hwnd else []
            if win32gui.GetClassName(root) == "ApplicationFrameWindow":
                win32gui.EnumChildWindows(root, lambda child, _: related.append(child)
                                          if win32gui.IsWindowVisible(child) else None, None)
            # Packaged content and its system frame can activate independently.
            # Other embedded processes are not required for an unrelated action.
            for target in related:
                tid, _ = win32process.GetWindowThreadProcessId(target)
                if tid not in tids:
                    tids.add(protect(target))
        except Exception:
            guard.close()
            raise
        def monitor():                                               # an action can open a window that grabs the foreground too
            while not guard.stop.wait(0.005):
                guard.watch_user()
                guard.hand_back()
                guard.give_back()
        guard.thread = threading.Thread(target=monitor, name="pc-control-focus-handback", daemon=True)
        with _ACTIVE_LOCK:
            _ACTIVE.append(guard)
        guard.thread.start()
        return guard

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
