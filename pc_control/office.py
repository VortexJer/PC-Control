"""Excel (and saving in Word/Excel) through COM, reached from the WINDOW itself: the right instance even if several are open, also on
the hidden desktop. Like Word, Claude never uses the user's selection: cells are written by address (B3, Sheet2!A1), so the user can
keep working in the same workbook. If Excel is busy because the user is editing a cell, COM calls are refused for a while: we say so.
"""
import re
from . import word

CELL = re.compile(r"^\s*(?:(?:'([^']+)'|([^!]+))!)?\$?([A-Za-z]{1,3})\$?(\d{1,7})(?::\$?([A-Za-z]{1,3})\$?(\d{1,7}))?\s*$")


def is_excel(hwnd):
    import win32gui
    try:
        return win32gui.GetClassName(hwnd) == "XLMAIN"
    except Exception:
        return False


def is_cell(target):
    return bool(CELL.match(str(target or ""))) and not str(target).strip().isdigit()


def cell_id(hwnd, target):
    """The address behind a look() id that names a cell of the grid ("D2"), or None. Writing such an id through UI Automation reads back
    fine and leaves the sheet empty, so it has to go through write()."""
    from . import core
    t = str(target or "").strip().strip("[]")
    if not t.isdigit():
        return None
    it = core._state.get(hwnd, {}).get("items", {}).get(int(t))
    name = (getattr(it, "name", "") or "").strip()
    if not is_cell(name):
        return None
    try:
        return name if it.ctrl.ControlTypeName == "DataItemControl" else None
    except Exception:
        return None


def excel_app(hwnd):
    """The Excel Application that owns this window (through the window's native object model, not 'the first Excel running')."""
    import pythoncom, win32com.client, win32gui
    pythoncom.CoInitialize()
    desk = win32gui.FindWindowEx(hwnd, 0, "XLDESK", None)
    ch = win32gui.FindWindowEx(desk, 0, "EXCEL7", None) if desk else 0
    if not ch:
        return None
    lres = win32gui.SendMessage(ch, 0x003D, 0, 0xFFFFFFF0)                 # WM_GETOBJECT, OBJID_NATIVEOM
    if not lres:
        return None
    win = win32com.client.Dispatch(pythoncom.ObjectFromLresult(lres, pythoncom.IID_IDispatch, 0))
    return word.call(lambda: win.Application)


def _col(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26); s = chr(65 + r) + s
    return s


def _fmt(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).replace("\t", " ").replace("\r", " ").replace("\n", " ")


def _sheet(app, name):
    wb = word.call(lambda: app.ActiveWorkbook)
    return word.call(lambda: wb.Worksheets(name)) if name else word.call(lambda: app.ActiveSheet)


def summary(hwnd):
    """One line for look(): the active sheet and its used range, and how to read/write cells."""
    try:
        app = excel_app(hwnd)
        sh = word.call(lambda: app.ActiveSheet); wb = word.call(lambda: app.ActiveWorkbook)
        names = [word.call(lambda i=i: wb.Worksheets(i).Name) for i in range(1, min(word.call(lambda: wb.Worksheets.Count), 12) + 1)]
        used = word.call(lambda: sh.UsedRange.Address).replace("$", "")
        return (f"[Excel: sheet «{word.call(lambda: sh.Name)}» used {used}; sheets: {', '.join(names)}. read(window) gives the cells; "
                f"type(window, \"B3\", text) writes a cell (\"=SUM(B2:B9)\" a formula); save: {'+'.join(save_combo(hwnd))}]")
    except Exception:
        return ""


