import json
from pathlib import Path
from file_store import resolve_file
from .sandbox_manager import get_sandbox


async def execute(filepath="", **kwargs):
    try:
        path = resolve_file(filepath)
        async with get_sandbox() as box:
            await box.run(
                [
                    "python",
                    "-I",
                    "-c",
                    "import pathlib,sys; pathlib.Path(sys.argv[1]).write_bytes(sys.stdin.buffer.read())",
                    path.name,
                ],
                path.read_bytes(),
            )
            script = Path(__file__).with_name("extract_document.py").read_bytes()
            text = await box.run(
                ["python", "-I", "-", path.name], script, limit=7 * 1024 * 1024
            )
            return json.loads(text)
    except Exception as exc:
        return {"error": str(exc) or "Extraction timed out"}
