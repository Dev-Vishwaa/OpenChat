"""Run one isolated Docker container per invocation and always remove it."""

import asyncio
import contextlib
from pathlib import Path
import uuid

import config

IMAGE = "openchat-sandbox:2"
DOCKERFILE = Path(__file__).resolve().parents[1] / "Dockerfile.sandbox"
_build_lock = asyncio.Lock()


async def command(args, stdin=b"", limit=65536, timeout=30, binary=False):
    """Drain stdout and stderr concurrently, retaining a bounded prefix."""
    proc = await asyncio.create_subprocess_exec(
        "docker",
        *args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    async def drain(stream, cap):
        data = bytearray()
        truncated = False
        while chunk := await stream.read(65536):
            room = cap - len(data)
            data.extend(chunk[:room])
            truncated |= len(chunk) > room
        return bytes(data), truncated

    async def feed():
        try:
            proc.stdin.write(stdin)
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            proc.stdin.close()

    try:
        out, err, _ = await asyncio.wait_for(
            asyncio.gather(drain(proc.stdout, limit), drain(proc.stderr, 8192), feed()),
            timeout,
        )
        await asyncio.wait_for(proc.wait(), 2)
        if proc.returncode:
            raise RuntimeError(
                (err[0] or out[0]).decode(errors="replace")[:8192]
                or "Docker command failed"
            )
        if binary:
            if out[1]:
                raise ValueError("Artifact exceeds export limit")
            return out[0]
        return out[0].decode(errors="replace") + (
            "\n[Output truncated]" if out[1] else ""
        )
    finally:
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()


async def ensure_image():
    async with _build_lock:
        try:
            await command(["image", "inspect", IMAGE, "--format", "{{.Id}}"], timeout=5)
        except RuntimeError:
            await command(
                ["build", "-t", IMAGE, "-"], stdin=DOCKERFILE.read_bytes(), timeout=300
            )


class Sandbox:
    def __init__(self):
        self.name = "openchat-" + uuid.uuid4().hex

    async def close(self):
        await command(["rm", "-f", self.name], timeout=10)

    async def __aenter__(self):
        await ensure_image()
        try:
            await command(
                [
                    "run",
                    "-d",
                    "--name",
                    self.name,
                    "--network",
                    "none",
                    "--read-only",
                    "--memory",
                    "768m",
                    "--memory-swap",
                    "768m",
                    "--cpus",
                    "1",
                    "--pids-limit",
                    "96",
                    "--cap-drop",
                    "ALL",
                    "--security-opt",
                    "no-new-privileges",
                    "--ulimit",
                    "nofile=256:256",
                    "--tmpfs",
                    "/workspace:rw,nosuid,nodev,size=128m,mode=1777",
                    "--tmpfs",
                    "/tmp:rw,nosuid,nodev,size=96m,mode=1777",
                    IMAGE,
                ]
            )
            await self.run(["mkdir", "-p", "outputs"])
            return self
        except BaseException:
            with contextlib.suppress(RuntimeError):
                await self.close()
            raise

    async def __aexit__(self, *_):
        await self.close()

    async def run(self, args, stdin=b"", limit=None, binary=False):
        return await command(
            ["exec", "-i", "-w", "/workspace", self.name, *args],
            stdin,
            config.CODE_EXEC_MAX_OUTPUT if limit is None else limit,
            config.CODE_EXEC_TIMEOUT,
            binary,
        )


def get_sandbox():
    return Sandbox()
