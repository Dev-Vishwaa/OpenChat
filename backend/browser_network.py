"""Public-only network boundary for the isolated Brave process.

A short-lived loopback SOCKS listener lets Brave handle HTTP and TLS itself.
Check and pin the address at connect time, including redirects and subresources.
There is no HTTP rewriting, certificate substitution, or access to local ports.
"""
import asyncio
from contextlib import asynccontextmanager, suppress
import ipaddress

from public_web import destination


async def _copy(reader, writer):
    while chunk := await reader.read(65536):
        writer.write(chunk)
        await writer.drain()


async def _connect(reader, writer):
    read = reader.readexactly
    version, count = await read(2)
    if version != 5 or 0 not in await read(count):
        raise ValueError
    writer.write(b"\x05\x00")
    await writer.drain()
    version, command, _, kind = await read(4)
    if version != 5 or command != 1:
        raise ValueError
    if kind == 3:
        host = (await read((await read(1))[0])).decode("ascii")
        if not host or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789.-" for c in host.lower()):
            raise ValueError
    elif kind in (1,4):
        host = str(ipaddress.ip_address(await read(4 if kind == 1 else 16)))
        if kind == 4:
            host = f"[{host}]"
    else:
        raise ValueError
    port = int.from_bytes(await read(2), "big")
    if port not in (80,443):
        raise ValueError
    _, _, _, address = await asyncio.to_thread(destination, f"https://{host}:{port}/")
    return await asyncio.open_connection(address, port)


async def _handle(reader, writer):
    upstream = None
    tasks = []
    try:
        remote, upstream = await asyncio.wait_for(_connect(reader, writer), 12)
        writer.write(b"\x05\x00\x00\x01" + bytes(6))
        await writer.drain()
        tasks = [asyncio.create_task(_copy(reader, upstream)), asyncio.create_task(_copy(remote, writer))]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except (OSError, ValueError, EOFError, asyncio.TimeoutError):
        if not upstream:
            with suppress(OSError):
                writer.write(b"\x05\x02\x00\x01" + bytes(6))
    finally:
        for task in tasks:
            task.cancel()
        writer.close()
        if upstream:
            upstream.close()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


@asynccontextmanager
async def public_network():
    active = set()

    def accept(reader, writer):
        if len(active) >= 96:
            writer.close()
            return
        task = asyncio.create_task(_handle(reader, writer))
        active.add(task)
        task.add_done_callback(active.discard)

    async with await asyncio.start_server(accept, "127.0.0.1", 0) as listener:
        port = listener.sockets[0].getsockname()[1]
        try:
            yield {"server":f"socks5://127.0.0.1:{port}", "bypass":"<-loopback>"}
        finally:
            listener.close()
            for task in active:
                task.cancel()
            await asyncio.gather(*active, return_exceptions=True)
