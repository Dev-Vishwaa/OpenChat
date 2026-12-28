"""Standalone extractor copied into the disposable execution container."""

import json
from pathlib import Path
import sys

MAX_TEXT = 1024 * 1024
MAX_PAGES = 500
MAX_ROWS = 2000


def extract(path):
    lines = []
    size = 0
    notices = []

    def add(value):
        nonlocal size
        text = str(value)
        room = MAX_TEXT - size
        if len(text) + 1 > room and "Text limit reached" not in notices:
            notices.append("Text limit reached")
        if room > 0:
            lines.append(text[:room])
            size += len(lines[-1]) + 1
        return size < MAX_TEXT

    ext = path.suffix.lower()
    if ext == ".pdf":
        import pdfplumber

        with pdfplumber.open(path) as doc:
            for i, page in enumerate(doc.pages[:MAX_PAGES]):
                value = page.extract_text() or ""
                if not value.strip():
                    from pdf2image import convert_from_path
                    import pytesseract

                    image = convert_from_path(
                        path, first_page=i + 1, last_page=i + 1, dpi=140, size=2000
                    )[0]
                    value = pytesseract.image_to_string(image, timeout=12)
                if not add(f"Page {i + 1}\n{value}"):
                    break
                if hasattr(page, "close"):
                    page.close()
            if len(doc.pages) > MAX_PAGES:
                notices.append(f"First {MAX_PAGES} PDF pages included")
    elif ext == ".docx":
        from docx import Document

        doc = Document(path)
        for element in doc.iter_inner_content():
            if hasattr(element, "rows"):
                for row in element.rows:
                    if not add(" | ".join(cell.text for cell in row.cells)):
                        break
            elif not add(element.text):
                break
            if size >= MAX_TEXT:
                break
    elif ext == ".pptx":
        from pptx import Presentation

        for i, slide in enumerate(Presentation(path).slides):
            if not add(f"Slide {i + 1}"):
                break
            for shape in slide.shapes:
                if shape.has_text_frame and not add(shape.text):
                    break
    elif ext in {".xlsx", ".xls", ".csv", ".tsv"}:
        import pandas as pd

        def rows(frame):
            # DataFrame.to_string pads every row to the widest cell. A single
            # long field should consume its own space, not the entire table.
            table = frame.iloc[:MAX_ROWS, :64].fillna("")
            if add(" | ".join(map(str, table.columns))):
                for row in table.itertuples(index=False, name=None):
                    if not add(" | ".join(map(str, row))):
                        break
            if len(frame) > MAX_ROWS or len(frame.columns) > 64:
                notices.append(f"Table limited to {MAX_ROWS} rows and 64 columns")

        if ext in {".csv", ".tsv"}:
            rows(
                pd.read_csv(
                    path, sep="\t" if ext == ".tsv" else ",", nrows=MAX_ROWS + 1
                )
            )
        else:
            with pd.ExcelFile(path) as book:
                for sheet in book.sheet_names[:20]:
                    add("Sheet: " + sheet)
                    rows(book.parse(sheet, nrows=MAX_ROWS + 1))
                    if size >= MAX_TEXT:
                        break
                if len(book.sheet_names) > 20:
                    notices.append("First 20 sheets included")
    elif ext in {".jpg", ".jpeg", ".gif", ".webp", ".png", ".svg"}:
        add("Image attachment: " + path.name)
    else:
        with path.open(encoding="utf-8", errors="replace") as f:
            add(f.read(MAX_TEXT + 1))
    return {
        "filename": path.name,
        "content": "\n".join(lines),
        "notices": list(dict.fromkeys(notices)),
    }


if __name__ == "__main__":
    print(json.dumps(extract(Path(sys.argv[1])), ensure_ascii=False))
