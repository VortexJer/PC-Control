"""Multiword application aliases consume their name, not the caller's arguments. No windows are opened."""
from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pc_control import apps


class AliasTests(unittest.TestCase):
    def test_aliases_keep_only_explicit_arguments(self):
        names = [name for name in apps.ALIASES if " " in name]
        suffixes = ("", ' "C:/own notes/example.txt"', '\t--new-window "C:/own notes"')
        for backend in ("PATH", "App Paths (registry)"):
            for name in names:
                target = apps.ALIASES[name]
                program = f"C:/Installed Apps/{target}.exe"
                for suffix in suffixes:
                    with self.subTest(backend=backend, name=name, suffix=suffix), ExitStack() as stack:
                        stack.enter_context(patch.object(apps.os.path, "isfile", return_value=False))
                        stack.enter_context(patch.object(apps.os.path, "isdir", return_value=False))
                        stack.enter_context(patch.object(apps, "start_menu_shortcuts", return_value={}))
                        stack.enter_context(patch.object(apps, "store_apps", return_value={}))
                        lookup = lambda value: program if value in (target, target + ".exe") else None
                        stack.enter_context(patch.object(apps.shutil, "which",
                                                        side_effect=lookup if backend == "PATH" else lambda _: None))
                        stack.enter_context(patch.object(apps, "_app_paths",
                                                        side_effect=lookup if backend != "PATH" else lambda _: None))
                        command = f"  {name.upper()}{suffix}  "
                        self.assertEqual(apps.resolve(command),
                                         (f'"{program}" {suffix.strip()}'.strip(), backend, target))

    def test_quoted_alias_keeps_its_arguments(self):
        lookup = lambda value: "C:/Tools/code.cmd" if value == "code" else None
        with patch.object(apps.shutil, "which", side_effect=lookup), \
             patch.object(apps, "_app_paths", return_value=None):
            self.assertEqual(apps.resolve('"visual studio code" --new-window'),
                             ('"C:/Tools/code.cmd" --new-window', "PATH", "code"))

    def test_existing_paths_are_not_aliases(self):
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "bloc de notas.exe"
            executable.touch()
            command = f'"{executable}" --own-argument'
            self.assertEqual(apps.resolve(command), (command, "as written", "bloc de notas"))

    def test_complete_installed_name_takes_precedence_over_alias_prefix(self):
        name = "Visual Studio Code - Insiders"
        for backend in ("shortcut", "Store"):
            with self.subTest(backend=backend), ExitStack() as stack:
                stack.enter_context(patch.object(apps.shutil, "which",
                                                side_effect=lambda n: "C:/code.cmd" if n == "code" else None))
                stack.enter_context(patch.object(apps, "_app_paths", return_value=None))
                lnks = {name.casefold(): "own.lnk"} if backend == "shortcut" else {}
                store = {name.casefold(): "Own.Code_123!App"} if backend == "Store" else {}
                stack.enter_context(patch.object(apps, "start_menu_shortcuts", return_value=lnks))
                stack.enter_context(patch.object(apps, "store_apps", return_value=store))
                stack.enter_context(patch.object(apps, "_shortcut_target", return_value=("C:/Insiders.exe", "")))
                expected = ('"C:/Insiders.exe"', "Start menu shortcut", "insiders")
                if backend == "Store":
                    expected = ('explorer.exe "shell:AppsFolder\\Own.Code_123!App"', "Store app", "explorer")
                self.assertEqual(apps.resolve(name), expected)

    def test_environment_paths_expand_only_the_executable(self):
        with tempfile.TemporaryDirectory(prefix="pc-control own alias ") as directory, ExitStack() as stack:
            executable = Path(directory) / "own app.exe"
            executable.touch()
            stack.enter_context(patch.dict(os.environ, {"PCC_OWN_DIR": directory,
                                                        "PCC_OWN_EXE": str(executable),
                                                        "PCC_OWN_LITERAL": "must-not-expand"}))
            suffix = '--own-argument "%PCC_OWN_LITERAL%"'
            paths = ("%PCC_OWN_EXE%", '"%PCC_OWN_EXE%"',
                     f"%PCC_OWN_DIR%{os.sep}own app.exe", f'"%PCC_OWN_DIR%{os.sep}own app.exe"')
            for path in paths:
                with self.subTest(path=path):
                    self.assertEqual(apps.resolve(f"{path} {suffix}"),
                                     (f'"{executable}" {suffix}', "expanded executable path", "own app"))

    def test_unquoted_spaced_executable_paths_are_quoted(self):
        with tempfile.TemporaryDirectory(prefix="pc-control own path ") as directory:
            executable = Path(directory) / "own executable.exe"
            executable.touch()
            for separator in (" ", "\t"):
                with self.subTest(separator=separator):
                    command = str(executable) + separator + '--own-argument "literal value"'
                    expected = f'"{executable}" --own-argument "literal value"'
                    self.assertEqual(apps.resolve(command), (expected, "quoted executable path", "own executable"))

    def test_missing_or_nonmatching_names_are_not_guessed(self):
        with ExitStack() as stack:
            stack.enter_context(patch.object(apps.shutil, "which", return_value=None))
            stack.enter_context(patch.object(apps, "_app_paths", return_value=None))
            stack.enter_context(patch.object(apps, "start_menu_shortcuts", return_value={}))
            stack.enter_context(patch.object(apps, "store_apps", return_value={}))
            for command in ("", "vs codec", '"unfinished', "visual studio code"):
                with self.subTest(command=command):
                    self.assertEqual(apps.resolve(command), (command, "", None))

    def test_registered_script_launchers_use_only_local_installation_metadata(self):
        for location, expected in (("own.exe", True), ("bin/own.exe", True),
                                   ("other/own.exe", False), (None, False)):
            with self.subTest(location=location), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                wrapper = root / "bin" / "own.CMD"
                wrapper.parent.mkdir()
                wrapper.touch()
                target = None
                if location:
                    executable = root / location
                    executable.parent.mkdir(exist_ok=True)
                    executable.touch()
                    (executable.parent / "icudtl.dat").touch()
                    target = str(executable)
                with patch.object(apps, "_app_paths", return_value=target) as registered:
                    self.assertEqual(apps.chromium_like(str(wrapper)), expected)
                    registered.assert_called_once_with("own.exe")


