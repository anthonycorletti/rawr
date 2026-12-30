# rawr

**Drive your cloud workloads with [Rex](https://www.superlogical.com/rex) and [Modal](https://modal.com).**

Open a CPU or GPU shell beside a local Rex block, or run a background job and follow its logs in Rex. Each shell or job runs in its own [Modal Sandbox](https://modal.com/docs/guide/sandboxes).

> [!WARNING]
> rawr is alpha software and is not ready for production use.

## Install

On macOS, install [Rex](https://www.superlogical.com/rex/docs/what-is-rex) and [uv](https://docs.astral.sh/uv/). Then clone rawr, check your [Modal](https://modal.com/docs/guide/getting-started) login, and install the extension.

```sh
git clone https://github.com/anthonycorletti/rawr.git
cd rawr
bin/rawr modal-setup
bin/install
```

`modal-setup` shows the active workspace and environment. If you need to sign in, run the command it prints, then check again.

`bin/install` shows your Rex config path and the line it will add or replace to load [lua/init.lua](lua/init.lua). Type `y` to save and reload Rex, or press Return to cancel.

After pulling changes to `lua/init.lua`, run `rex config reload`. If you move the checkout, run `bin/install` again.

To uninstall, run `bin/uninstall` and confirm the removal. This removes only the rawr config line. Running sandboxes and saved runs are unaffected.

## Try it out

From any project, try this prompt with your coding agent in a **local Rex block**.

> Open a Modal CPU shell called lab next to this block for five minutes. Use Rex’s `rawr_open_shell` action.

You can also run `rex do rawr_open_shell name=lab minutes=5` yourself. The first build can take a few minutes. Run `pwd` in the new block to see `/work`. Type `exit` to end the sandbox early.

For a five-minute GPU shell, run the following from this checkout, then try `nvidia-smi` in the new block.

```sh
bin/rawr shell --name gpu-lab --gpu H100 --minutes 5
```

Manage runs from a local block. Closing a log block leaves the job running.

```sh
bin/rawr run --name demo 'echo started && sleep 10 && echo done'
bin/rawr list
bin/rawr connect demo  # Reopen logs or focus a live shell by name or ID
bin/rawr stop gpu-lab  # End compute if the GPU shell is still running
```

For an interactive hardware picker, choose **rawr: Open Shell** from the Rex command palette. With multiple sessions, specify a target before the command, as in `bin/rawr -s work -b BLOCK_ID shell`.

Modal bills for usage. The default limit is 60 minutes on CPU and 15 on GPU. Both `shell` and `run` accept `--gpu`, `--minutes` and `--project`.

## Rex actions

`bin/rawr` and `uv run rawr` call the same [Rex actions](lua/init.lua#L85-L92) you can ask your coding agent to use.

| Command            | Rex action         |
| ------------------ | ------------------ |
| `bin/rawr shell`   | `rawr_open_shell`  |
| `bin/rawr run`     | `rawr_run_command` |
| `bin/rawr connect` | `rawr_connect`     |
| `bin/rawr stop`    | `rawr_stop`        |

## GPUs

Both shells and jobs default to CPU. Pick a GPU in Rex or pass any of [Modal’s GPU options](https://modal.com/docs/guide/gpu) with `--gpu`.

## Files

By default, nothing from your project is uploaded. Add `--project .` to copy tracked Git files once. Review them for secrets first. The upload skips symlinks, untracked files and common credential filenames. The image includes Python 3.12. Install other dependencies in the sandbox.

Changes in `/work` are temporary. Jobs keep logs and files written to `/output` in the Modal Volume `rawr-<launch ID>` until you delete it.

## Cleanup

```sh
bin/rawr cleanup --dry-run  # Preview the active Modal environment
bin/rawr cleanup            # Stop the rawr app and its sandboxes
bin/rawr cleanup --volumes  # Also permanently delete saved job logs and files
```

Cleanup shows the workspace, environment and affected resources before asking for confirmation. It keeps saved output by default. `--volumes` only targets volumes that match job records on this machine. Combine it with `--dry-run` to preview deletions.

## Development

[cli.py](rawr/cli.py) exposes the Typer commands. [lua/init.lua](lua/init.lua#L75-L92) registers the Rex actions. Start in [actions.py](rawr/actions.py) to follow a launch through [rex.py](rawr/rex.py) and [sandbox.py](rawr/sandbox.py).

```sh
bin/check           # ty and Ruff
bin/format          # Apply Ruff fixes and format Python
bin/format --check  # Check for lint and formatting errors without editing files
bin/test            # Local tests, no Modal compute
```
