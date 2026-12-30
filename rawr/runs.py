import fcntl
import json
import re
import secrets
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Self

APP_NAME = "rawr"
ROOT = Path.home() / ".local/state" / APP_NAME
HARDWARE = (
    "CPU",
    "T4",
    "L4",
    "A10",
    "L40S",
    "A100",
    "A100-40GB",
    "A100-80GB",
    "RTX-PRO-6000",
    "H100",
    "H100!",
    "H200",
    "B200",
    "B200+",
    "B300",
)


@dataclass(frozen=True)
class Run:
    id: str
    name: str
    job: bool
    gpu: str
    minutes: int
    status: str = "starting"
    phase: str | None = None
    error: str | None = None
    sandbox: str | None = None
    expires: float | None = None
    host: str | None = None
    session: str | None = None
    block: str | None = None
    exit: int | None = None
    reason: str | None = None
    output_deleted: bool = False

    @classmethod
    def new(
        cls,
        *,
        job: bool,
        name: str | None = None,
        gpu: str = "CPU",
        minutes: int | None = None,
    ) -> Self:
        run_id = secrets.token_hex(6)
        if name is None:
            name = f"rawr-{run_id[:6]}"
        if not re.fullmatch("[a-zA-Z0-9_-]{1,48}", name):
            raise ValueError(
                "Use 1–48 letters, digits, underscores or dashes for the name."
            )
        gpu = gpu.upper()
        if gpu not in HARDWARE:
            raise ValueError(f"Choose one of {', '.join(HARDWARE)}.")
        if minutes is None:
            minutes = 60 if gpu == "CPU" else 15
        if not 1 <= minutes <= 1440:
            raise ValueError("Choose a lifetime between 1 and 1440 minutes.")
        return cls(run_id, name, job, gpu, minutes)

    @property
    def directory(self) -> Path:
        return ROOT / self.id

    @property
    def socket(self) -> Path:
        return self.directory / "rex.sock"

    @property
    def volume(self) -> str:
        return f"{APP_NAME}-{self.id}"

    @property
    def finished(self) -> bool:
        return self.status in {"failed", "stopped", "ended"}

    @property
    def stop_requested(self) -> bool:
        return (self.directory / "stop").exists()

    def save(self, **changes) -> "Run":
        """Merge changes into the latest record and return the new snapshot."""
        state = self.directory / "state.json"
        with (self.directory / "state.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            current = load(self.id) if state.exists() else self
            # A worker can finish after Stop has already removed its host.
            if current.status == "stopped":
                changes.update(status="stopped", host=None)
            updated = replace(current, **changes)
            temp = state.with_suffix(".tmp")
            temp.write_text(json.dumps(asdict(updated)))
            temp.replace(state)
            return updated


def load(run_id: str) -> Run:
    if not re.fullmatch("[a-f0-9]{12}", run_id):
        raise ValueError("Invalid launch ID.")
    state = ROOT / run_id / "state.json"
    data = json.loads(state.read_text())
    if data.get("id") != run_id:
        raise ValueError(f"Invalid run record at {state}.")
    return Run(**data)


def recent() -> list[Run]:
    paths = sorted(
        ROOT.glob("*/state.json"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    return [load(path.parent.name) for path in paths]


def find(name: str | None) -> Run:
    records = recent()
    for run in records:
        if run.id == name:
            return run
    for run in records:
        if run.name == name:
            return run
    raise ValueError("Select an existing run or supply name=<name or ID>.")


def choices(action: str):
    for run in recent():
        if run.output_deleted:
            continue
        has_logs = run.job and run.sandbox and action == "connect"
        if run.finished and not has_logs:
            continue
        yield {
            "id": run.id,
            "title": run.name,
            "subtitle": f"{run.gpu} · {run.status} · {run.id}",
            "detail": "Job" if run.job else "Shell",
        }
