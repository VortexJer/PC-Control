"""Window-scoped MSAA value setters for text controls lacking a usable UI Automation setter."""
import ctypes
from ctypes import wintypes as W
from functools import lru_cache
import time

import win32gui
from . import policy


@lru_cache(maxsize=1)
def _api():
    import comtypes.client
    from comtypes import GUID
    from comtypes.automation import VARIANT
    interface = comtypes.client.GetModule("oleacc.dll").IAccessible
    api = ctypes.OleDLL("oleacc")
    api.AccessibleObjectFromWindow.argtypes = [W.HWND, W.DWORD, ctypes.POINTER(GUID),
                                               ctypes.POINTER(ctypes.POINTER(interface))]
    api.WindowFromAccessibleObject.argtypes = [ctypes.POINTER(interface), ctypes.POINTER(W.HWND)]
    return api, interface, VARIANT


def _owned(hwnd, native):
    return bool(native and win32gui.IsWindow(native)
                and (native == hwnd or win32gui.IsChild(hwnd, native)))


def _inside(point, rect):
    x, y = point
    left, top, width, height = rect
    return width > 0 and height > 0 and left <= x < left + width and top <= y < top + height


def _at_point(hwnd, point, host=None):
    if not win32gui.IsWindow(hwnd) or win32gui.IsIconic(hwnd):
        raise ValueError("the window is missing or minimized; use an accessible field id")
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    if not _inside(point, (left, top, right - left, bottom - top)):
        raise ValueError("the point is outside this window")
    api, interface, variant = _api()
    for native in dict.fromkeys((host or hwnd, hwnd)):
        if not _owned(hwnd, native):
            raise ValueError("the native host does not belong to this window")
        obj = ctypes.POINTER(interface)()
        try:
            api.AccessibleObjectFromWindow(native, 0xFFFFFFFC, ctypes.byref(interface._iid_), ctypes.byref(obj))
            if not obj:
                continue
            hit = obj.accHitTest(*point)
            hit = hit.value if isinstance(hit, variant) else hit
            if isinstance(hit, int):
                child = hit
            elif hit is not None:
                obj, child = hit.QueryInterface(interface), 0
            else:
                continue
        except Exception:
            continue
        for depth in range(16):
            owner = W.HWND()
            api.WindowFromAccessibleObject(obj, ctypes.byref(owner))
            if not _owned(hwnd, owner.value):
                if depth == 0:
                    raise ValueError("the accessible object belongs to a different window")
                break
            role = obj.accRole[child]
            if role == 0x2A:                             # ROLE_SYSTEM_TEXT, not a document, button or static label
                if not _inside(point, obj.accLocation(child)):
                    raise ValueError("the accessible text is no longer at that point")
                return obj, child
            if child:
                child = 0
            else:
                try:
                    parent = obj.accParent
                    if parent is None:
                        break
                    obj = parent.QueryInterface(interface)
                except Exception:
                    break
    return None


def write_at(hwnd, point, text, replace=False, host=None, busy=None):
    """None means no MSAA text target. A definitive result must not fall through to blind keyboard input."""
    try:
        point = tuple(map(int, point))
        if len(point) != 2 or not isinstance(text, str):
            raise ValueError("give a screen point and text")
        found = _at_point(hwnd, point, host)
    except (ValueError, TypeError, OverflowError) as error:
        return f"did not type: {error}"
    except Exception:
        return None
    if found is None:
        return None
    obj, child = found
    try:
        state = obj.accState[child]
        if not isinstance(state, int):
            return "did not type: the accessible text state could not be verified"
        if state & (0x01 | 0x40 | 0x8000 | 0x10000):
            return "did not type: the accessible text is disabled, read-only or not visible"
        name = obj.accName[child] or ""
        policy.check_type("auto", name, bool(state & 0x20000000))
        old = None if replace else obj.accValue[child]
        if not replace and not isinstance(old, str):
            return "did not type: the old accessible value is unknown; append would risk replacing it"
        value = text if replace else old + text
        if busy is not None and busy():
            return "did not type: you are working in this window; your input was left untouched"
    except PermissionError:
        return "did not type: this accessible field is protected; its value was not read or changed"
    except Exception:
        return "did not type: this accessible field could not be verified"
    try:
        obj.accValue[child] = value
    except Exception:
        return "did not confirm typing: this MSAA control rejected the value setter; check before retrying"
    normalize = lambda s: s.replace("\r\n", "\n").replace("\r", "\n")
    for attempt in range(5):
        try:
            actual = obj.accValue[child]
            if isinstance(actual, str) and normalize(actual) == normalize(value):
                return "ok (MSAA value setter; exact text read back, no focus or keyboard input used)"
        except Exception:
            break
        if attempt < 4:
            time.sleep(0.03)
    return "unconfirmed: the MSAA setter returned but exact readback did not match; look before retrying"
