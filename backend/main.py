import os
import uuid
import json
import logging
import sys
import asyncio
from pathlib import Path
from file_store import (InvalidPath, validate_filename, validate_id, confined_path,
                        resolve_file, conversation_path, open_new)

if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, UploadFile, File, HTTPException, Request
from local_session import LocalSessionMiddleware, lifespan, router as session_routes
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from starlette.staticfiles import StaticFiles

import config
from agent import process_message
import history
import side_browser
import speech
import workspace
import projects
import bot_workspace
import team
import pdf_delivery
import code_delivery
import answer_checks
import usage
from history import conversations
from chat_runs import ChatRun
from power import Power
from tools import file_reader
from upload_limits import UploadBodyLimitMiddleware

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

# Initialize FastAPI app
app = FastAPI(title='Open Chat', lifespan=lifespan)
power = Power()
app.include_router(session_routes)
app.include_router(workspace.router)
app.include_router(projects.router)
app.include_router(bot_workspace.router)
app.post("/api/bots/team")(team.roster)
app.add_api_websocket_route("/ws/browser", side_browser.browser_socket)
app.add_middleware(UploadBodyLimitMiddleware)

@app.middleware("http")
async def preview_origin_boundary(request, call_next):
    response = await call_next(request)
    if response.headers.get("content-type", "").startswith("text/html") and "Content-Security-Policy" not in response.headers:
        bots = " " + bot_workspace.ORIGIN if request.url.path in {"/", "/index.html"} else ""
        response.headers["Content-Security-Policy"] = f"frame-src 'self' about:{bots}; frame-ancestors 'none'; object-src 'none'"
    return response


app.add_middleware(LocalSessionMiddleware)


# Create required directories if they don't exist
os.makedirs(config.UPLOAD_DIR, exist_ok=True)
os.makedirs(config.OUTPUT_DIR, exist_ok=True)


@app.post("/api/power/{action}")
async def power_control(action: str, request: Request):
    # LocalSessionMiddleware enforces the session cookie, peer and exact Origin.
    if action == "stop-all":
        return await power.stop()
    if action == "shutdown":
        request_exit = getattr(request.app.state, "request_exit", None)
        if request_exit is None:
            raise HTTPException(409, "Server shutdown requires the OpenChat launcher")
        return await power.stop(request_exit)
    raise HTTPException(404, "Unknown power action")


@app.get("/api/usage")
async def get_usage():
    return usage.snapshot()


@app.get("/api/runtime")
async def runtime_settings(request: Request):
    """Checking the local configuration never calls a provider."""
    return {
        "model": config.NEMOTRON_MODEL,
        "models":{"lightning":config.NEMOTRON_LIGHTNING, "ultra":config.NEMOTRON_ULTRA},
        "key_configured": bool(config.NEMOTRON_API_KEY.strip()),
        "image_model": config.IMAGE_MODEL,
        "image_key_required": config.IMAGE_MODEL != config.POLLINATIONS_MODEL,
        "gemini_model": config.GEMINI_MODEL,
        "gemini_source": "server" if config.GEMINI_API_KEY else (
            "bots" if await asyncio.to_thread(bot_workspace.google_connected, request.cookies.get(bot_workspace.AUTH_COOKIE))
            else None),
        "modes": {
            name: {"temperature": usage.MODE_TEMPERATURES[name],
                   "max_tokens": min(policy["output"], config.MAX_TOKENS),
                   "tools": policy["tools"]}
            for name, policy in usage.MODES.items()
        },
    }


def key_page(message="", status=200):
    # Standalone page so third-party rendering libraries never see the input.
    form = "" if config.NEMOTRON_API_KEY else """
    <p>This key stays in memory until the local server stops. It applies to all
    paired browsers. Saving it makes no request to NVIDIA.</p>
    <form method="post" action="/runtime-key" autocomplete="off">
      <label for="key">NVIDIA API key</label>
      <input id="key" type="password" name="key" autocomplete="off" maxlength="200" required autofocus>
      <button>Use until restart</button>
    </form>"""
    if not form:
        message = "The server key is configured. Close this tab to return to OpenChat."
    return HTMLResponse(f"""<!doctype html><html lang="en"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1"><title>OpenChat server key</title>
    <style>body{{margin:12vh auto;padding:20px;max-width:27rem;background:#080e14;color:#eff3f5;
    font:16px/1.6 system-ui}}p{{color:#b1c0cb}}h1{{font-size:1.5rem}}button,input{{display:block;
    margin:10px 0;padding:12px;font:inherit;border-radius:10px;border:1px solid #364754}}
    input{{box-sizing:border-box;width:100%;background:#101922;color:white}}
    button{{background:#96f2d1;cursor:pointer}}</style>
    <main><h1>OpenChat server key</h1><p role="status">{message}</p>{form}</main></html>""",
    status_code=status, headers={"Content-Security-Policy":
        "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
        "Referrer-Policy": "same-origin"})


