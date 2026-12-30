import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from rawr import actions, runs
from rawr.rex import Rex


class ActionTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(runs, "ROOT", Path(directory)))
        self.rex = Rex("rex", "session", "anchor")
        self.command = self.enterContext(patch.object(Rex, "command"))
        self.create = self.enterContext(patch("rawr.sandbox.create"))
        self.remote = self.create.return_value
        self.remote.object_id = "sb-test"
        self.remote.poll.return_value = None
        self.enterContext(patch("modal.Sandbox.from_id", return_value=self.remote))

    def test_reconnect_failure_keeps_original_shell_alive(self):
        run = actions.reserve(self.rex, "shell", {})
        run.save(
            status="running", sandbox="sb-test", host="lab", session="s", block="b"
        )
        actions.prepare(self.rex, "connect", {"name": run.name})
        with (
            patch("rawr.bridge.serve", side_effect=ConnectionError("offline")),
            self.assertRaises(ConnectionError),
        ):
            actions.worker(self.rex, runs.load(run.id), "connect", {})
        self.create.assert_not_called()
        self.remote.terminate.assert_not_called()
        self.assertEqual(runs.load(run.id).status, "disconnected")

    def test_stop_while_modal_is_allocating(self):
        run = actions.reserve(self.rex, "shell", {})

        def create(*args, **kwargs):
            actions.stop(self.rex, run)
            return self.remote

        self.create.side_effect = create
        actions.worker(self.rex, run, "shell", {})
        self.remote.terminate.assert_called_once()
        self.assertEqual(runs.load(run.id).status, "stopped")

    def test_failed_shell_start_releases_compute(self):
        run = actions.reserve(self.rex, "shell", {})
        self.remote.wait_until_ready.side_effect = RuntimeError("probe failed")
        with self.assertRaisesRegex(RuntimeError, "probe failed"):
            actions.worker(self.rex, run, "shell", {})
        self.remote.terminate.assert_called_once_with(wait=True)
        self.assertEqual(runs.load(run.id).status, "failed")

    def test_replaying_job_output_does_not_submit_another_job(self):
        args = {"command": "exit 7"}
        run = actions.reserve(self.rex, "run", args)
        self.remote.poll.return_value = 7
        self.remote.status.return_value.termination_reason_name = "exited"
        actions.worker(self.rex, run, "run", args)
        result = actions.prepare(self.rex, "connect", {"name": run.id})
        self.assertFalse(result["start"])
        self.assertEqual(runs.load(run.id).exit, 7)
        self.create.assert_called_once()

    def test_retry_only_while_rex_is_connecting_to_a_new_host(self):
        run = actions.reserve(self.rex, "shell", {})
        run = run.save(host="lab")
        self.command.side_effect = [
            RuntimeError("the host has not been reached"),
            "reachable",
            RuntimeError("invalid block"),
        ]
        with patch("time.sleep"), self.assertRaisesRegex(RuntimeError, "invalid block"):
            self.rex.remote_split(run, "test")
        self.assertEqual(self.command.call_count, 3)
