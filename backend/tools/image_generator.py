import asyncio
import base64
import io
import json
import math
import re
import secrets
from urllib.parse import quote
import httpx
from PIL import Image
import config
import generation_styles as styles
from file_store import validate_filename
from . import cloudflare_images as cf
from .code_executor import store_artifact


# The keyless endpoint measures its cooldown from the start of each job.
POLLINATIONS_INTERVAL = 45


def select_model(brief):
    if config.IMAGE_MODEL == config.CLOUDFLARE_AUTO:
        return cf.choose(brief)
    return config.IMAGE_MODEL


def provider_name(model=None):
    model = model or select_model("")
    if model in cf.NAMES:
        return "Cloudflare " + cf.NAMES[model]
    return "Pollinations" if model == config.POLLINATIONS_MODEL else "NVIDIA"


def decode_image(data, expected=None, *, aspect=None):
    with Image.open(io.BytesIO(data)) as im:
        if im.width * im.height > 16_000_000 or im.format not in {
            "PNG",
            "JPEG",
            "WEBP",
        }:
            raise ValueError("Unsupported provider image")
        if expected and im.size != expected:
            raise ValueError("The provider returned an unexpected image size")
        if aspect and (min(im.size) < 128 or not math.isclose(im.width / im.height, aspect, rel_tol=.10)):
            raise ValueError("The provider returned an unexpected image shape")
        im.load()
        if "A" in im.getbands() and not im.getchannel("A").getbbox():
            raise ValueError("The image is completely transparent")
        out = io.BytesIO()
        im.convert("RGBA" if "A" in im.getbands() else "RGB").save(out, "PNG")
        return out.getvalue()


def compose_prompt(prompt, theme):
    """Keep the requested subject first, with a single concise visual direction."""
    prompt = prompt.strip()
    direction = (styles.IMAGE[theme][1] if theme in styles.IMAGE else
                 "Clear focal hierarchy, deliberate framing, consistent light and shadow, balanced negative space.")
    if direction.casefold() in prompt.casefold():
        return prompt
    return prompt + "\n" + direction


async def _read_response(response):
    data = bytearray()
    async for chunk in response.aiter_bytes():
        if len(data) + len(chunk) > 24 * 1024 * 1024:
            raise ValueError("Image response exceeds size limit")
        data.extend(chunk)
    return data


def _free_size(width, height):
    # Classic caps the pixel count, not the length of the longest side.
    scale = min(1, 768 / math.sqrt(width * height))
    return tuple(max(128, int(x * scale / 8) * 8) for x in (width, height))


def _contains_secret(prompt):
    return (any(key and key in prompt for key in (config.NEMOTRON_API_KEY, config.GEMINI_API_KEY,
                config.LENS_API_TOKEN, config.CLOUDFLARE_IMAGE_TOKEN, config.CLOUDFLARE_ACCOUNT_ID))
            or re.search(r"(?i)\b(?:nvapi-|sk-|ghp_|cfut_|cfat_|AIza|AQ\.|bearer\s+)[\w.-]{12,}", prompt)
            or re.search(r"(?i)\b(?:password|secret|api[_ -]?key|access[_ -]?token)\s*[:=]\s*\S+", prompt))


async def _cloudflare(model, prompt, width, height):
    w,h = cf.dimensions(width, height)
    try:
        request = cf.request(model, prompt, w, h)
    except ValueError as exc:
        return {"error": str(exc)}
    # The standard httpx client logs the account URL. Keep the request private
    # and disallow proxies from environment variables, cookies and redirects.
    async with httpx.AsyncHTTPTransport(trust_env=False) as transport:
        response = await transport.handle_async_request(request)
        try:
            data = cf.read_result(response, await _read_response(response))
        finally:
            await response.aclose()
    if isinstance(data, dict):
        return data
    png = decode_image(data, expected=(w,h))
    result = {"png":png, "width":w, "height":h, "model":cf.NAMES[model]}
    units = response.headers.get("cf-ai-neurons", "")
    if re.fullmatch(r"\d{1,8}(?:\.\d+)?", units):
        result["neurons"] = float(units)
    return result


async def _pollinations(prompt, width, height):
    """Only send a self-contained visual brief to the keyless hosted service."""
    text = quote(" ".join(prompt.split()), safe="")
    if not text or text in {".", ".."} or len(text) > 6000:
        return {"error": "Use a shorter, nonempty image description."}
    w, h = _free_size(width, height)
    request = httpx.Request(
        "GET", "https://image.pollinations.ai/prompt/" + text,
        params={"width": w, "height": h, "seed": secrets.randbelow(2**31),
                "private": "true", "safe": "true"},
        headers={"Accept": "image/*", "Accept-Encoding": "identity"},
        extensions={"timeout": httpx.Timeout(90, connect=15).as_dict()},
    )
    # Classic uses URL paths for prompts. Avoid client-level URL logging and
    # cookie inheritance, never follow redirects or expose error bodies.
    async with httpx.AsyncHTTPTransport(trust_env=False) as transport:
        response = await transport.handle_async_request(request)
        try:
            wait = response.headers.get("Retry-After", "").strip()
            delay = max(1, int(wait)) if re.fullmatch(r"[0-9]{1,5}", wait) else None
            # Classic can return a JPEG *error card* with HTTP 402 during
            # its cooldown. Never accept that card as a generated image.
            if response.status_code == 429 or (response.status_code == 402 and delay):
                seconds = delay or POLLINATIONS_INTERVAL
                return {"error": f"Pollinations is rate limited. Try again in {seconds} seconds.",
                        "limited": True, "retry_after": delay}
            if not response.is_success:
                return {"error": f"Pollinations could not generate the image (HTTP {response.status_code}).",
                        "retryable": response.status_code in (408, 500, 502, 503, 504, 520, 522, 524)}
            mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if mime not in {"image/jpeg", "image/png", "image/webp"}:
                return {"error": "Pollinations did not return an image."}
            data = await _read_response(response)
        finally:
            await response.aclose()
    png = decode_image(data, aspect=w/h)
    with Image.open(io.BytesIO(png)) as image:
        return {"png": png, "width": image.width, "height": image.height}


