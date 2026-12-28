"""Local microphone transcription. No speech data or model requests leave the host."""
import asyncio
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
from functools import lru_cache


RATE = 16000
MAX_SECONDS = 180
MODELS = Path(__file__).parent / "models"


@lru_cache(maxsize=1)
def _local_model():
    # Never call Model(lang=...), which downloads a missing model on first use.
    paths = sorted(MODELS.glob("vosk-model*"), key=lambda p: ("en-in" not in p.name, p.name))
    for folder in paths:
        if (folder / "am" / "final.mdl").is_file():
            import vosk
            return vosk.Model(str(folder))
    return None


class VoskDecoder:
    def __init__(self, model):
        import vosk
        self.rec = vosk.KaldiRecognizer(model, RATE)

    def decode(self, data):
        if data is None:
            return "final", json.loads(self.rec.FinalResult()).get("text", "")
        if self.rec.AcceptWaveform(data):
            return "final", json.loads(self.rec.Result()).get("text", "")
        return "partial", json.loads(self.rec.PartialResult()).get("partial", "")

    async def feed(self, data):
        return await asyncio.to_thread(self.decode, data)

    async def close(self):
        pass


@lru_cache(maxsize=1)
def languages():
    """List installed Windows recognizers without recording or requesting a model."""
    if sys.platform != "win32":
        return []
    shell = shutil.which("pwsh.exe") or shutil.which("powershell.exe")
    if not shell:
        return []
    try:
        result = subprocess.run([shell,"-NoLogo","-NoProfile","-NonInteractive","-Command",
            "Add-Type -AssemblyName System.Speech; "
            "[System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() | "
            "ForEach-Object { $_.Culture.Name }"],capture_output=True,timeout=12,check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return sorted(set(s for s in result.stdout.decode("ascii","ignore").splitlines()
                          if re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})+",s)))
    except (OSError,subprocess.SubprocessError):
        return []


class WindowsDecoder:
    """Send bounded utterances via a private pipe to one local Windows recognizer."""
    def __init__(self):
        self.audio = bytearray()
        self.quiet = 0
        self.process = None

    async def start(self, language=""):
        shell = shutil.which("pwsh.exe") or shutil.which("powershell.exe")
        if not shell:
            raise RuntimeError("Windows speech engine unavailable")
        script = Path(__file__).with_name("dictation.ps1").read_text("utf-8")
        self.process = await asyncio.create_subprocess_exec(
            shell, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script,
            env={**os.environ, "OPENCHAT_DICTATION_LOCALE":language},
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if (await asyncio.wait_for(self.process.stdout.readline(), 15)).strip() != b"ready":
            raise RuntimeError("Windows dictation failed to initialize")

    async def feed(self, data):
        if data is not None:
            self.audio.extend(data)
            samples = memoryview(data).cast("h")
            quiet = sum(v * v for v in samples) < len(samples) * 180 ** 2
            self.quiet = self.quiet + len(data) if quiet else 0
            if self.quiet == len(self.audio):
                self.audio.clear()
                self.quiet = 0
                return "partial", ""
            if self.quiet < RATE * 1.3 and len(self.audio) < RATE * 2 * 15:
                return "partial", ""
        if not self.audio:
            return "final", ""
        # Little-endian size followed by mono PCM. No user text becomes a command.
        self.audio.extend(bytes(RATE))
        self.process.stdin.write(len(self.audio).to_bytes(4, "little"))
        self.process.stdin.write(bytes(self.audio))
        self.audio.clear()
        self.quiet = 0
        await self.process.stdin.drain()
        line = await asyncio.wait_for(self.process.stdout.readline(), 25)
        if not line:
            raise RuntimeError("Windows dictation stopped")
        return "final", line.decode("utf-8").strip()

    async def close(self):
        if self.process is not None and self.process.returncode is None:
            self.process.stdin.close()
            try:
                await asyncio.wait_for(self.process.wait(), 2)
            except asyncio.TimeoutError:
                self.process.kill()
                await self.process.wait()


async def open_decoder(language=""):
    if language and language not in await asyncio.to_thread(languages):
        raise ValueError("Uninstalled speech language")
    try:
        model = None if language else await asyncio.to_thread(_local_model)
        if model is not None:
            return VoskDecoder(model)
    except Exception:
        if sys.platform != "win32":
            raise
    if sys.platform != "win32":
        raise RuntimeError("No offline speech model")
    decoder = WindowsDecoder()
    try:
        await decoder.start(language)
        return decoder
    except BaseException:
        await decoder.close()
        raise


async def transcribe(ws):
    decoder = None
    await ws.send_json({"type":"status", "message":"Starting local dictation…"})
    try:
        language = getattr(ws, "query_params", {}).get("language","")
        decoder = await open_decoder(language) if language else await open_decoder()
        await ws.send_json({"type":"ready"})
        total = 0
        last_partial = ""
        while True:
            event = await asyncio.wait_for(ws.receive(), 35)
            if event["type"] == "websocket.disconnect":
                return
            finish = event.get("text") == "finish"
            data = event.get("bytes")
            if not finish:
                if not data or len(data) % 2 or len(data) > 65536:
                    await ws.close(code=1009 if data and len(data) > 65536 else 1003)
                    return
                total += len(data)
                if total > RATE * 2 * MAX_SECONDS:
                    finish = True
            kind, text = await decoder.feed(None if finish else data)
            if text and (kind == "final" or last_partial != text):
                await ws.send_json({"type":kind, "text":text})
            last_partial = text if kind == "partial" else ""
            if finish:
                # A client may disconnect immediately on 'done'. Release the local
                # pipes first so a cancelled WebSocket cannot strand the recognizer.
                await decoder.close()
                decoder = None
                await ws.send_json({"type":"done"})
                await ws.close()
                return
    except (OSError, RuntimeError, ImportError, ValueError, TimeoutError):
        message = ("Local dictation stopped. Try the microphone again." if decoder else
                   "Local speech recognition is unavailable. Install a Windows speech language or add a Vosk model in backend/models.")
        await ws.send_json({"type":"error", "message":message})
        await ws.close(code=1011)
    finally:
        if decoder:
            await decoder.close()