@app.get("/runtime-key", include_in_schema=False)
async def key_setup():
    return key_page()


@app.post("/runtime-key", include_in_schema=False)
async def configure_key(request: Request):
    import re
    from agent import set_temporary_key
    if config.NEMOTRON_API_KEY:
        return key_page(status=409)
    if request.headers.get("content-type") != "application/x-www-form-urlencoded":
        return key_page("Use the local form to add a key.", 415)
    length = request.headers.get("content-length", "")
    if not length.isdecimal() or len(length) > 4 or not 0 < int(length) <= 1024:
        return key_page("Invalid form length.", 400)
    value = (await request.form()).get("key", "").strip()
    if not re.fullmatch(r"nvapi-[A-Za-z0-9_-]{20,194}", value):
        return key_page("Check the NVIDIA key format and try again.", 400)
    try:
        set_temporary_key(value)
    except ValueError:
        return key_page("The key could not be configured.", 409)
    return RedirectResponse("/runtime-key", status_code=303)


def attachment_records(ids):
    if not isinstance(ids,list) or len(ids)>8:
        raise ValueError("Choose up to eight attachments")
    records=[]
    for ident in dict.fromkeys(ids) if all(isinstance(v,str) for v in ids) else [""]:
        if len(ident)!=32 or any(c not in "0123456789abcdef" for c in ident):
            raise ValueError("Invalid attachment ID")
        path=config.UPLOAD_DIR / "metadata" / (ident+".json")
        if not path.is_file():
            raise ValueError("Attachment unavailable")
        records.append(json.loads(path.read_text("utf-8")))
    if sum(len(r["content"]) for r in records)>config.CHAT_MAX_CHARS:
        raise ValueError("Combined attachments exceed the message limit")
    return records


@app.post("/api/upload")
async def upload_file(file: UploadFile = File(...)):
    return await power.track(process_upload, file)


async def process_upload(file: UploadFile):
    """Handle file uploads, save to UPLOAD_DIR, and extract text/transcribe audio."""
    file_path = None
    created = False
    try:
        original_name = validate_filename(file.filename)
        ext = Path(original_name).suffix.lower()
        if ext not in config.UPLOAD_ALLOWED_EXTENSIONS:
            raise HTTPException(status_code=415, detail="Unsupported upload type")
        file_id = uuid.uuid4().hex
        stored_name = file_id + ext
        file_path = confined_path(config.UPLOAD_DIR, stored_name)
        total = 0
        with open_new(file_path, binary=True) as buffer:
            created = True
            while chunk := await file.read(64 * 1024):
                total += len(chunk)
                if total > config.UPLOAD_MAX_BYTES:
                    raise HTTPException(status_code=413, detail="Upload exceeds size limit")
                buffer.write(chunk)
        if total == 0:
            raise HTTPException(status_code=400, detail="Empty upload")
        metadata = {"filename": original_name, "stored_filename": stored_name,
                    "file_id": file_id, "size_bytes": total}

        # Check if it's an audio file
        ext = os.path.splitext(file.filename)[1].lower()
        if ext in ['.wav', '.mp3', '.m4a', '.ogg', '.flac', '.aac', '.webm']:
            # Call Nvidia Whisper API for transcription
            import httpx
            headers = {
                "Authorization": f"Bearer {config.NEMOTRON_API_KEY}"
            }
            # Integrate Whisper hosted NIM endpoint
            url = "https://ai.api.nvidia.com/v1/audio/transcriptions"
            async with httpx.AsyncClient(timeout=60.0) as client:
                with open(file_path, "rb") as f:
                    files_payload = {
                        "file": (file.filename, f, f"audio/{ext[1:] if ext[1:] != 'mp3' else 'mpeg'}")
                    }
                    data_payload = {
                        "model": "nvidia/whisper-large-v3",
                        "language": "en"  # "en" detects English accents, including Indian English
                    }
                    try:
                        reservation = usage.reserve(file_id,"speech","NVIDIA transcription")
                    except usage.BudgetError as exc:
                        raise HTTPException(status_code=429,detail=str(exc)) from exc
                    try:
                        response = await client.post(url,headers=headers,files=files_payload,data=data_payload)
                    except BaseException:
                        usage.finish(reservation,"error")
                        raise
                    usage.finish(reservation,"completed" if response.is_success else "error")

                if response.status_code == 200:
                    resp_data = response.json()
                    transcription = resp_data.get("text", "")
                    return {
                        **metadata,
                        "content": transcription,
                        "success": True,
                        "is_audio": True
                    }
                else:
                    logger.error(f"Nvidia transcription failed: {response.status_code} - {response.text}")
                    raise HTTPException(status_code=500, detail=f"Transcription failed: {response.text}")
        else:
            # Extract text using file_reader tool
            result = await file_reader.execute(filepath="uploads/" + stored_name)
            if result.get("error"):
                raise HTTPException(status_code=422, detail="Could not extract this file")
            history.write_json(config.UPLOAD_DIR / "metadata" / (file_id+".json"), {
                "name": original_name, "stored_filename": stored_name, "content": result.get("content","")
            })
            return {
                **metadata,
                "content": result.get("content", ""), "notices": result.get("notices",[]),
                "success": True,
                "is_audio": False
            }
    except asyncio.CancelledError:
        if created:
            file_path.unlink(missing_ok=True)
        raise
    except (InvalidPath, HTTPException) as e:
        if created:
            file_path.unlink(missing_ok=True)
        if isinstance(e, HTTPException):
            raise
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception:
        if created:
            file_path.unlink(missing_ok=True)
        logger.exception("Upload failed")
        raise HTTPException(status_code=500, detail="Upload failed")
    finally:
        await file.close()


