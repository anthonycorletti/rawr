import json
import os
import stat
import subprocess
import tempfile
from pathlib import Path

import typer

ROOT = Path(__file__).resolve().parents[1]
MARKER = " -- rawr"


def config_path() -> Path:
    base = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    return Path(os.getenv("REX_CONFIG") or base / "rex/init.lua").expanduser().resolve()


def quote(value) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def extension_line(rex: str, uv: str) -> str:
    entry = f"dofile({quote(ROOT / 'lua/init.lua')})"
    return f"{entry}({quote(ROOT)}, {quote(rex)}, {quote(uv)}){MARKER}"


def managed_line_index(lines: list[str]) -> int | None:
    matches = [
        index
        for index, line in enumerate(lines)
        if line.startswith('dofile("')
        and '/lua/init.lua")("' in line
        and line.rstrip().endswith(MARKER)
    ]
    if len(matches) > 1:
        raise SystemExit("Found multiple rawr entries. Review your Rex config first.")
    return matches[0] if matches else None


def read_config(config: Path) -> str:
    return config.read_bytes().decode() if config.exists() else ""


def write_config(config: Path, previous: str, updated: str, rex: str):
    config.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=config.parent, suffix=".lua", delete_on_close=False
    ) as test:
        test.write(updated.encode())
        test.close()
        candidate = Path(test.name)
        check = subprocess.run(
            [rex, "config", "check", test.name], check=False, stdout=subprocess.DEVNULL
        )
        if check.returncode:
            raise SystemExit("Rex rejected the proposed config. No changes made.")
        if read_config(config) != previous:
            raise SystemExit("Your Rex config changed during confirmation. Try again.")
        if config.exists():
            candidate.chmod(stat.S_IMODE(config.stat().st_mode))
        candidate.replace(config)


def show_launch_example():
    print(
        "Try this prompt with your coding agent in a local Rex block.\n\n"
        "  “Open a Modal CPU shell called lab next to this block for five minutes.\n"
        "   Use Rex’s rawr_open_shell action.”\n\n"
        "Or run `rex do rawr_open_shell name=lab minutes=5`."
    )


def main(rex: str, uninstall: bool = False):
    config = config_path()
    previous = read_config(config)
    lines = previous.splitlines(keepends=True)
    index = managed_line_index(lines)
    current = lines[index].rstrip("\r\n") if index is not None else None
    proposed = None if uninstall else extension_line(rex, os.environ["UV"])
    if current == proposed:
        print("rawr is not installed." if uninstall else "rawr is already installed.")
        if not uninstall:
            show_launch_example()
        return

    print(f"rawr will update your Rex config at {config}")
    if current:
        print(f"- {current}")
    if proposed:
        print(f"+ {proposed}")
    if not typer.confirm("Write this change and reload Rex?", default=False):
        print("No changes made.")
        return

    if index is None:
        if previous and not previous.endswith("\n"):
            lines.append("\n")
        lines.append(f"{proposed}\n")
    elif uninstall:
        del lines[index]
    else:
        lines[index] = f"{proposed}\n"

    write_config(config, previous, "".join(lines), rex)
    if subprocess.run([rex, "config", "reload"], check=False).returncode:
        raise SystemExit("Config saved. Run 'rex config reload' to apply it.")
    if uninstall:
        print("Removed rawr from your Rex config.")
    else:
        print("rawr is ready.")
        show_launch_example()


if __name__ == "__main__":
    typer.run(main)
