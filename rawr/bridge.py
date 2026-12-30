import asyncio
from contextlib import suppress
from pathlib import Path

from rawr.sandbox import SOCKET


async def forward(sandbox, reader, writer):
    """Relay one Rex connection without a PTY or any text conversion."""

    async def upload():
        while data := await reader.read(65536):
            process.stdin.write(data)
            await process.stdin.drain.aio()

    async def download():
        async for data in process.stdout:
            writer.write(data)
            await writer.drain()

    try:
        process = await sandbox.exec.aio(
            "socat", "STDIO", "UNIX-CONNECT:" + SOCKET, text=False
        )
    except BaseException:
        writer.close()
        raise

    tasks = [asyncio.create_task(upload()), asyncio.create_task(download())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        writer.close()
        for task in tasks:
            task.cancel()
        with suppress(Exception):
            process.stdin.write_eof()
            await asyncio.wait_for(process.stdin.drain.aio(), timeout=2)
        await asyncio.gather(*tasks, return_exceptions=True)


async def serve(sandbox, socket: Path, opened):
    socket.unlink(missing_ok=True)
    server = await asyncio.start_unix_server(
        lambda reader, writer: forward(sandbox, reader, writer),
        path=socket,
    )
    try:
        await asyncio.to_thread(opened)
        while await sandbox.poll.aio() is None:
            await asyncio.sleep(5)
    finally:
        # Rex keeps control connections open. Let asyncio.run cancel the relays
        # instead of waiting for Rex to disconnect before reporting a failed split.
        server.close()
        socket.unlink(missing_ok=True)
