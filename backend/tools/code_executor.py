import asyncio
import io
import json
import re
import uuid
import zipfile
from pathlib import Path

from file_store import open_new, output_path, validate_filename
from .sandbox_manager import get_sandbox

LANGUAGES = {
    "python": ["python", "-"],
    "js": ["node", "-"],
    "javascript": ["node", "-"],
    "node": ["node", "-"],
    "bash": ["bash", "-s"],
    "sh": ["sh", "-s"],
}
OFFICE_PARTS = {
    ".docx": "word/document.xml",
    ".xlsx": "xl/workbook.xml",
    ".pptx": "ppt/presentation.xml",
}
EXPORT_LIMIT = 24 * 1024 * 1024


def check_office_content(archive, suffix):
    """Check the saved package, including exports from the optional script path."""
    from lxml import etree
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)

    def read(part):
        return etree.fromstring(archive.read(part), parser=parser)

    document = read(OFFICE_PARTS[suffix])
    if suffix == ".docx":
        if not any((t.text or "").strip() for t in document.iter("{*}t")) and document.find(".//{*}drawing") is None:
            raise ValueError("The Word document is empty")
        return
    if suffix == ".pptx":
        pattern, element, objects = r"ppt/slides/slide\d+\.xml", "sldId", ("pic", "graphicFrame", "cxnSp")
    else:
        pattern, element, objects = r"xl/worksheets/sheet\d+\.xml", "sheet", ("v", "f", "is", "drawing")
    parts = [part for part in archive.namelist() if re.fullmatch(pattern, part)]
    if not parts or not list(document.iter("{*}" + element)):
        raise ValueError("Missing slide or worksheet data")
    populated = 0
    for part in parts:
        root = read(part)
        if (any((t.text or "").strip() for t in root.iter("{*}t"))
                or any(root.find(".//{*}" + tag) is not None for tag in objects)):
            populated += 1
    if not populated or (suffix == ".pptx" and populated < len(parts)):
        raise ValueError("Empty slides or workbook. Supply content before exporting")


def store_artifact(name, data):
    validate_filename(name)
    if not data:
        raise ValueError("Generated file is empty")
    suffix = Path(name).suffix.lower()
    if suffix in OFFICE_PARTS:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if (
                len(z.infolist()) > 4096
                or sum(x.file_size for x in z.infolist()) > 96 * 1024 * 1024
                or OFFICE_PARTS[suffix] not in z.namelist()
                or "[Content_Types].xml" not in z.namelist()
                or z.testzip() is not None
            ):
                raise ValueError("Invalid or oversized Office package")
            check_office_content(z, suffix)
        from .office_render import check_package
        check_package(data, suffix)
    path = output_path(uuid.uuid4().hex[:12] + "_" + name)
    try:
        with open_new(path, binary=True) as f:
            f.write(data)
    except FileExistsError:
        raise
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path.name


async def run_script(code, language="python", expected=None, input_files=()):
    if not isinstance(code, str) or not code.strip() or language not in LANGUAGES:
        raise ValueError("Provide code and a supported language")
    async with get_sandbox() as box:
        for path in input_files:
            await box.run(
                [
                    "python",
                    "-I",
                    "-c",
                    "import pathlib,sys; pathlib.Path(sys.argv[1]).write_bytes(sys.stdin.buffer.read())",
                    validate_filename(path.name),
                ],
                path.read_bytes(),
            )
        output = await box.run(LANGUAGES[language], code.encode())
        if expected:
            names = [validate_filename(expected)]
        else:
            # An empty directory is a valid result for a stdout-only script.
            # Keep names intact for validation, including embedded line breaks.
            manifest = await box.run([
                "python", "-I", "-c",
                "import json; from pathlib import Path; "
                "print(json.dumps([p.name for p in sorted(Path('outputs').iterdir()) "
                "if p.is_file() and not p.is_symlink()]))",
            ])
            names = json.loads(manifest)
            if not isinstance(names, list):
                raise ValueError("Invalid export list")
        if len(names) > 8:
            raise ValueError("At most eight files can be exported per call")
        files = []
        try:
            for name in names:
                validate_filename(name)
                reader = """import os,sys,stat
base=os.open('outputs',os.O_DIRECTORY|os.O_NOFOLLOW)
fd=os.open(sys.argv[1],os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=base)
st=os.fstat(fd)
if not stat.S_ISREG(st.st_mode) or st.st_size>int(sys.argv[2]): raise ValueError('Invalid export')
with os.fdopen(fd,'rb') as f: sys.stdout.buffer.write(f.read(int(sys.argv[2])+1))
"""
                data = await box.run(
                    ["python", "-I", "-c", reader, name, str(EXPORT_LIMIT)],
                    limit=EXPORT_LIMIT,
                    binary=True,
                )
                if name.lower().endswith(".pdf"):
                    from .pdf_generator import inspect_pdf
                    await asyncio.to_thread(inspect_pdf, data)
                files.append(store_artifact(name, data))
        except BaseException:
            for saved in files:
                output_path(saved).unlink(missing_ok=True)
            raise
    return {"output": output, "error": "", "exit_code": 0, "files": files}


async def execute(code="", language="python", **kwargs):
    try:
        return await run_script(
            code, language, input_files=kwargs.get("input_files", ())
        )
    except TimeoutError:
        return {"exit_code": 1, "error": "Execution deadline reached", "output": ""}
    except Exception as exc:
        return {"exit_code": 1, "error": str(exc), "output": ""}
