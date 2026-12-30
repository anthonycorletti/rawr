import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import modal
import typer
from typer.testing import CliRunner

from rawr import install
from rawr.cli import app


class CliTests(unittest.TestCase):
    def test_modal_setup_suggests_login_only_for_auth_failures(self):
        with patch("modal.Workspace.from_context") as workspace:
            workspace.side_effect = modal.exception.AuthError("missing credentials")
            result = CliRunner().invoke(app, ["modal-setup"])
            self.assertEqual(result.exit_code, 1)
            self.assertIn("uv run modal setup", result.output)

            workspace.side_effect = modal.exception.ConnectionError("offline")
            result = CliRunner().invoke(app, ["modal-setup"])
            self.assertEqual(result.exit_code, 1)
            self.assertNotIn("uv run modal setup", result.output)

    def test_run_preserves_remote_quoting_and_targets_the_selected_block(self):
        command = """printf '%s' "$HOME" """
        with patch("rawr.cli.subprocess.run") as rex:
            rex.return_value.returncode = 0
            result = CliRunner().invoke(
                app, ["-s", "work", "-b", "here", "run", command, "--minutes", "5"]
            )
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(
            rex.call_args.args[0][2:],
            ["do", "rawr_run_command", "-s", "work", "-b", "here", "--args", "-"],
        )
        self.assertEqual(
            json.loads(rex.call_args.kwargs["input"]),
            {"command": command, "gpu": "CPU", "minutes": 5},
        )


class InstallerTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.config = Path(directory) / "init.lua"
        self.enterContext(patch.dict(os.environ, REX_CONFIG=str(self.config), UV="uv"))
        self.rex = self.enterContext(patch("rawr.install.subprocess.run"))
        self.rex.return_value.returncode = 0
        self.app = typer.Typer()
        self.app.command()(install.main)

    def test_preview_defaults_to_no(self):
        result = CliRunner().invoke(self.app, ["rex"], input="\n")
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn(str(self.config), result.output)
        self.assertIn(f"+ {install.extension_line('rex', 'uv')}", result.output)
        self.assertFalse(self.config.exists())
        self.rex.assert_not_called()

    def test_move_and_uninstall_preserve_other_config(self):
        user = 'dofile("my-actions.lua")\n'
        old = 'dofile("/old/lua/init.lua")("/old", "rex", "uv") -- rawr'
        self.config.write_text(user + old + "\n")
        result = CliRunner().invoke(self.app, ["rex"], input="y\n")
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn(f"- {old}", result.output)
        line = install.extension_line("rex", "uv")
        self.assertEqual(self.config.read_text(), user + line + "\n")

        result = CliRunner().invoke(self.app, ["rex", "--uninstall"], input="y\n")
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn(f"- {line}", result.output)
        self.assertEqual(self.config.read_text(), user)