@app.api_route("/api/download/{filename}", methods=["GET", "HEAD"])
async def download_file(filename: str):
    """Serve only managed outputs and uploads; never the backend directory."""
    try:
        file_path = resolve_file(filename)
    except InvalidPath as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail="File not found") from e
    inline_types = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
    media_type = inline_types.get(file_path.suffix.lower())
    # SVG may be decoded in an image element, but direct navigation must download it.
    download_type = "image/svg+xml" if file_path.suffix.lower() == ".svg" else "application/octet-stream"
    headers = {"X-Content-Type-Options": "nosniff"}
    if not media_type:
        headers["Content-Security-Policy"] = "sandbox; default-src 'none'"
    return FileResponse(path=file_path, filename=file_path.name, headers=headers,
                        media_type=media_type or download_type,
                        content_disposition_type="inline" if media_type else "attachment")


from tools import preview_generator, office_render


@app.get("/api/office-preview/{token}/{part}/{number}")
async def office_preview_page(token: str, part: int, number: int):
    try:
        result = await asyncio.to_thread(office_render.page, token, part, number)
    except Exception:
        raise HTTPException(status_code=503, detail="Page unavailable")
    if result is None:
        raise HTTPException(status_code=404, detail="Preview expired")
    data, mime = result
    return Response(content=data, media_type=mime, headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options":"nosniff",
        "Content-Disposition":"inline", "Cross-Origin-Resource-Policy":"same-origin",
    })


@app.get("/api/preview/{filename:path}")
async def get_file_preview(filename: str):
    """Generate universal rich document preview for ANY file type."""
    if Path(filename).suffix.lower() in office_render.FORMATS:
        rendered = await asyncio.to_thread(office_render.manifest, filename)
        if rendered:
            return rendered
    result = await asyncio.to_thread(preview_generator.generate_preview, filename)
    # Always return JSON so the frontend can read `success` field gracefully
    return result



def _conversation_path(conv_id: str):
    try:
        return conversation_path(conv_id)
    except InvalidPath as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/api/conversations")
async def list_conversations():
    """Return a list of all saved conversations sorted by modified time."""
    try:
        rows = await asyncio.to_thread(history.summaries)
    except OSError:
        logger.exception("Error listing conversations")
        rows = []
    return {"conversations": rows, "library":projects.summary()}

