"""Workers AI image requests. No chat history, external input URLs or provider failover."""
import base64
import json
import math
import re

import httpx
import config


FAST = "@cf/black-forest-labs/flux-2-klein-4b"
DETAIL = "@cf/black-forest-labs/flux-2-klein-9b"
PHOTO = "@cf/black-forest-labs/flux-2-dev"
POSTER = "@cf/leonardo/lucid-origin"
NAMES = {FAST: "FLUX.2 Klein 4B", DETAIL: "FLUX.2 Klein 9B",
         PHOTO: "FLUX.2 Dev", POSTER: "Lucid Origin"}


def choose(brief):
    """Use the user's words only. A generated prompt often adds 'photorealistic' on its own."""
    text = brief.strip().casefold()
    # Keep exclusions such as "no typography" and "don't use Pollinations"
    # from selecting the very route the user excluded.
    text = re.sub(r"\b(?:no|without|not|never|avoid|don['’]t|do not)\s+"
                  r"(?:(?:use|using|via|with|on|through|a|any)\s+)*"
                  r"(?:pollinations|sana|typography|posters?|flyers?|photorealistic|advertisements?)\b",
                  "", text)
    if re.search(r"(?:^|\b(?:via|using|use|through)\s+)(?:pollinations|sana)\b"
                 r"|\b(?:with|on)\s+pollinations\b", text):
        return config.POLLINATIONS_MODEL
    for pattern, model in ((r"klein[ -]?4b", FAST), (r"klein[ -]?9b", DETAIL),
                           (r"flux[. -]?2[ -]?(?:\[dev\]|dev)", PHOTO), (r"lucid[ -]origin", POSTER)):
        if re.search(r"\b" + pattern + r"(?!\w)", text):
            return model
    if re.search(r"\b(?:posters?|flyers?|typography|advertisements?|billboards?|ad campaign|banner ad|marketing graphic)\b", text):
        return POSTER
    if re.search(r"\b(?:photo[ -]?real(?:ism|istic)?|hyper[ -]?realistic|ultra[ -]?realistic|lifelike|realistic photo)\b", text):
        return PHOTO
    if re.search(r"\b(?:(?:best|highest|high|premium|maximum)[ -]quality|highly detailed|(?:high|fine|intricate)[ -]details?)\b", text):
        return DETAIL
    return FAST


def dimensions(width, height):
    # Limit output to the first megapixel. Keep both dimensions on the model grid.
    scale = min(1, 1024 / math.sqrt(width * height), 1920 / max(width, height))
    return tuple(max(256, int(side * scale / 16) * 16) for side in (width, height))


def request(model, prompt, width, height):
    account = config.CLOUDFLARE_ACCOUNT_ID
    token = config.CLOUDFLARE_IMAGE_TOKEN
    if (model not in NAMES or not re.fullmatch("[0-9a-f]{32}", account)
            or not re.fullmatch(r"[A-Za-z0-9_.-]{20,250}", token)):
        raise ValueError("Check the Workers AI image token and account ID in the PC backend.")
    url = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}"
    fields = {"prompt": prompt, "width": width, "height": height}
    if model in (PHOTO, POSTER):
        fields["steps"] = 25
    if model == POSTER:
        body = {"json": fields}
    else:
        body = {"files": {k: (None, str(v)) for k, v in fields.items()}}
    return httpx.Request("POST", url, **body,
                         headers={"Authorization": "Bearer " + token, "Accept": "application/json",
                                  "Accept-Encoding": "identity"},
                         extensions={"timeout": httpx.Timeout(140, connect=15).as_dict()})


def read_result(response, body):
    """Return only bytes or a safe error. Provider messages may echo private data."""
    status = response.status_code
    if response.is_success and response.headers.get("content-type", "").split(";")[0] in {
            "image/png", "image/jpeg", "image/webp"}:
        return bytes(body)
    try:
        reply = json.loads(body)
    except (ValueError, RecursionError):
        reply = {}
    if not isinstance(reply, dict):
        reply = {}
    errors = str(reply.get("errors", ""))[:4096].lower()
    if any(term in errors for term in ("moderation", "nsfw", "content filter", "safety", "content policy")):
        return {"error": "Cloudflare filtered this image. No file was saved.", "filtered": True}
    if status in (401, 403):
        return {"error": "Cloudflare denied access. Check the Workers AI token and account permissions."}
    if status == 429 or any(t in errors for t in ("quota", "daily limit", "free allocation", "rate limit")):
        return {"error": "Cloudflare reached a usage limit. Wait or request a new image using Pollinations.",
                "limited": True}
    if not response.is_success or reply.get("success") is False or reply.get("errors"):
        return {"error": f"Cloudflare could not generate the image (HTTP {status}). No file was saved."}
    result = reply.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("image"), str):
        raise ValueError("Missing image")
    return base64.b64decode(result["image"], validate=True)