def installed_check():
    for name in ("bloc de notas", "explorador de archivos"):
        for suffix in ("", ' "C:/pc-control-own-nonexistent-argument.txt"'):
            resolved, how, executable = apps.resolve(name + suffix)
            program, arguments = apps.split(resolved)
            assert os.path.isfile(program), (name, resolved, how)
            assert executable == apps.ALIASES[name], (name, executable)
            assert arguments == suffix.strip(), (name, arguments)
            print(f"Installed {name}: {how}; arguments={arguments!r}")
    print("installed alias verification passed")


def expanded_launch_check():
    with patch.dict(os.environ, {"PCC_OWN_EXE": sys.executable, "PCC_OWN_LITERAL": "must-not-expand"}):
        command = '\"%PCC_OWN_EXE%\" -I -c "import sys; print(sys.argv[1])" "%PCC_OWN_LITERAL%"'
        resolved, how, executable = apps.resolve(command)
        assert executable == Path(sys.executable).stem.lower(), (executable, resolved)
        assert how == "expanded executable path", how
        result = subprocess.run(resolved, capture_output=True, text=True, timeout=5,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        assert result.returncode == 0, (result.returncode, result.stderr)
        assert result.stdout.strip() == "%PCC_OWN_LITERAL%", result.stdout
    print("expanded executable launch verification passed")


def installed_wrapper_check():
    wrapper = apps.shutil.which("code")
    assert wrapper and Path(wrapper).suffix.lower() in (".cmd", ".bat"), wrapper
    target = apps._app_paths(Path(wrapper).stem + ".exe")
    assert target and apps.chromium_like(target), target
    assert apps.chromium_like(wrapper), wrapper
    print("installed Chromium wrapper verification passed")


def spaced_launch_check():
    from pc_control import core
    system = Path(os.environ["SystemRoot"]) / "System32"
    with tempfile.TemporaryDirectory(prefix="pc-control own native ") as directory:
        program = Path(directory) / "own lookup.exe"
        shutil.copyfile(system / "where.exe", program)
        command = f'{program} /Q cmd.exe'
        resolved, how, executable = apps.resolve(command)
        assert core._exe_of(resolved) == str(program), resolved
        assert core.app_dir(resolved) == directory, (resolved, directory)
        assert executable == "own lookup" and how == "quoted executable path", (executable, how)
        result = subprocess.run(resolved, capture_output=True, text=True, timeout=5,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        assert result.returncode == 0, (result.returncode, result.stderr)
    print("spaced executable launch verification passed")


if __name__ == "__main__":
    if sys.argv[1:] == ["--installed"]:
        installed_check()
    elif sys.argv[1:] == ["--expanded"]:
        expanded_launch_check()
    elif sys.argv[1:] == ["--wrapper"]:
        installed_wrapper_check()
    elif sys.argv[1:] == ["--spaced"]:
        spaced_launch_check()
    else:
        result = unittest.main(exit=False)
        if result.result.wasSuccessful():
            print("application alias verification passed")
        sys.exit(not result.result.wasSuccessful())
