"""Single local inference for explicit, synthetic SOC qualification on loopback."""

import json
import os
import time

import aiohttp
from aiohttp import web

from .audit import emit
from .v2 import PROFILES

MODEL = "qwen3:1.7b"
DIGEST = "8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7"
HEADER = "X-SOC-Local-Model"


def enabled():
    model = os.getenv("SOC_ENGINE_LOCAL_MODEL")
    if not model:
        return False
    if (
        model != MODEL
        or os.getenv("SOC_ENGINE_CONCURRENCY", "1") != "1"
        or os.getenv("SOC_ENGINE_BIND", "127.0.0.1") != "127.0.0.1"
        or os.getenv("AISOC_ENV") != "test"
        or any(os.getenv(k, "").strip().lower() in {"prod", "production"} for k in ("ENV", "ENVIRONMENT", "APP_ENV"))
    ):
        raise ValueError("local qualification requires a test listener on loopback")
    return True


def payload(request):
    messages = [{"role": "system", "content": "\n\n".join(m.content for m in request.messages[:2])}]
    messages.extend(m.model_dump() for m in request.messages[2:])
    limit = request.options.max_tokens
    if limit > 2048 or sum(len(m["content"].encode()) for m in messages) + limit + 256 > 12288:
        raise web.HTTPBadRequest()
    options = {"num_ctx": 12288, "num_predict": limit, "num_thread": 4}
    if request.options.temperature is not None:
        options["temperature"] = request.options.temperature
    return {
        "model": MODEL,
        "stream": False,
        "think": False,
        "messages": messages,
        "options": options,
        **({"format": "json"} if PROFILES[request.profile].mode == "structured" else {}),
    }


def checked(data, limit):
    message = data["message"]
    counts = [data["prompt_eval_count"], data["eval_count"]]
    if (
        data["model"] != MODEL
        or data["done"] is not True
        or data["done_reason"] != "stop"
        or message["role"] != "assistant"
        or message.get("tool_calls")
        or message.get("thinking")
        or not isinstance(message["content"], str)
        or not message["content"].strip()
        or len(message["content"]) > 65536
        or any(type(n) is not int or n < 1 for n in counts)
        or counts[1] > limit
        or sum(counts) > 12288
    ):
        raise ValueError("invalid provider result")
    return {"text": message["content"], "input_tokens": counts[0], "output_tokens": counts[1]}


async def read_json(response):
    raw = bytearray()
    async for chunk in response.content.iter_chunked(8192):
        if len(raw) + len(chunk) > 262144:
            raise ValueError("oversize")
        raw.extend(chunk)
    return json.loads(raw)


def installed(data):
    return any(item.get("name") == MODEL and item.get("digest") == DIGEST for item in data["models"])


async def preflight():
    """Check only local metadata. Never pull, warm up or switch models."""
    try:
        async with (
            aiohttp.ClientSession(
                trust_env=False, auto_decompress=False, timeout=aiohttp.ClientTimeout(total=2)
            ) as session,
            session.get("http://127.0.0.1:11434/api/tags", allow_redirects=False) as response,
        ):
            if response.status == 200 and installed(await read_json(response)):
                return
    except (aiohttp.ClientError, TimeoutError, TypeError, KeyError, AttributeError, ValueError, RecursionError):
        raise web.HTTPServiceUnavailable() from None
    raise web.HTTPServiceUnavailable()


async def infer(request):
    body = payload(request)
    start = time.monotonic()
    await preflight()
    emit("engine", "provider_started", identity=request, model=MODEL)
    try:
        async with (
            aiohttp.ClientSession(
                trust_env=False, auto_decompress=False, timeout=aiohttp.ClientTimeout(total=90)
            ) as session,
            session.post("http://127.0.0.1:11434/api/chat", json=body, allow_redirects=False) as response,
        ):
            if response.status != 200:
                raise web.HTTPTooManyRequests() if response.status == 429 else web.HTTPBadGateway()
            result = checked(await read_json(response), request.options.max_tokens)
    except (aiohttp.ClientError, TypeError, KeyError, ValueError, RecursionError):
        emit("engine", "provider_failed", identity=request, model=MODEL, started=start, error="invalid_or_unavailable")
        raise web.HTTPBadGateway() from None
    emit("engine", "provider_completed", identity=request, started=start, model=MODEL)
    return json.dumps(result).encode() + b"\n"
