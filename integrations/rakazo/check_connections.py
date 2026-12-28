"""Run a synthetic Lightning check without logging or saving the input keys."""
from getpass import getpass
import re
import sys
import time
from uuid import uuid4

import httpx

import config
import usage


def check(client, key, task):
    ident = usage.reserve(task, "model", "Lightning connection check", 60)
    status = "error"
    reported = None
    try:
        result = client.post("https://integrate.api.nvidia.com/v1/chat/completions",
            headers={"Authorization":"Bearer " + key},
            json={"model":config.NEMOTRON_LIGHTNING,"max_tokens":18,"temperature":0,
                  "chat_template_kwargs":{"enable_thinking":False},
                  "messages":[{"role":"user","content":"What is 17 plus 26? Reply with only the number."}]})
        if result.status_code != 200:
            return "HTTP " + str(result.status_code)
        body = result.json()
        counts = body.get("usage",{})
        if "prompt_tokens" in counts and "completion_tokens" in counts:
            reported = (counts["prompt_tokens"],counts["completion_tokens"],
                        (counts.get("completion_tokens_details") or {}).get("reasoning_tokens",0))
        if (body["choices"][0]["message"]["content"] or "").strip() != "43":
            return "unexpected response"
        status = "ok"
        return "verified"
    except (httpx.HTTPError, LookupError, ValueError, TypeError) as error:
        return type(error).__name__
    finally:
        usage.finish(ident,status,reported)


if __name__ == "__main__":
    if not sys.stdin.isatty():
        raise SystemExit("Use a terminal for hidden key input.")
    task = uuid4().hex
    keys = getpass("NVIDIA keys, space separated: ").split()
    if len(keys) > 10 or not all(re.fullmatch(r"nvapi-[\w-]{55,80}",k) for k in keys):
        raise SystemExit("Invalid batch.")
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=18) as client:
        for i,key in enumerate(keys):
            started = time.monotonic()
            verdict = check(client,key,task) if key not in keys[:i] else "duplicate"
            print("Connection", i+1, verdict, round(time.monotonic()-started,2),"s",
                  "(same as OpenChat)" if key==config.NEMOTRON_API_KEY else "", flush=True)
            if verdict == "HTTP 429":
                break