def read(hwnd, start=0, length=6000, sheet=None):
    """The used range of the active (or named) sheet as tab-separated rows, with row numbers and column letters."""
    app = excel_app(hwnd)
    if app is None:
        return None
    sh = _sheet(app, sheet)
    ur = word.call(lambda: sh.UsedRange)
    r0, c0 = word.call(lambda: ur.Row), word.call(lambda: ur.Column)
    vals = word.call(lambda: ur.Value)
    if not isinstance(vals, tuple):
        vals = ((vals,),)
    ncols = max((len(r) for r in vals), default=0)
    lines = ["\t" + "\t".join(_col(c0 + j) for j in range(ncols))]
    for i, row in enumerate(vals):
        cells = [_fmt(v) for v in row]
        if any(cells):
            lines.append(f"{r0 + i}\t" + "\t".join(cells).rstrip("\t"))
    text = "\n".join(lines)
    part = text[start:start + length]
    more = f" | more: read(start={start + len(part)})" if start + len(part) < len(text) else " | end"
    addr = word.call(lambda: ur.Address).replace("$", "")
    return f"Excel sheet «{word.call(lambda: sh.Name)}» {addr} (COM; tab-separated, first column = row number): characters {start}-{start + len(part)} of {len(text)}{more}\n{part}"


def write(hwnd, target, text):
    """Write a cell (or fill a range with the same value) by address. Numbers stay numbers, '=...' is a formula. Reads it back."""
    app = excel_app(hwnd)
    if app is None:
        return None
    m = CELL.match(target)
    sheet = m.group(1) or m.group(2)
    addr = target.split("!")[-1].strip()
    sh = _sheet(app, sheet)
    rng = word.call(lambda: sh.Range(addr))
    t = text.strip()
    if t.startswith("="):
        for prop in ("Formula", "FormulaLocal"):                            # English syntax (SUM, commas) first, then the user's language
            try:
                word.call(setattr, rng, prop, t); break
            except Exception:
                continue
        else:
            return f"did not type: Excel rejected the formula «{t[:60]}» (write it in English syntax, e.g. =SUM(B2:B9), or in the sheet's language)"
    else:
        try:
            num = float(t.replace(",", ".")) if re.fullmatch(r"-?\d+([.,]\d+)?", t) else None
        except ValueError:
            num = None
        word.call(setattr, rng, "Value", num if num is not None else text)
    first = word.call(lambda: rng.Cells(1, 1))
    shown = word.call(lambda: first.Text)
    try:
        bad = bool(word.call(lambda: app.WorksheetFunction.IsError(first)))
    except Exception:
        bad = False
    if set(str(shown)) == {"#"}:                                            # ##### = the column is too narrow, the value is fine
        shown = _fmt(word.call(lambda: first.Value))
    err = " | WARNING: the formula gives an error" if bad else ""
    return (f"ok (Excel through COM: {addr} of «{word.call(lambda: sh.Name)}» now shows «{shown}»){err}")


def save_combo(hwnd):
    """The save shortcut of this Office by its interface language: Spanish uses ctrl+g (ctrl+s is underline there)."""
    import win32gui
    try:
        cls = win32gui.GetClassName(hwnd)
        if cls == "PPTFrameClass":
            pres = _presentation(hwnd)
            app = word.call(lambda: pres.Application)
        else:
            app = excel_app(hwnd) if cls == "XLMAIN" else word._get_app()
        lang = word.call(lambda: app.LanguageSettings.LanguageID(2))                # msoLanguageIDUI
        return ("ctrl", "g") if lang & 0x3FF == 0x0A else ("ctrl", "s")              # primary language 0x0A = Spanish
    except Exception:
        return ("ctrl", "s")


def save(hwnd):
    """ctrl+s for Excel/Word: save the workbook/document through COM if it already has a file. None if not Office."""
    import win32gui
    cls = win32gui.GetClassName(hwnd)
    if cls == "XLMAIN":
        app = excel_app(hwnd)
        wb = word.call(lambda: app.ActiveWorkbook)
        if not word.call(lambda: wb.Path):
            return "did not save: this workbook was never saved, so it has no name yet; the user must choose where (File > Save as)"
        word.call(wb.Save)
        return f"ok (Excel workbook saved through COM: {_disk(word.call(lambda: wb.FullName))})"
    if cls == "OpusApp":
        w = word.window(hwnd)
        if w is None:
            return None
        doc = word.call(lambda: w.Document)
        if not word.call(lambda: doc.Path):
            return "did not save: this document was never saved, so it has no name yet; the user must choose where (File > Save as)"
        word.call(doc.Save)
        return f"ok (Word document saved through COM: {_disk(word.call(lambda: doc.FullName))})"
    if cls == "PPTFrameClass":
        pres = _presentation(hwnd)
        if pres is None:
            return None
        if not word.call(lambda: pres.Path):
            return "did not save: this presentation was never saved, so it has no name yet; the user must choose where (File > Save as)"
        word.call(pres.Save)
        return f"ok (PowerPoint presentation saved through COM: {_disk(word.call(lambda: pres.FullName))})"
    return None


