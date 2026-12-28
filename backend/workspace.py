"""Local versioned edits to managed output files. The source is never overwritten."""
import asyncio
from datetime import date, datetime, time
import hashlib
from io import BytesIO
import json
import math
import re
import posixpath
import threading
from zipfile import ZipFile

from fastapi import APIRouter, HTTPException, Request
from lxml import etree

import config
from file_store import confined_path, output_path, validate_filename
import history
from tools import office_render
from tools.code_executor import store_artifact

router = APIRouter(prefix="/api/workspace")
TEXT = {".html",".htm",".txt",".md",".css",".js",".ts",".json",".csv",".py",".xml",".yaml",".yml",".sql",".java",".cpp",".c",".rs",".go",".jsx",".tsx"}
LOCK = threading.Lock()
LIMIT = 1_000_000
MAX_FIELDS = 6000


def _index():
    path = confined_path(config.OUTPUT_DIR, ".revisions.json", allow_hidden=True)
    return path, json.loads(path.read_text("utf-8")) if path.exists() else {}


def _versions(index, name):
    return next((v for v in index.values() if name in v), [name])


def _replace(nodes, value):
    # Keep unchanged prefix and suffix runs intact, including hyperlink styling.
    old = "".join(n.text or "" for n in nodes)
    start = 0
    while start < min(len(old),len(value)) and old[start] == value[start]:
        start += 1
    end = 0
    while end < min(len(old),len(value))-start and old[-1-end] == value[-1-end]:
        end += 1
    offset, inserted = 0, False
    for node in nodes:
        source = node.text or ""
        stop = offset + len(source)
        changed = source[:max(0,start-offset)]
        if not inserted and (stop > start or node is nodes[-1]):
            changed += value[start:len(value)-end]
            inserted = True
        changed += source[max(0,len(old)-end-offset):]
        if changed != source:
            node.text = changed
            if etree.QName(node).namespace.endswith("wordprocessingml/2006/main"):
                node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        offset = stop