@app.get("/api/conversations/{conv_id}")
async def get_conversation(conv_id: str):
    """Get a specific conversation history."""
    filepath = _conversation_path(conv_id)
    if os.path.exists(filepath):
        try:
            messages = history.load(conv_id)
            public = []
            for msg in messages:
                if "_writing" in msg:
                    msg = msg.copy()
                    parts = msg.pop("_writing").get("parts",[])
                    msg["writing_progress"] = f'{len(parts)} sections saved, {sum(p["words"] for p in parts):,} words.'
                public.append(msg)
            display = code_delivery.for_display(pdf_delivery.for_display(public))
            return {"id": conv_id, "messages": answer_checks.for_display(display),
                    "recoverable": conv_id not in history.active and history.recoverable(messages)}
        except Exception as e:
            logger.error(f"Error reading conversation {conv_id}: {e}")
            raise HTTPException(status_code=500, detail="Error reading conversation")
            
    raise HTTPException(status_code=404, detail="Conversation not found")

@app.delete("/api/conversations/{conv_id}")
async def delete_conversation(conv_id: str):
    """Delete a conversation by ID."""
    filepath = _conversation_path(conv_id)
    if conv_id in history.active:
        raise HTTPException(status_code=409, detail="Stop the active run first")
    if conv_id in conversations:
        del conversations[conv_id]
    if os.path.exists(filepath):
        os.remove(filepath)
        projects.forget(conv_id)
        return {"success": True, "message": f"Conversation {conv_id} deleted."}
        
    raise HTTPException(status_code=404, detail="Conversation not found")

from pydantic import BaseModel, Field
class HistorySearch(BaseModel):
    query: str = Field(min_length=2, max_length=160)
    ids: list[str] = Field(max_length=100)


@app.post("/api/history-search")
async def search_history(request: HistorySearch):
    matches = await asyncio.to_thread(history.search_messages, request.query, request.ids)
    return {"matches":matches}


class BranchRequest(BaseModel):
    message_id: str = Field(min_length=1, max_length=128)


@app.post("/api/conversations/{conv_id}/branch")
async def branch_conversation(conv_id: str, request: BranchRequest):
    if not _conversation_path(conv_id).is_file():
        raise HTTPException(404,"Conversation not found.")
    if conv_id in history.active:
        raise HTTPException(409,"Finish the current reply first.")
    try:
        new_id = history.branch(conv_id, request.message_id)
    except ValueError as exc:
        raise HTTPException(400,str(exc)) from None
    project = projects.summary()["chats"].get(conv_id,{}).get("project")
    if project:
        projects.assign_new(new_id,project)
    return {"id":new_id}


class KeepRequest(BranchRequest):
    enabled: bool


@app.post("/api/conversations/{conv_id}/keep")
async def keep_decision(conv_id: str, request: KeepRequest):
    if not _conversation_path(conv_id).is_file():
        raise HTTPException(404, "Chat not found.")
    if conv_id in history.active:
        raise HTTPException(409, "Finish the current reply first.")
    messages = history.load(conv_id)
    match = next((i for i,m in enumerate(messages) if m["role"]=="user" and m.get("id")==request.message_id),None)
    if match is None:
        raise HTTPException(404,"Message not found.")
    if request.enabled and len(messages[match]["content"]) > 500:
        raise HTTPException(400,"Keep a short decision of up to 500 characters.")
    changed = messages.copy()
    changed[match] = {**changed[match], "keep":request.enabled}
    history.save(conv_id,changed)
    return {"enabled":request.enabled}


class RenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)

@app.put("/api/conversations/{conv_id}")
async def rename_conversation(conv_id: str, request: RenameRequest):
    """Rename a conversation by adding a title field to its metadata."""
    filepath = _conversation_path(conv_id)
    if not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail="Conversation not found")
        
    try:
        data = history.load(conv_id)
        title = {"role":"system","type":"title","content":request.title}
        if data and data[0].get("type") == "title":
            data[0]["content"] = request.title
        else:
            data.insert(0,title)
        history.save(conv_id,data)
        return {"success": True, "title": request.title}
    except Exception as e:
        logger.error(f"Error renaming conversation: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/speech/languages")
async def speech_languages():
    return {"languages":await asyncio.to_thread(speech.languages)}


@app.websocket("/ws/transcribe")
async def ws_transcribe(websocket: WebSocket):
    await websocket.accept()
    try:
        await power.track(speech.transcribe, websocket)
    except HTTPException:
        await websocket.close(code=1000)
    except WebSocketDisconnect:
        return
    except Exception:
        logger.exception("Local dictation failed")
        try:
            await websocket.close(code=1011)
        except RuntimeError:
            pass

