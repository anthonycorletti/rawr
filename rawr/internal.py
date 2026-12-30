import json
import sys

import modal
import typer

from rawr import actions, runs
from rawr.rex import Rex
from rawr.watch import watch


def register(app: typer.Typer):
    app.command(hidden=True)(choices)
    app.command(hidden=True)(prepare)
    app.command(hidden=True)(worker)
    app.command(hidden=True)(launch_failed)
    app.command("watch", hidden=True)(watch_block)


def choices():
    action = json.load(sys.stdin)["action"]
    items = runs.HARDWARE if action in ("shell", "run") else list(runs.choices(action))
    print(json.dumps(items))


def read_request():
    request = json.load(sys.stdin)
    rex = Rex(request["rex"], request.get("session"), request.get("block"))
    return rex, request["action"], request.get("args") or {}, request.get("id")


def prepare():
    runs.ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    rex, action, args, _ = read_request()
    try:
        result = actions.prepare(rex, action, args)
    except (OSError, RuntimeError, ValueError, modal.exception.Error) as exc:
        typer.echo(f"rawr: {exc}", err=True)
        raise typer.Exit(1) from exc
    print(json.dumps(result))


def worker():
    rex, action, args, run_id = read_request()
    actions.worker(rex, runs.load(run_id), action, args)


def launch_failed():
    request = json.load(sys.stdin)
    actions.launch_failed(runs.load(request["id"]), request["action"], request["error"])
    print("{}")


def watch_block(run_id: str):
    raise typer.Exit(watch(run_id))
