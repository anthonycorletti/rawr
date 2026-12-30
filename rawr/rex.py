import json
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from rawr.runs import Run
from rawr.sandbox import SHELL

CLI = Path(__file__).resolve().parents[1] / "bin/rawr"


@dataclass(frozen=True)
class Rex:
    executable: str
    session: str | None
    anchor: str | None

    def command(self, *args: str) -> str:
        try:
            result = subprocess.run(
                [self.executable, "--autostart=false", *args],
                capture_output=True,
                text=True,
                check=False,
                timeout=18,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                f"Rex timed out during {args[0]} after 18 seconds."
            ) from exc
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or "Rex command failed")
        return result.stdout.strip()

    def split(self, label: str, *args: str) -> str:
        if not self.session or not self.anchor:
            raise ValueError("Open a local Rex block before launching a shell or job.")
        return self.command(
            "split",
            "-s",
            self.session,
            "-b",
            self.anchor,
            "--label",
            label,
            "--shell=none",
            *args,
        )

    def open_watcher(self, run: Run):
        flags = ("--keep-open", "--focus=false") if run.job else ()
        self.split(
            f"{run.name} · {run.gpu}",
            *flags,
            "--env",
            "UV",
            "--",
            str(CLI),
            "watch",
            run.id,
        )

    def remove_host(self, run: Run):
        if run.host == f"rawr-{run.id}":
            self.command("hosts", "remove", run.host)
            run.save(host=None)

    def open_shell(self, run: Run):
        host = f"rawr-{run.id}"
        self.command("hosts", "add", host, f"unix://{quote(str(run.socket))}")
        run = run.save(host=host, phase="Checking the Rex connection…")
        if run.stop_requested:
            self.command("hosts", "remove", host)
            return
        self.command("-S", host, "ls")
        run.save(phase="Opening the remote shell…")
        expiry = time.strftime("%H:%M", time.localtime(run.expires))
        label = f"{run.name} · {run.gpu} · until ~{expiry}"
        result = self.remote_split(run, label)
        block = json.loads(result).get("block_id")
        if not block and self.session:
            block = self.command(
                "block", "ls", "-s", self.session, "--host", host, "-q", "--short=false"
            )
        if not block:
            raise RuntimeError("Rex did not return a remote block.")
        run.save(session=self.session, block=block, status="running", phase=None)

    def remote_split(self, run: Run, label: str) -> str:
        if not run.host:
            raise RuntimeError("The sandbox has no registered Rex host.")
        # The CLI can reach a new host before the local server has connected to it.
        attempt = 0
        while True:
            try:
                return self.split(
                    label, "--host", run.host, "--cwd", "/work", "--json", "--", *SHELL
                )
            except RuntimeError as exc:
                if "the host has not been reached" not in str(exc) or attempt == 10:
                    raise
                if attempt == 0:
                    run.save(phase="Waiting for local Rex to connect to the new host…")
                    self.command("--timeout", "3s", "hosts", "check", run.host)
                attempt += 1
                time.sleep(1)

    def focus_shell(self, run: Run):
        if not (run.host and run.session and run.block):
            raise RuntimeError("This shell has no remote block to focus.")
        self.command("-S", run.host, "ls")
        self.command("focus", "-s", run.session, run.block)
        run.save(status="running", phase=None)
