"""Run with a working Docker CLI and engine to validate real container boundaries."""

import asyncio
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import config
from tools import code_executor, office, file_reader
from docx import Document
from PIL import Image, ImageDraw, ImageFont, JpegImagePlugin  # register JPEG for PDF output


async def check():
    with (
        tempfile.TemporaryDirectory() as d,
        patch.multiple(config, OUTPUT_DIR=Path(d), UPLOAD_DIR=Path(d)),
    ):
        results = await asyncio.gather(
            code_executor.execute("print('alpha')"),
            code_executor.execute("console.log('beta')", "js"),
        )
        assert [r["output"].strip() for r in results] == ["alpha", "beta"], results
        assert all(r["exit_code"] == 0 and r["files"] == [] for r in results), results
        exported = await code_executor.execute(
            "from pathlib import Path; Path('outputs/sample.txt').write_text('Sample text')"
        )
        assert len(exported.get("files", [])) == 1, exported
        assert (Path(d) / exported["files"][0]).read_text() == "Sample text"
        script = "from docx import Document\nd=Document()\nd.add_paragraph('Isolated document')\nd.save('outputs/demo.docx')"
        result = await office.generate("docx", "demo", python_code=script)
        assert "file" in result, result
        assert (
            Document(Path(d) / result["file"]).paragraphs[0].text == "Isolated document"
        )
        extracted = await file_reader.execute(filepath=result["file"])
        assert "Isolated document" in extracted["content"], extracted
        scan = Image.new("RGB", (1300, 400), "white")
        ImageDraw.Draw(scan).text(
            (95, 95), "SAMPLE REPORT 7325", fill="black", font=ImageFont.load_default(size=80)
        )
        scan.save(Path(d) / "scan.pdf", resolution=120)
        ocr = await file_reader.execute(filepath="scan.pdf")
        assert "7325" in ocr.get("content", ""), ocr
        with patch.object(config, "CODE_EXEC_TIMEOUT", 2):
            timed = await code_executor.execute("import time; time.sleep(15)")
            assert timed["exit_code"] and "deadline" in timed["error"], timed
    print(
        "Python, Node, automatic exports, Word extraction, scanned PDF OCR and deadlines passed."
    )


if __name__ == "__main__":
    asyncio.run(check())
