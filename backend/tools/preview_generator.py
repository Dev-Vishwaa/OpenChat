import os
import json
import logging
import config
from file_store import resolve_file, InvalidPath
from urllib.parse import quote

logger = logging.getLogger(__name__)

def escape_html(str_val):
    if str_val is None:
        return ''
    return str(str_val).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')

def html_table_rows(rows, css="excel-data-table"):
    result = [f'<table class="{css}">']
    for i, cells in enumerate(rows):
        tag = "th" if i == 0 else "td"
        result.append("<tr>" + "".join(f"<{tag}>{escape_html(value)}</{tag}>" for value in cells) + "</tr>")
    return "".join(result) + "</table>"


def generate_preview(filename: str):
    try:
        file_path = resolve_file(filename)
    except (InvalidPath, FileNotFoundError):
        return {"success": False, "error": "Invalid or missing managed file"}
    clean_fname = file_path.name
    ext = file_path.suffix.lower().lstrip('.')
    download_url = f"/api/download/{quote(clean_fname)}"

    # 1. Images
    if ext in ['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg']:
        return {
            "success": True,
            "filename": clean_fname,
            "file_type": ext,
            "view_type": "image",
            "url": download_url
        }

    # 2. PDF
    if ext == 'pdf':
        return {
            "success": True,
            "filename": clean_fname,
            "file_type": "pdf",
            "view_type": "pdf",
            "url": download_url
        }

    # 3. HTML
    if ext in ['html', 'htm']:
        try:
            with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
                content = f.read()
            return {
                "success": True,
                "filename": clean_fname,
                "file_type": "html",
                "view_type": "iframe_html",
                "content": content,
                "url": download_url
            }
        except Exception as e:
            logger.error(f"Error reading HTML file: {e}")

    # 4. DOCX / DOC
    if ext in ['docx', 'doc']:
        try:
            import docx
            doc = docx.Document(file_path)
            html_parts = ['<div class="docx-document-viewer">']
            
            from docx.table import Table
            for p in doc.iter_inner_content():
                if isinstance(p, Table):
                    html_parts.append(html_table_rows(([c.text for c in r.cells] for r in p.rows), "docx-table"))
                    continue
                text = p.text.strip()
                if not text:
                    continue
                style_name = (p.style.name or '').lower()
                if 'heading 1' in style_name or style_name == 'title':
                    html_parts.append(f'<h1 class="docx-h1">{escape_html(text)}</h1>')
                elif 'heading 2' in style_name:
                    html_parts.append(f'<h2 class="docx-h2">{escape_html(text)}</h2>')
                elif 'heading 3' in style_name:
                    html_parts.append(f'<h3 class="docx-h3">{escape_html(text)}</h3>')
                elif 'list' in style_name or p.style.name.startswith('List'):
                    html_parts.append(f'<li class="docx-li">{escape_html(text)}</li>')
                else:
                    html_parts.append(f'<p class="docx-p">{escape_html(text)}</p>')


            html_parts.append('</div>')
            return {
                "success": True,
                "filename": clean_fname,
                "file_type": "docx",
                "view_type": "html",
                "content": ''.join(html_parts),
                "url": download_url
            }
        except Exception as e:
            logger.error(f"Error parsing docx preview: {e}")

    # 5. PPTX / PPT
    if ext in ['pptx', 'ppt']:
        try:
            import pptx
            prs = pptx.Presentation(file_path)
            html_parts = ['<div class="pptx-presentation-viewer">']
            
            for idx, slide in enumerate(prs.slides, 1):
                html_parts.append(f'<div class="pptx-slide-card"><div class="slide-number">Slide {idx}</div>')
                for shape in slide.shapes:
                    if shape.has_table:
                        html_parts.append(html_table_rows(([c.text for c in r.cells] for r in shape.table.rows)))
                    elif shape.has_chart:
                        try:
                            series = list(shape.chart.series)
                            values = [list(s.values) for s in series]
                            labels = [c.label for c in shape.chart.plots[0].categories]
                            data = [["Chart data", *(s.name for s in series)]]
                            for i, label in enumerate(labels):
                                data.append([label, *(v[i] if i < len(v) else None for v in values)])
                            html_parts.append(html_table_rows(data))
                        except (AttributeError, IndexError, ValueError, TypeError):
                            html_parts.append("<p>Open the presentation to view this chart.</p>")
                    elif shape.has_text_frame:
                        for p in shape.text_frame.paragraphs:
                            text = p.text.strip()
                            if text:
                                title_candidate = (shape == slide.shapes[0]) if len(slide.shapes) > 0 else False
                                if title_candidate:
                                    html_parts.append(f'<h2 class="slide-title">{escape_html(text)}</h2>')
                                else:
                                    html_parts.append(f'<p class="slide-text">{escape_html(text)}</p>')
                html_parts.append('</div>')

            html_parts.append('</div>')
            return {
                "success": True,
                "filename": clean_fname,
                "file_type": "pptx",
                "view_type": "html",
                "content": ''.join(html_parts),
                "url": download_url
            }
        except Exception as e:
            logger.error(f"Error parsing pptx preview: {e}")

    # 6. XLSX / XLS / CSV
    if ext in ['xlsx', 'xls', 'csv']:
        try:
            import pandas as pd
            if ext == 'csv':
                df = pd.read_csv(file_path, nrows=100)
                html_table = df.to_html(classes='excel-data-table', index=False)
            elif ext == 'xlsx':
                from openpyxl import load_workbook
                book = load_workbook(file_path, read_only=True, data_only=False, keep_links=False)
                try:
                    tables = []
                    for sheet in book.worksheets[:12]:
                        tables.append(f"<h3>{escape_html(sheet.title)}</h3>")
                        data = sheet.iter_rows(max_row=min(sheet.max_row or 101, 101),
                                               max_col=min(sheet.max_column or 64, 64), values_only=True)
                        tables.append(html_table_rows(data))
                        if (sheet.max_row or 0) > 101 or (sheet.max_column or 0) > 64:
                            tables.append("<p>Preview limited to 101 rows and 64 columns.</p>")
                    html_table = "".join(tables)
                finally:
                    book.close()
            else:
                excel = pd.ExcelFile(file_path)
                tables_html = []
                for sheet in excel.sheet_names:
                    df = excel.parse(sheet, nrows=100)
                    tables_html.append(f'<h3 style="color:var(--acc2);margin:12px 0 6px;">Sheet: {escape_html(sheet)}</h3>' + df.to_html(classes='excel-data-table', index=False))
                html_table = ''.join(tables_html)

            html_parts = [f'<div class="excel-viewer">{html_table}</div>']
            return {
                "success": True,
                "filename": clean_fname,
                "file_type": ext,
                "view_type": "html",
                "content": ''.join(html_parts),
                "url": download_url
            }
        except Exception as e:
            logger.error(f"Error parsing excel preview: {e}")

    if ext not in {"txt","md","log","csv","tsv","js","css","py","json","xml","yaml","yml","sh","sql"}:
        return {"success":False,"error":"No content preview is available for this format","url":download_url}
    # Text and code previews have a separate display limit.
    try:
        with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
            text = f.read(100001)
        truncated = len(text)>100000
        text=text[:100000]

        if ext == 'json':
            try:
                obj = json.loads(text)
                text = json.dumps(obj, indent=2)
            except Exception:
                pass

        return {
            "success": True,
            "filename": clean_fname,
            "file_type": ext,
            "view_type": "code",
            "content": text,
            "language": ext,
            "truncated": truncated,
            "url": download_url
        }
    except Exception as e:
        logger.error(f"Error reading text preview: {e}")

    return {
        "success": False,
        "error": f"Unsupported file preview format: {ext}",
        "url": download_url
    }