@app.websocket("/ws/chat")
async def websocket_endpoint(websocket: WebSocket):
    """Main chat interface WebSocket endpoint."""
    await websocket.accept()
    if power.stopping:
        await websocket.close(code=1013)
        return
    power.clients.add(websocket)
    logger.info("WebSocket connection established.")
    run = None
    
    try:
        while True:
            # Receive message from client
            event = await websocket.receive()
            if event["type"] == "websocket.disconnect":
                return
            data = event.get("text")
            if data is None or len(data.encode("utf-8")) > config.CHAT_FRAME_BYTES:
                await websocket.close(code=1003 if data is None else 1009)
                return
            
            try:
                message_data = json.loads(data)
            except (ValueError, RecursionError):
                await websocket.send_json({"type": "error", "message": "Invalid JSON format"})
                continue
                
            if not isinstance(message_data, dict):
                await websocket.send_json({"type": "error", "message": "Expected a JSON object"})
                continue
            if "conversation_id" in message_data:
                try:
                    conversation_path(message_data["conversation_id"])
                except InvalidPath:
                    await websocket.send_json({"type": "error", "message": "Invalid conversation identifier"})
                    continue
            msg_type = message_data.get("type")
            
            if msg_type in ("message", "edit_message", "regenerate", "continue_reply", "finish_research", "resume_work"):
                content = message_data.get("content")
                mode = message_data.get("mode", "Balanced")
                if message_data.get("provider","default") not in ("default","lightning","ultra","gemini"):
                    await websocket.send_json({"type":"error","message":"Choose a supported chat model."})
                    continue
                temperature = message_data.get("temperature")
                if temperature is not None and (type(temperature) not in (int, float)
                                                or not 0 <= temperature <= 1):
                    await websocket.send_json({"type": "error", "message": "Temperature must be between 0 and 1"})
                    continue
                index = message_data.get("index")
                if (not message_data.get("conversation_id")
                        or mode not in ("Fast", "Balanced", "Precise")
                        or (content is not None and (not isinstance(content, str) or len(content) > config.CHAT_MAX_CHARS))
                        or (msg_type == "message" and not content)
                        or (msg_type == "edit_message" and not message_data.get("message_id") and (type(index) is not int or index < 0))):
                    await websocket.send_json({"type": "error", "message": "Invalid chat input or message exceeds character limit"})
                    continue
            if msg_type == "new_chat":
                # Generate new conversation ID
                new_conv_id = str(uuid.uuid4())
                await websocket.send_json({
                    "type": "new_chat",
                    "conversation_id": new_conv_id
                })
                
            elif msg_type == "stop_member":
                if run and message_data.get("run_id")==run.id and message_data.get("conversation_id")==run.conv_id:
                    await run.stop_member(message_data.get("name"))
            elif msg_type == "stop":
                if run and message_data.get("run_id", run.id) == run.id:
                    await run.cancel()
                    await run.send_json({"type":"stopped"})
            elif msg_type in ("message","edit_message","regenerate","continue_reply","finish_research","resume_work"):
                try:
                    if power.stopping:
                        raise ValueError("OpenChat is stopping tasks")
                    if run and run.task and not run.task.done():
                        raise ValueError("A run is already active")
                    if msg_type == "message":
                        message_data["attachments"] = attachment_records(message_data.get("attachment_ids", []))
                    else:
                        message_data.pop("attachments", None)
                    pending = ChatRun(websocket,message_data,process_message)
                    pending.start()
                    run = pending
                except (ValueError, FileNotFoundError) as exc:
                    await websocket.send_json({"type":"error","message":str(exc)})
            else:
                await websocket.send_json({"type": "error", "message": "Unknown message type"})
                
    except WebSocketDisconnect:
        logger.info("WebSocket disconnected.")
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
        try:
            await websocket.send_json({"type": "error", "message": str(e)})
        except:
            pass
    finally:
        power.clients.discard(websocket)
        if run is not None:
            await run.cancel()


# Mount static files (MUST be last so API routes take priority)
# Fallback to current directory if FRONTEND_DIR doesn't exist yet
frontend_path = str(getattr(config, "FRONTEND_DIR", "frontend"))
if not os.path.exists(frontend_path):
    os.makedirs(frontend_path, exist_ok=True)
    
app.mount("/", StaticFiles(directory=frontend_path, html=True), name="static")

