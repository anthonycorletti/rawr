import asyncio
import fcntl
import time
from contextlib import suppress
from functools import partial

import modal

from rawr import bridge, runs, sandbox
from rawr.rex import Rex
from rawr.runs import Run


def prepare(rex: Rex, action: str, args: dict) -> dict:
    """Return the launch ID and whether Lua should start a detached worker."""
    if action == "stop":
        run = runs.find(args.get("name"))
        stop(rex, run)
        return {"id": run.id, "name": run.name, "start": False}

    if not rex.session or not rex.anchor:
        raise ValueError("Run this action inside a local Rex block.")
    if action == "connect":
        run = reconnect(args.get("name"))
    elif action in ("shell", "run"):
        run = reserve(rex, action, args)
    else:
        raise ValueError(f"Unknown Rex action: {action}")

    # Reopening job output only needs a watcher. The original worker owns the job.
    start = action != "connect" or not run.job
    try:
        rex.open_watcher(run)
    except Exception as exc:
        if start:
            launch_failed(run, action, str(exc))
        raise
    return {"id": run.id, "name": run.name, "start": start}


def reserve(rex: Rex, action: str, args: dict) -> Run:
    if action == "run" and not args.get("command", "").strip():
        raise ValueError('Supply command="..." to rawr_run_command.')
    run = Run.new(
        job=action == "run",
        name=args.get("name"),
        gpu=args.get("gpu", "CPU"),
        minutes=args.get("minutes"),
    )
    with (runs.ROOT / "launch.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for prior in runs.recent():
            if prior.name != run.name or prior.finished:
                continue
            if not prior.sandbox or modal.Sandbox.from_id(prior.sandbox).poll() is None:
                raise ValueError(
                    f"{run.name} already exists. Connect to it or stop it first."
                )
            finish(rex, prior)
        run.directory.mkdir(mode=0o700)
        run.save()
    return run


def reconnect(name: str | None) -> Run:
    run = runs.find(name)
    if run.output_deleted:
        raise ValueError("The saved output for this job was deleted.")
    if not run.sandbox or run.status in ("starting", "connecting", "cleaning"):
        raise ValueError(run.error or "Still starting. Check the launch pane.")
    if run.job:
        return run
    if run.finished:
        raise ValueError("This shell has ended.")
    if not (run.host and run.session and run.block):
        raise ValueError("No shell was created. Stop this run before relaunching.")
    return run.save(status="connecting", phase="Reconnecting to Rex…", error=None)


def stop(rex: Rex, run: Run):
    # The worker may be inside Sandbox.create. Signal it before checking for an ID.
    (run.directory / "stop").touch()
    run = runs.load(run.id)
    if run.sandbox:
        remote = modal.Sandbox.from_id(run.sandbox)
        if remote.poll() is None:
            remote.terminate()
    finish(rex, run, status="stopped")


def finish(rex: Rex, run: Run, status="ended"):
    rex.remove_host(runs.load(run.id))
    run.socket.unlink(missing_ok=True)
    run.save(status=status, phase=None)


def worker(rex: Rex, run: Run, action: str, args: dict):
    """Only a new launch may allocate compute or tear it down on startup failure."""
    remote = None
    try:
        if action == "connect":
            if not run.sandbox:
                raise RuntimeError("This run has no sandbox to reconnect to.")
            remote = modal.Sandbox.from_id(run.sandbox)
            if remote.poll() is not None:
                finish(rex, run)
                return
            serve_shell(rex, run, remote, reconnecting=True)
            return

        if action not in ("shell", "run") or run.sandbox or run.stop_requested:
            raise RuntimeError("This worker cannot start a new sandbox.")
        remote = sandbox.create(
            run, project=args.get("project"), command=args.get("command")
        )
        run = run.save(sandbox=remote.object_id, expires=time.time() + run.minutes * 60)
        if run.stop_requested:
            stop(rex, run)
        elif run.job:
            run.save(status="running", phase=None)
            code, reason = sandbox.job_result(remote)
            run.save(status="ended", exit=code, reason=reason)
        else:
            run.save(phase="Waiting for the Rex server…")
            remote.wait_until_ready()
            serve_shell(rex, run, remote)
    except Exception as exc:
        run = runs.load(run.id)
        if action == "connect" or run.status != "starting":
            run.save(status="disconnected", error=str(exc))
        else:
            cleanup_failed_launch(rex, run, remote, exc)
        raise


def serve_shell(rex: Rex, run: Run, remote: modal.Sandbox, *, reconnecting=False):
    opened = partial(rex.focus_shell if reconnecting else rex.open_shell, run)
    with (run.directory / "bridge.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            # Another worker is forwarding this socket already.
            rex.focus_shell(run)
            return
        asyncio.run(bridge.serve(remote, run.socket, opened))
        if not run.stop_requested:
            finish(rex, run)


def launch_failed(run: Run, action: str, message: str):
    run.save(status="disconnected" if action == "connect" else "failed", error=message)


def cleanup_failed_launch(
    rex: Rex, run: Run, remote: modal.Sandbox | None, error: Exception
):
    if remote is None:
        run.save(status="failed", error=str(error))
        return
    run.save(status="cleaning", error=str(error))
    try:
        with suppress(modal.exception.SandboxTimeoutError):
            remote.terminate(wait=True)
        finish(rex, run, status="failed")
    except Exception as cleanup:
        message = f"{error}\nCleanup failed: {cleanup}. Retry Stop for {run.id}."
        run.save(status="disconnected", error=message)
        raise
