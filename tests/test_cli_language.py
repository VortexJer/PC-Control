"""User CLI follows Windows/overrides; managed model instructions stay in English."""
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pc_control import cli, codex, ui_text


class CliLanguageTests(unittest.TestCase):
    def test_windows_detection_and_explicit_priority(self):
        cases = (("", "", 0x040A, "es"), ("", "", 0x0409, "en"),
                 ("en", "es", 0x040A, "en"), ("  ES-es  ", "en", 0x0409, "es"),
                 ("fr", "", 0x040A, "es"), ("", "es", 0x0409, "es"))
        for forced, legacy, windows, expected in cases:
            with self.subTest(forced=forced, legacy=legacy, windows=windows), \
                 patch.dict(os.environ, {"PC_CONTROL_LANG": forced, "PCSIGHT_LANG": legacy}), \
                 patch.object(ui_text.ctypes.windll.kernel32, "GetUserDefaultUILanguage", return_value=windows):
                self.assertEqual(cli._t("en", "es"), expected)
        with patch.dict(os.environ, {"PC_CONTROL_LANG": "", "PCSIGHT_LANG": ""}), \
             patch.object(ui_text.ctypes.windll.kernel32, "GetUserDefaultUILanguage", side_effect=OSError):
            self.assertEqual(cli._t("en", "es"), "en")

    def test_real_cli_help_pause_resume_in_both_languages(self):
        with tempfile.TemporaryDirectory(prefix="pcc-cli-language-") as temporary:
            for language, help_text, paused, resumed in (
                ("es", "manejar aplicaciones de Windows", "pausado", "reanudado"),
                ("en", "see and operate Windows apps", "paused", "resumed"),
            ):
                environment = {**os.environ, "PC_CONTROL_LANG": language, "PC_CONTROL_HOME": temporary,
                               "PYTHONIOENCODING": "utf-8"}
                for arguments, expected in ((("--help",), help_text), (("pause",), paused), (("resume",), resumed)):
                    with self.subTest(language=language, arguments=arguments):
                        result = subprocess.run([sys.executable, "-m", "pc_control.cli", *arguments], cwd=ROOT,
                                                env=environment, capture_output=True, text=True, encoding="utf-8",
                                                timeout=5)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertIn(expected, result.stdout)
                self.assertFalse((Path(temporary) / "PAUSE").exists())

    def test_install_uninstall_both_clients_and_model_text(self):
        for language, installed, removed in (("en", "MCP server registered", "removed"),
                                              ("es", "servidor MCP registrado", "eliminad")):
            for client in ("claude", "codex"):
                with self.subTest(language=language, client=client), \
                     tempfile.TemporaryDirectory(prefix="pcc-cli-install-language-") as temporary:
                    base = Path(temporary)
                    environment = {"PC_CONTROL_LANG": language, "PC_CONTROL_HOME": str(base / "data"),
                                   "PC_CONTROL_CLAUDE_HOME": str(base / "claude"),
                                   "CODEX_HOME": str(base / "codex"),
                                   "PC_CONTROL_CODEX_SKILLS_HOME": str(base / "skills")}
                    with patch.dict(os.environ, environment), patch.object(cli, "migrate", return_value=[]):
                        runner = lambda arguments: (0, "ok")
                        module = codex if client == "codex" else cli
                        lines = module.install(runner=runner, python="PY")
                        self.assertIn(installed, "\n".join(lines))
                        paths = codex.paths() if client == "codex" else cli._paths()
                        skill = Path(paths["skill"]) if client == "codex" else Path(paths["skill"]) / "SKILL.md"
                        text = skill.read_text(encoding="utf-8")
                        self.assertIn("## Rules", text)
                        self.assertEqual(text, codex.skill_text() if client == "codex" else cli.SKILL)
                        self.assertIn(removed, "\n".join(module.uninstall(runner=runner)))
                        self.assertFalse(Path(paths["record"]).exists())

    def test_status_errors_and_data_are_not_translated_as_templates(self):
        with patch.dict(os.environ, {"PC_CONTROL_LANG": "es"}):
            self.assertEqual(cli._t("path={path}", "ruta={path}", path="C:/data/{keep}"), "ruta=C:/data/{keep}")
            for module in (cli, codex):
                with self.subTest(module=module.__name__), self.assertRaisesRegex(ValueError, "modo desconocido"):
                    module.install(mode="invalid")
            with patch.object(cli, "status", return_value={"registered": True, "mode": None}), \
                 redirect_stdout(StringIO()) as output:
                self.assertEqual(cli.main(["status"]), 0)
            self.assertEqual(output.getvalue(), "registrado: sí\nmodo: sin definir\n")

    def test_updater_keeps_source_installs_with_git_directory_or_file(self):
        cases = (("directory", True, True), ("file", True, True),
                 ("missing", True, False), ("directory", False, False))
        for marker, project, source in cases:
            with self.subTest(marker=marker, project=project), \
                 tempfile.TemporaryDirectory(prefix="pcc-update-source-") as temporary:
                root = Path(temporary)
                if marker == "directory":
                    (root / ".git").mkdir()
                elif marker == "file":
                    (root / ".git").write_text("gitdir: C:/test/repository/worktrees/probe\n", encoding="utf-8")
                if project:
                    (root / "pyproject.toml").write_text("[project]\nname = 'probe'\n", encoding="utf-8")
                distribution = SimpleNamespace(version="test")
                reply = SimpleNamespace(returncode=0, stdout="ok", stderr="")
                with patch.object(cli, "__file__", str(root / "pc_control" / "cli.py")), \
                     patch.object(cli, "_dist", return_value=distribution), \
                     patch.object(cli, "_running_servers", return_value=[]), \
                     patch.object(cli, "_code_version", return_value="test"), \
                     patch.object(cli, "drop_legacy_dist", return_value=[]), \
                     patch.object(cli.subprocess, "run", return_value=reply) as run:
                    self.assertEqual(cli._installed(), ("test", str(root) if source else None))
                    cli.update()
                commands = [call.args[0] for call in run.call_args_list]
                pulls = [command for command in commands if command[0] == "git"]
                self.assertEqual(pulls, [["git", "-C", str(root), "pull", "--ff-only"]] if source else [])
                installs = [command for command in commands if "pip" in command]
                self.assertEqual(len(installs), 1)
                if source:
                    self.assertEqual(installs[0][-2:], ["-e", str(root)])
                else:
                    self.assertEqual(installs[0][-1], cli.DIST)


if __name__ == "__main__":
    result = unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromTestCase(CliLanguageTests))
    if result.wasSuccessful():
        print("CLI language verification passed")
    sys.exit(not result.wasSuccessful())