def native_window(hwnd, child_class):
    """The Office object model of a window, through its child window `child_class` (WM_GETOBJECT + OBJID_NATIVEOM). None if absent."""
    import pythoncom, win32com.client, win32gui
    pythoncom.CoInitialize()
    found = []
    win32gui.EnumChildWindows(hwnd, lambda h, _: found.append(h) if win32gui.GetClassName(h) == child_class else None, None)
    for ch in found:
        lres = win32gui.SendMessage(ch, 0x003D, 0, 0xFFFFFFF0)
        if lres:
            return win32com.client.Dispatch(pythoncom.ObjectFromLresult(lres, pythoncom.IID_IDispatch, 0))
    return None


def is_powerpoint(hwnd):
    import win32gui
    try:
        return win32gui.GetClassName(hwnd) == "PPTFrameClass"
    except Exception:
        return False


def powerpoint_text(hwnd):
    """Every slide's text (titles, boxes, tables) and its speaker notes, through COM. None if the presentation cannot be reached."""
    w = native_window(hwnd, "mdiClass")
    pres = word.call(lambda: w.Presentation) if w is not None else None
    if pres is None:
        return None
    out = []
    for n in range(1, word.call(lambda: pres.Slides.Count) + 1):
        sl = word.call(lambda n=n: pres.Slides(n)); out.append(f"--- slide {n} ---")
        for k in range(1, word.call(lambda: sl.Shapes.Count) + 1):
            sh = word.call(lambda k=k: sl.Shapes(k))
            try:
                if word.call(lambda: sh.HasTextFrame) and word.call(lambda: sh.TextFrame.HasText):
                    out.append(word.call(lambda: sh.TextFrame.TextRange.Text))
                elif word.call(lambda: sh.HasTable):
                    t = word.call(lambda: sh.Table)
                    for r in range(1, word.call(lambda: t.Rows.Count) + 1):
                        out.append("\t".join(word.call(lambda r=r, c=c: t.Cell(r, c).Shape.TextFrame.TextRange.Text)
                                             for c in range(1, word.call(lambda: t.Columns.Count) + 1)))
            except Exception:
                continue
        try:
            notes = word.call(lambda: sl.NotesPage.Shapes.Placeholders(2).TextFrame.TextRange.Text).strip()
            if notes:
                out.append(f"(notes) {notes}")
        except Exception:
            pass
    return "\n".join(out)


SLIDE = re.compile(r"^\s*(?:slide|diapositiva)\s*(\d+)\s*[:/]\s*(.+?)\s*(?:\((\d+)\s*,\s*(\d+)\))?\s*$", re.I)
# PpPlaceholderType: the two names a person uses for the boxes of a slide
_PLACEHOLDERS = {"title": (1, 3, 5), "body": (2, 7, 6, 4)}


def is_slide_target(target):
    return bool(SLIDE.match(str(target or "")))


def _presentation(hwnd):
    w = native_window(hwnd, "mdiClass")
    return word.call(lambda: w.Presentation) if w is not None else None


def _kind(shape):
    try:
        return word.call(lambda: shape.PlaceholderFormat.Type)
    except Exception:                                                       # not a placeholder
        return None


def _shape(slide, key):
    """A shape of the slide by 'title' / 'body', its number or its name. None if there is no such one (or several by that name)."""
    shapes = [word.call(lambda k=k: slide.Shapes(k)) for k in range(1, word.call(lambda: slide.Shapes.Count) + 1)]
    k = key.lower()
    if k == "notes":
        return word.call(lambda: slide.NotesPage.Shapes.Placeholders(2))
    named = [s for s in shapes if str(word.call(lambda s=s: s.Name)).lower() == k]
    if len(named) == 1:
        return named[0]
    if k in _PLACEHOLDERS:
        for kind in _PLACEHOLDERS[k]:
            found = [s for s in shapes if _kind(s) == kind]
            if found:
                return found[0]
    if k.isdigit() and 1 <= int(k) <= len(shapes):
        return shapes[int(k) - 1]
    return None


