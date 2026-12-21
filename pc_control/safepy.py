"""Start a PC-Control module with a Python that ignores the current folder.

`python -m x` and `python -c` put the folder they start in at the head of the import path, and PC-Control's hook and helpers start
from whatever project is open: a `json.py` or a `pc_control/` folder there would run instead of the real module. (`-I` would also
hide per-user installs, and `-P` needs Python 3.11.)"""


def module_args(module, root=None):
    """Interpreter arguments equivalent to `-m module`. `root`: the folder holding the package, for a source tree nobody installed."""
    code = "import sys; sys.path[:] = [p for p in sys.path if p]; "
    if root:
        code += f"{root!r} in sys.path or sys.path.insert(0, {root!r}); "
    return ["-c", code + f"import runpy; runpy.run_module('{module}', run_name='__main__', alter_sys=True)"]
