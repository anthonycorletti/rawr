import sys
import time

import modal

from rawr import runs
from rawr.runs import Run
from rawr.sandbox import job_result


def status(state: str):
    print(f"\033]7501;state={state}:app=rawr\033\\", end="", flush=True)


def watch(run_id: str) -> int:
    status("working")
    try:
        run = wait_for_launch(run_id)
        code = show_job(run) if run.job else 0
    except (OSError, RuntimeError, ValueError, modal.exception.Error) as exc:
        status("error")
        print(f"rawr: {exc}")
        if sys.stdin.isatty():
            input("Press Return to close.")
        return 1
    status("done" if code == 0 else "error")
    return code


def wait_for_launch(run_id: str) -> Run:
    run = runs.load(run_id)
    print(f"{run.name} · {run.gpu} · {run.minutes} min · {run.id}", flush=True)
    previous = None
    while run.status in ("starting", "connecting"):
        phase = (
            run.phase
            or "Connecting to Modal… The first image build may take a few minutes."
        )
        if phase != previous:
            print(phase, flush=True)
            previous = phase
        time.sleep(0.25)
        run = runs.load(run_id)

    if run.status in ("failed", "cleaning", "disconnected"):
        raise RuntimeError(run.error)
    if run.status != "running" and not (run.job and run.sandbox):
        raise RuntimeError(f"Sandbox {run.status}.")
    return run


def show_job(run: Run) -> int:
    code, reason = run.exit, run.reason
    if code is not None:
        replay_log(run)
    else:
        if not run.sandbox:
            raise RuntimeError("No sandbox was created for this job.")
        sandbox = modal.Sandbox.from_id(run.sandbox)
        if sandbox.poll() is None:
            for chunk in sandbox.stdout:
                print(chunk.replace("\x1b", ""), end="", flush=True)
        else:
            replay_log(run)
        code, reason = job_result(sandbox)
    print(f"\n{reason or 'ended'} · exit {code}")
    return code


def replay_log(run: Run):
    volume = modal.Volume.from_name(run.volume)
    try:
        for chunk in volume.read_file("/log"):
            sys.stdout.buffer.write(chunk.replace(b"\x1b", b""))
        sys.stdout.buffer.flush()
    except FileNotFoundError:
        print("No saved log was available.")
