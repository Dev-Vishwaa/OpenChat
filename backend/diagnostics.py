"""Cheap local capability checks. Never downloads models or calls providers."""

from importlib.util import find_spec
from pathlib import Path
import asyncio
import os
import shutil
import config


async def _chromium_available():
    from playwright.async_api import async_playwright

    async with async_playwright() as engine:
        return Path(engine.chromium.executable_path).is_file()


def inspect_install():
    core = (
        "fastapi",
        "uvicorn",
        "openai",
        "httpx",
        "bs4",
        "googlesearch",
        "rank_bm25",
        "docker",
        "playwright",
        "numpy",
        "multipart",
        "PIL",
        "urllib3",
    )
    missing = [name for name in core if find_spec(name) is None]
    status = {
        "missing_core": missing,
        "model_key": bool(config.NEMOTRON_API_KEY),
        "offline_speech_package": find_spec("vosk") is not None,
    }
    if os.getenv("OPENCHAT_CHROMIUM"):
        status["chromium"] = Path(os.environ["OPENCHAT_CHROMIUM"]).is_file()
    elif "playwright" not in missing:
        try:
            # Let asyncio finish Playwright's pending driver tasks on shutdown.
            status["chromium"] = asyncio.run(_chromium_available())
        except Exception:
            status["chromium"] = False
    if "docker" not in missing:
        import docker

        try:
            connection = docker.from_env(timeout=2)
            try:
                status["docker_daemon"] = connection.ping()
            finally:
                connection.close()
        except Exception:
            status["docker_daemon"] = False
    status["docker_cli"] = shutil.which("docker") is not None
    return status
