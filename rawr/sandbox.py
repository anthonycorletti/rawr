import shutil
import subprocess
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory

import modal

from rawr.runs import APP_NAME, Run

SOCKET = "/run/rawr.sock"

# The server owns the Sandbox lifetime. Only exiting the login shell shuts it down.
REX_SERVER = (
    "bash",
    "-c",
    f"echo $$ > /run/rawr.pid; exec rex server run --restore=false --listen unix://{SOCKET}",
)
SHELL = (
    "/bin/bash",
    "-c",
    """trap 'kill -TERM "$(cat /run/rawr.pid)"' EXIT; /bin/bash -il""",
)
JOB = (
    "bash",
    "-c",
    """\
bash -c "$1" 2>&1 | tee /output/log
code=${PIPESTATUS[0]}
echo "$code" > /output/exit
exit "$code"
""",
    "rawr-job",
)


def create(
    run: Run, *, project: str | None = None, command: str | None = None
) -> modal.Sandbox:
    app = modal.App.lookup(APP_NAME, create_if_missing=True)
    image = modal.Image.debian_slim(python_version="3.12").workdir("/work")
    gpu = None if run.gpu == "CPU" else run.gpu
    volume = None
    probe = None
    if run.job:
        if not command:
            raise ValueError("A background job needs a command.")
        entrypoint = (*JOB, command)
        volume = modal.Volume.from_name(run.volume, create_if_missing=True)
    else:
        entrypoint = REX_SERVER
        image = with_rex(image)
        probe = modal.Probe.with_exec("test", "-S", SOCKET, interval_ms=250)

    with TemporaryDirectory() as temp:
        if project:
            stage_project(project, Path(temp))
            image = image.add_local_dir(temp, remote_path="/work")
        image.build(app)
        if run.stop_requested:
            raise RuntimeError("Launch cancelled.")
        return modal.Sandbox.create(
            *entrypoint,
            app=app,
            image=image,
            name=f"{APP_NAME}-{run.id}",
            tags={"managed-by": APP_NAME},
            timeout=run.minutes * 60,
            workdir="/work",
            gpu=gpu,
            runtime="gvisor" if gpu else None,
            volumes={"/output": volume} if volume else {},
            readiness_probe=probe,
        )


def with_rex(image: modal.Image) -> modal.Image:
    return (
        image.apt_install(
            "ca-certificates", "curl", "socat", "git", "procps", "ncurses-bin"
        )
        .run_commands(
            "curl -fsSL https://pkgs.superlogical.com/rex/install.sh -o /tmp/install-rex",
            "sh /tmp/install-rex --tarball --channel preview",
            "rex version && rex terminfo setup --entry-only",
        )
        .env({"SHELL": "/bin/bash"})
    )


def job_result(remote: modal.Sandbox) -> tuple[int, str]:
    with suppress(modal.exception.SandboxTimeoutError):
        remote.wait(raise_on_termination=False)
    code = remote.poll()
    if code is None:
        raise RuntimeError("Modal has not returned a job exit code.")
    return code, remote.status().termination_reason_name or "ended"


def stage_project(project: str, destination: Path):
    """Copy the working versions of regular tracked files without following symlinks."""
    root = Path(project).expanduser()
    if not root.is_absolute():
        raise ValueError('Use an absolute path for project, e.g. project="$PWD".')
    root = root.resolve(strict=True)
    files = subprocess.check_output(["git", "ls-files", "--cached", "-z"], cwd=root)
    for filename in files.decode().split("\0"):
        if not filename:
            continue
        path = Path(filename)
        source = root / path
        if path.is_absolute() or ".." in path.parts or excluded(path):
            continue
        if not source.is_file() or source.resolve() != source:
            continue
        target = destination / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(source, target)


def excluded(path: Path) -> bool:
    if any(
        part.lower().startswith((".env", ".aws", ".ssh", ".git")) for part in path.parts
    ):
        return True
    if path.suffix.lower() in {".key", ".pem", ".p12", ".pfx"}:
        return True
    return path.name.lower() in {
        ".modal.toml",
        ".netrc",
        ".npmrc",
        "credentials.json",
        "id_rsa",
        "id_ed25519",
    }
