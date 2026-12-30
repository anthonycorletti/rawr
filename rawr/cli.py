import json
import os
import subprocess
from pathlib import Path
from typing import Annotated

import modal
import typer

from rawr import cleanup, internal, runs

app = typer.Typer(
    help="Run a shell or background job on Modal from a local Rex block.",
    epilog="rawr!",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
)

Name = Annotated[str | None, typer.Option(help="Label for this run.")]
GPU = Annotated[str, typer.Option(help=f"Hardware: {', '.join(runs.HARDWARE)}.")]
Minutes = Annotated[
    int | None,
    typer.Option(min=1, max=1440, help="Time limit. CPU defaults to 60, GPU to 15."),
]
Project = Annotated[
    Path | None,
    typer.Option(
        file_okay=False,
        exists=True,
        resolve_path=True,
        help="Copy tracked files from this Git directory to /work.",
    ),
]


@app.callback()
def target(
    ctx: typer.Context,
    session: Annotated[
        str | None, typer.Option("--session", "-s", help="Rex session name or ID.")
    ] = None,
    block: Annotated[
        str | None, typer.Option("--block", "-b", help="Open beside this block.")
    ] = None,
):
    ctx.obj = []
    if session:
        ctx.obj.extend(["-s", session])
    if block:
        ctx.obj.extend(["-b", block])


def invoke(ctx: typer.Context, action: str, **options):
    # Keep commands off the Rex process's argument list and let Rex supply the active block.
    args = {key: value for key, value in options.items() if value is not None}
    result = subprocess.run(
        ["rex", "--autostart=false", "do", action, *ctx.obj, "--args", "-"],
        input=json.dumps(args, default=str),
        text=True,
        check=False,
    )
    raise typer.Exit(result.returncode)


def active_environment() -> str:
    try:
        workspace = modal.Workspace.from_context().hydrate().name
        environment = modal.Environment.from_context().hydrate().name
    except modal.exception.AuthError as exc:
        typer.echo(
            "Modal login required. Run this in your rawr checkout.\n\n  uv run modal setup",
            err=True,
        )
        raise typer.Exit(1) from exc
    except (modal.exception.Error, OSError) as exc:
        typer.echo(f"Could not verify Modal access. {exc}", err=True)
        raise typer.Exit(1) from exc

    if not workspace or not environment:
        typer.echo(
            "Modal did not identify the active workspace and environment.", err=True
        )
        raise typer.Exit(1)
    typer.echo(f"Authenticated with Modal in {workspace} / {environment}.")
    return environment


@app.command()
def modal_setup():
    """Check Modal authentication and show how to sign in if needed."""
    active_environment()


@app.command("cleanup")
def cleanup_modal(
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Preview changes without applying them.")
    ] = False,
    volumes: Annotated[
        bool,
        typer.Option(
            "--volumes",
            help="Also delete saved output for jobs recorded on this machine.",
        ),
    ] = False,
):
    """Stop the rawr app and its sandboxes in the active Modal environment."""
    environment = active_environment()
    try:
        plan = cleanup.discover(environment, volumes=volumes)
        if not plan.app_id and not plan.volumes:
            typer.echo("Nothing to clean up.")
            return
        if plan.app_id:
            typer.echo(f"  Stop app rawr ({plan.app_id})")
        for sandbox_id, label in plan.sandboxes.items():
            typer.echo(f"  Stop sandbox {label} ({sandbox_id})")
        for name in plan.volumes:
            typer.echo(f"  Permanently delete volume {name}")
        if not volumes:
            typer.echo("Saved logs and files will be kept.")
        if dry_run:
            typer.echo("Preview only. No changes made.")
            return
        if not typer.confirm("Apply these changes?", default=False):
            typer.echo("No changes made.")
            return
        cleanup.apply(plan)
    except (modal.exception.Error, OSError, RuntimeError, ValueError) as exc:
        typer.echo(f"Cleanup failed. {exc}", err=True)
        raise typer.Exit(1) from exc


@app.command()
def shell(
    ctx: typer.Context,
    name: Name = None,
    gpu: GPU = "CPU",
    minutes: Minutes = None,
    project: Project = None,
):
    """Open an interactive shell beside the current block."""
    invoke(ctx, "rawr_open_shell", name=name, gpu=gpu, minutes=minutes, project=project)


@app.command()
def run(
    ctx: typer.Context,
    command: str,
    name: Name = None,
    gpu: GPU = "CPU",
    minutes: Minutes = None,
    project: Project = None,
):
    """Run a quoted shell command in the background and open its logs."""
    invoke(
        ctx,
        "rawr_run_command",
        command=command,
        name=name,
        gpu=gpu,
        minutes=minutes,
        project=project,
    )


@app.command()
def connect(ctx: typer.Context, name: str):
    """Focus a shell or reopen job output by name or ID."""
    invoke(ctx, "rawr_connect", name=name)


@app.command()
def stop(ctx: typer.Context, name: str):
    """Terminate a sandbox by name or ID."""
    invoke(ctx, "rawr_stop", name=name)


@app.command("list")
def list_runs():
    """Show locally recorded shells and jobs available to Connect."""
    items = list(runs.choices("connect"))
    if not items:
        typer.echo("No runs yet. Try bin/rawr shell.")
    for item in items:
        typer.echo(f"{item['title']}  {item['detail']}  {item['subtitle']}")


internal.register(app)


def main():
    os.umask(0o077)
    app(prog_name="rawr")
