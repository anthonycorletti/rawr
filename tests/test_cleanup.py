import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import modal
from typer.testing import CliRunner

from rawr import runs
from rawr.cli import app


class CleanupTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(runs, "ROOT", Path(directory)))
        self.enterContext(patch("rawr.cli.active_environment", return_value="dev"))
        self.lookup = self.enterContext(patch("modal.App.lookup"))
        self.sandboxes = self.enterContext(patch("modal.Sandbox.list"))
        self.volumes = self.enterContext(patch("modal.Volume")).objects
        self.app = self.lookup.return_value
        self.app.info.return_value = SimpleNamespace(app_id="ap-test", servers={})
        job = runs.Run.new(job=True)
        job.directory.mkdir()
        self.job = job.save(status="running", sandbox="sb-test")
        self.sandbox = Mock(object_id="sb-test")
        self.sandbox.get_tags.return_value = {"managed-by": "rawr"}
        self.sandboxes.return_value = [self.sandbox]
        self.volumes.list.return_value = [
            SimpleNamespace(name=self.job.volume, object_id="vo-test"),
            SimpleNamespace(name="rawr-aaaaaaaaaaaa", object_id="vo-unrelated"),
        ]

    def test_preview_and_decline_leave_everything_untouched(self):
        for args in (["--dry-run"], []):
            result = CliRunner().invoke(
                app, ["cleanup", "--volumes", *args], input="\n"
            )
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn(self.job.volume, result.output)
            self.assertNotIn("rawr-aaaaaaaaaaaa", result.output)
            self.lookup.assert_called_with(
                "rawr", environment_name="dev", create_if_missing=False
            )
        self.app.stop.assert_not_called()
        self.volumes.delete.assert_not_called()
        self.assertEqual(runs.load(self.job.id), self.job)

    def test_default_cleanup_keeps_job_output(self):
        result = CliRunner().invoke(app, ["cleanup"], input="y\n")
        self.assertEqual(result.exit_code, 0, result.output)
        self.app.stop.assert_called_once()
        self.volumes.delete.assert_not_called()
        self.assertTrue(runs.load(self.job.id).finished)
        self.assertEqual(len(list(runs.choices("connect"))), 1)

    def test_unrecognized_sandbox_blocks_app_shutdown(self):
        self.sandbox.get_tags.return_value = {}
        result = CliRunner().invoke(app, ["cleanup", "--volumes"], input="y\n")
        self.assertEqual(result.exit_code, 1)
        self.assertIn("sb-test", result.output)
        self.app.stop.assert_not_called()
        self.volumes.delete.assert_not_called()

    def test_other_workloads_block_app_shutdown(self):
        self.app.info.return_value.servers["other"] = "sv-other"
        result = CliRunner().invoke(app, ["cleanup", "--volumes"], input="y\n")
        self.assertEqual(result.exit_code, 1)
        self.assertIn("other workloads", result.output)
        self.app.stop.assert_not_called()
        self.volumes.delete.assert_not_called()

    def test_volume_cleanup_works_after_the_app_is_gone(self):
        self.lookup.side_effect = modal.exception.NotFoundError("gone")
        self.job.save(status="ended")
        result = CliRunner().invoke(app, ["cleanup", "--volumes"], input="y\n")
        self.assertEqual(result.exit_code, 0, result.output)
        self.volumes.delete.assert_called_once_with(
            self.job.volume, environment_name="dev", allow_missing=True
        )
        self.assertEqual(list(runs.choices("connect")), [])

    def test_new_sandbox_between_preview_and_confirmation_aborts_cleanup(self):
        added = Mock(object_id="sb-new")
        added.get_tags.return_value = {"managed-by": "rawr"}
        self.sandboxes.side_effect = [[], [added]]
        result = CliRunner().invoke(app, ["cleanup", "--volumes"], input="y\n")
        self.assertEqual(result.exit_code, 1)
        self.assertIn("changed", result.output)
        self.app.stop.assert_not_called()
        self.volumes.delete.assert_not_called()