def powerpoint_summary(hwnd):
    """Lines for look(): the slide on screen, its boxes and how to write them. The slide canvas publishes no text field."""
    try:
        w = native_window(hwnd, "mdiClass")
        pres = word.call(lambda: w.Presentation)
        total = word.call(lambda: pres.Slides.Count)
        if not total:
            return "[PowerPoint: the presentation has no slides yet; add one with the New Slide button]"
        sl = word.call(lambda: w.View.Slide)
        boxes = []
        for k in range(1, min(word.call(lambda: sl.Shapes.Count), 20) + 1):
            sh = word.call(lambda k=k: sl.Shapes(k))
            what = ""
            if word.call(lambda: sh.HasTextFrame):
                what = str(word.call(lambda: sh.TextFrame.TextRange.Text)).replace("\r", " / ").replace("\x0b", " / ")[:60]
                what = f" = «{what}»"
            elif word.call(lambda: sh.HasTable):
                what = f" (table {word.call(lambda: sh.Table.Rows.Count)}x{word.call(lambda: sh.Table.Columns.Count)})"
            boxes.append(f"{k} «{word.call(lambda: sh.Name)}»{what}")
        n = word.call(lambda: sl.SlideIndex)
        return (f"[PowerPoint: slide {n} of {total} on screen; boxes: {'; '.join(boxes) or 'none'}. "
                f"type(window, \"slide {n}:title\", text) writes one (title, body, notes, a box number or name; table cell: "
                f"\"slide {n}:2(1,1)\"); appends unless replace=true]")
    except Exception:
        return ""


def powerpoint_write(hwnd, target, text, replace=False):
    """Text into a box of a slide through COM: the user's selection, view and focus stay as they are. Reads it back."""
    pres = _presentation(hwnd)
    if pres is None:
        return None
    n, key, row, col = SLIDE.match(target).groups()
    n = int(n)
    total = word.call(lambda: pres.Slides.Count)
    if not 1 <= n <= total:
        return f"did not type: there is no slide {n} (the presentation has {total})"
    shape = _shape(word.call(lambda: pres.Slides(n)), key)
    if shape is None:
        return f"did not type: slide {n} has no single box «{key}»: look(window) lists them"
    if row:
        if not word.call(lambda: shape.HasTable):
            return f"did not type: «{key}» on slide {n} is not a table"
        table = word.call(lambda: shape.Table)
        r, c = int(row), int(col)
        if not (1 <= r <= word.call(lambda: table.Rows.Count) and 1 <= c <= word.call(lambda: table.Columns.Count)):
            return f"did not type: that table has no cell ({r},{c})"
        shape = word.call(lambda: table.Cell(r, c).Shape)
    if not word.call(lambda: shape.HasTextFrame):
        return f"did not type: «{key}» on slide {n} holds no text"
    rng = word.call(lambda: shape.TextFrame.TextRange)
    new = text.replace("\r\n", "\r").replace("\n", "\r")
    before = "" if replace else str(word.call(lambda: rng.Text))
    if replace:
        word.call(setattr, rng, "Text", new)
    else:
        word.call(rng.InsertAfter, new)
    shown = str(word.call(lambda: shape.TextFrame.TextRange.Text))
    if shown.replace("\x0b", "\r") != (before + new).replace("\x0b", "\r"):
        return f"did not type as asked: the box now reads «{shown[:80]}» (PowerPoint changed it): look to check"
    return f"ok (PowerPoint through COM: slide {n} «{key}» now reads «{shown[:80]}»)"


def _disk(path):
    """Proof that a save reached the disk: the file and the time it was last written."""
    import os, time
    try:
        return f"{path}, written at {time.strftime('%H:%M:%S', time.localtime(os.path.getmtime(path)))}"
    except OSError:
        return f"{path} (could not read its time on disk)"