async def execute(prompt="", filename=None, width=1024, height=1024, **kwargs):
    model = select_model("")
    if config.IMAGE_MODEL == config.CLOUDFLARE_AUTO:
        model = kwargs.get("_image_model", model)
        if model not in cf.NAMES and model != config.POLLINATIONS_MODEL:
            return {"error":"Invalid image model.", "terminal":True}
    cloudflare = model in cf.NAMES
    hosted = cloudflare or model == config.POLLINATIONS_MODEL
    provider = provider_name(model)
    if not hosted and not config.NEMOTRON_API_KEY:
        return {"error": "NVIDIA image generation needs an API key", "provider": provider}
    try:
        if (
            not isinstance(prompt, str)
            or not prompt.strip()
            or not all(type(x) is int and 256 <= x <= (4096 if hosted else 1536) for x in (width, height))
        ):
            raise ValueError("Invalid prompt or image dimensions")
        flux = config.IMAGE_MODEL == config.FLUX_MODEL
        if not hosted and not flux and config.IMAGE_MODEL != config.SDXL_MODEL:
            raise ValueError("Unsupported NVIDIA image model")
        theme = kwargs.get("theme")
        if theme not in styles.IMAGE:
            theme = styles.choose("generate_image", prompt)
        prompt = compose_prompt(prompt, theme)
        if _contains_secret(prompt):
            return {"error":"The image brief may include a secret. Remove it before generating.",
                    "provider":provider, "terminal":True}
        name = filename or "image"
        name = validate_filename(name if name.lower().endswith(".png") else name + ".png")
        if flux:
            if (min(width, height) < 512 or width % 16 or height % 16 or width*height > 1_062_400):
                raise ValueError("Use multiples of 16 from 512 to 1536 with at most 1,062,400 pixels, such as 1024 by 1024")
            if len(prompt) > 2000:
                raise ValueError("Shorten the image prompt to fit 2,000 characters including the style")
            payload = {"prompt":prompt, "width":width, "height":height}
        elif not hosted:
            payload = {"text_prompts":[{"text":prompt}], "width":width, "height":height,
                       "samples":1, "steps":25}
        websocket = kwargs.get("websocket")
        if websocket:
            await websocket.send_json({"type":"generation_progress", "stage":"Generating image with " + provider,
                                       "style": theme if theme in styles.IMAGE else None})
        details = {}
        if hosted:
            try:
                if cloudflare:
                    details = await asyncio.wait_for(_cloudflare(model, prompt, width, height), timeout=155)
                else:
                    details = await asyncio.wait_for(_pollinations(prompt, width, height), timeout=120)
            except (httpx.TimeoutException, asyncio.TimeoutError):
                details = {"error": f"{provider} image generation timed out. No file was saved."}
            except httpx.RequestError:
                details = {"error": f"Could not connect to {provider} for image generation."}
            except (ValueError, OSError, Image.DecompressionBombError):
                details = {"error": f"{provider} did not return a complete, valid image. No file was saved."}
            if details.get("error"):
                return {**details, "provider": provider, "terminal": True}
            png = details.pop("png")
        else:
            async with httpx.AsyncClient(timeout=60) as client:
                async with client.stream(
                    "POST", config.IMAGE_API_URL, json=payload,
                    headers={"Authorization": "Bearer " + config.NEMOTRON_API_KEY, "Accept": "application/json"},
                ) as response:
                    response.raise_for_status()
                    data = await _read_response(response)
                    if "json" in response.headers.get("Content-Type", ""):
                        art = json.loads(data)["artifacts"][0]
                        if art.get("finishReason") == "CONTENT_FILTERED":
                            return {"error":"NVIDIA filtered the image. No image was saved.",
                                    "provider":"NVIDIA", "filtered":True}
                        if art.get("finishReason", None if flux else "SUCCESS") != "SUCCESS":
                            raise ValueError("The provider did not return a finished image")
                        data = base64.b64decode(art["base64"], validate=True)
            png = decode_image(data, (width, height))
        if websocket:
            await websocket.send_json({"type":"generation_progress", "stage":"Checking image data"})
        saved = store_artifact(name, png)
        return {
            "file": saved,
            "file_type": "png",
            "image_url": "/api/download/" + saved,
            "provider": provider,
            **details,
        }
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        message = ("The configured NVIDIA image endpoint is unavailable." if status in (404, 410)
                   else f"NVIDIA image request failed (HTTP {status}).")
        return {"error":message, "provider":"NVIDIA"}
    except Exception as exc:
        if hosted:
            return {"error": f"{provider} could not complete image generation. No file was saved.",
                    "provider":provider, "terminal":True}
        return {
            "error": provider + " image generation failed: " + str(exc),
            "provider": provider,
        }