def _paragraphs(raw, ext, field, saving, order, groups):
    output = BytesIO()
    with ZipFile(BytesIO(raw)) as source, ZipFile(output, "w") as dest:
        updated = {}
        names = ["word/document.xml"]
        if ext == ".pptx":
            def parse(part):
                return etree.fromstring(source.read(part),etree.XMLParser(resolve_entities=False,no_network=True,load_dtd=False))
            deck = parse("ppt/presentation.xml")
            rels = parse("ppt/_rels/presentation.xml.rels")
            targets = {r.get("Id"):posixpath.normpath(posixpath.join("ppt",r.get("Target",""))).lstrip("/")
                       for r in rels if r.get("Type","").endswith("/slide") and not r.get("TargetMode")=="External"}
            listing = deck.find("{*}sldIdLst")
            ids = list(listing) if listing is not None else []
            names = [targets.get(node.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"),"") for node in ids]
            if not names or any(not re.fullmatch(r"ppt/slides/slide\d+\.xml",n) for n in names):
                raise ValueError("This presentation uses unsupported slide relationships.")
            groups.extend(f"Slide {i+1}" for i in range(len(ids)))
            if order is not None:
                if (not isinstance(order,list) or not all(type(i) is int for i in order)
                        or sorted(order) != list(range(len(ids))) or order == list(range(len(ids)))):
                    raise ValueError("Provide a changed order containing every slide once.")
                listing[:] = [ids[i] for i in order]
                updated["ppt/presentation.xml"] = deck
        for number, part in enumerate(names,1):
            root = etree.fromstring(source.read(part),etree.XMLParser(resolve_entities=False,no_network=True,load_dtd=False))
            if order is not None:
                # Only update the fixed page marker used by the native layout.
                for shape in root.findall(".//{*}sp"):
                    offset = shape.find("./{*}spPr/{*}xfrm/{*}off")
                    marker = shape.find(".//{*}t")
                    if (offset is not None and marker is not None and marker.text == f"{number:02d}"
                            and offset.get("x")==str(int(11.8*914400)) and offset.get("y")==str(int(.26*914400))):
                        marker.text = f"{order.index(number-1)+1:02d}"
                        updated[part] = root
            counter = 0
            for para in root.iter("{*}p"):
                nodes = list(para.iter("{*}t"))
                text = "".join(n.text or "" for n in nodes)
                if not text.strip() or any(para.find(".//{*}"+t) is not None for t in ("drawing","fld","instrText","fldSimple")):
                    continue
                counter += 1
                group = "Document" if ext == ".docx" else f"Slide {number}"
                value = field(group, f"Text {counter}", text)
                if saving and value != text:
                    if "\n" in value or "\r" in value:
                        raise ValueError("Edit one paragraph at a time. Keep new lines in separate text fields.")
                    _replace(nodes,value)
                    updated[part] = root
        if saving:
            for info in source.infolist():
                data = (etree.tostring(updated[info.filename],encoding="UTF-8",xml_declaration=True,standalone=True)
                        if info.filename in updated else source.read(info))
                dest.writestr(info, data)
    return output.getvalue()


def _sheet(raw, field, saving):
    from openpyxl import load_workbook
    from openpyxl.cell.cell import MergedCell
    book = load_workbook(BytesIO(raw), keep_links=False)
    output = BytesIO()
    try:
        for sheet in book.worksheets:
            if sheet.sheet_state != "visible":
                continue
            if sheet.max_row*sheet.max_column > MAX_FIELDS:
                raise ValueError("This worksheet is too large for inline editing.")
            for row in sheet:
                for cell in row:
                    if isinstance(cell,MergedCell):
                        continue
                    old = cell.value
                    text = "" if old is None else str(old)
                    locked = cell.data_type in {"f","e"} or isinstance(old,(datetime,date,time,bool))
                    value = field(sheet.title, cell.coordinate, text, locked)
                    if not saving or value == text:
                        continue
                    if len(value) > 32767:
                        raise ValueError("Keep each cell under Excel's text limit.")
                    if not value:
                        cell.value = None
                    elif type(old) in (int,float) or (old is None and re.fullmatch(r"-?(?:0|[1-9]\d*)(?:\.\d+)?",value)):
                        try:
                            number = int(value) if re.fullmatch(r"-?\d+",value) else float(value)
                            if not math.isfinite(number):
                                raise ValueError()
                        except (OverflowError,ValueError):
                            raise ValueError(f"{cell.coordinate} requires a number.") from None
                        cell.value = number
                    else:
                        # User input is data. Do not execute pasted formulas or links.
                        cell.value = value
                        cell.data_type = "s"
        if saving:
            book.save(output)
    finally:
        book.close()
    return output.getvalue()


def edit(name, body=None):
    with LOCK:
        path = output_path(name)
        ext = path.suffix.lower()
        if ext not in TEXT and ext not in office_render.FORMATS:
            raise ValueError("This file type is view-only.")
        if path.stat().st_size > (LIMIT if ext in TEXT else 12*1024*1024):
            raise ValueError("File too large for inline editing.")
        raw = path.read_bytes()
        fingerprint = hashlib.sha256(raw).hexdigest()
        manifest, index = _index()
        versions = _versions(index,name)
        saving = body is not None
        changes, groups = {}, []
        order = body.get("slide_order") if isinstance(body,dict) else None
        if order is not None and ext != ".pptx":
            raise ValueError("Only presentation slides can be reordered.")
        if saving:
            if not isinstance(body,dict) or body.get("revision") != fingerprint or body.get("latest") != versions[-1]:
                raise HTTPException(409,"The file changed. Reopen the latest version before saving.")
            changes = body.get("changes")
            if not isinstance(changes,dict) or (not changes and order is None) or not all(isinstance(v,str) for v in changes.values()):
                raise ValueError("Provide one or more text changes.")
        fields, modified = [], set()
        def field(group,label,text,locked=False):
            if len(fields) >= MAX_FIELDS:
                raise ValueError("Too many fields for inline editing.")
            key = str(len(fields))
            fields.append(dict(group=group,label=label,text=text,locked=locked))
            if key not in changes:
                return text
            if locked:
                raise ValueError("Calculated or typed fields are read-only.")
            value = changes[key]
            if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]",value):
                raise ValueError("Remove unsupported control characters.")
            if value != text:
                modified.add(key)
            return value

        if ext in TEXT:
            text = raw.decode("utf-8-sig")
            value = field("Source","Source code",text)
            if saving and ext == ".json":
                json.loads(value)
            result = value.encode("utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8")
        else:
            office_render.check_package(raw,ext)
            result = (_sheet(raw, field, saving) if ext == ".xlsx"
                      else _paragraphs(raw, ext, field, saving, order, groups))
        if not fields or sum(len(f["text"]) for f in fields)>LIMIT:
            raise ValueError("This file has no editable text or exceeds the editor limit.")
        if not saving:
            return dict(versions=versions,revision=fingerprint,fields=fields,slides=groups)
        if set(changes) != modified:
            raise ValueError("A changed field no longer matches the file.")
        if sum(len(changes.get(str(i), f["text"])) for i,f in enumerate(fields)) > LIMIT:
            raise ValueError("The revised text exceeds the editor limit.")
        if ext in TEXT and len(result)>LIMIT:
            raise ValueError("Keep source files under 1 MB.")
        original = versions[0]
        base = re.sub(r"^[a-f0-9]{12}_","",original)[:-len(ext)][:115]
        saved = store_artifact(f"{base} v{len(versions)+1}{ext}",result)
        try:
            index[original] = [*versions, saved]
            history.write_json(manifest,index)
        except Exception:
            output_path(saved).unlink(missing_ok=True)
            raise
        return {"file":saved,"version":len(versions)+1}


@router.api_route("/{name}",methods=["GET","POST"])
async def workspace(name:str, request:Request):
    try:
        body = None
        if request.method == "POST":
            buf = bytearray()
            async for chunk in request.stream():
                if len(buf) + len(chunk) > LIMIT*2:
                    raise HTTPException(413,"Changes exceed the editor limit.")
                buf.extend(chunk)
            body = json.loads(buf)
            if not isinstance(body,dict):
                raise ValueError("Invalid edit request.")
        return await asyncio.to_thread(edit,validate_filename(name),body)
    except FileNotFoundError:
        raise HTTPException(404,"Only generated output files can be edited.") from None
    except (ValueError,UnicodeError) as exc:
        raise HTTPException(400,str(exc)) from None
