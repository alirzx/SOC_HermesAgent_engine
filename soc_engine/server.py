"""Expose a narrow authenticated API for disposable protected turns."""

import asyncio
import json
import logging
import os
import sys
import tempfile
import time
from pathlib import Path

from aiohttp import web

from . import local_model, v2
from .audit import emit
from .contract import PROFILES, ExecutionRequest, ExecutionResult


async def run_worker(request, *, local=False, relay=None):
    with tempfile.TemporaryDirectory() as home:
        env = {
            "HOME": home,
            "HERMES_HOME": home + "/state",
            "PATH": "/usr/bin:/bin",
            "PYTHONPATH": os.pathsep.join(sys.path),
            "PYTHONNOUSERSITE": "1",
        }
        if local or relay:
            env["SOC_LOCAL_PIPE"] = "soc" if relay else "1"
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-B",
            "-m",
            "soc_engine.offline",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env=env,
            cwd=home,
        )
        try:
            wire = request.model_dump_json().encode()
            if local or relay:
                # The worker has no network. Only the parent knows the fixed endpoint.
                proc.stdin.write(wire + b"\n")
                await proc.stdin.drain()
                if await proc.stdout.readline() != b"invoke\n":
                    raise web.HTTPBadGateway()
                wire = await relay() if relay else await local_model.infer(request)
            output, _ = await proc.communicate(wire)
            if proc.returncode:
                raise web.HTTPBadGateway()
            return (v2.Result if isinstance(request, v2.Attempt) else ExecutionResult).model_validate_json(output)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()


def application(key):
    if not 32 <= len(key) <= 256 or not key.isascii() or not key.isalnum():
        raise ValueError("use a random alphanumeric service key")
    from gateway.config import PlatformConfig
    from gateway.platforms.api_server import APIServerAdapter

    local = local_model.enabled()
    mode = os.getenv("SOC_ENGINE_MODE", "fixture")
    if mode not in {"fixture", "operational"} or (local and mode != "fixture"):
        raise ValueError("invalid SOC engine mode")
    operational = mode == "operational"
    pending = {}
    adapter = APIServerAdapter(
        PlatformConfig(
            enabled=True,
            extra={
                "key": key,
                "model_name": local_model.MODEL if local else "soc-provider" if operational else "fixture-summary",
            },
        )
    )
    # Upstream includes user-controlled headers in its auth warning.
    adapter._request_audit_log_suffix = lambda request: "restricted SOC route"

    @web.middleware
    async def observe(http, handler):
        started = time.monotonic()
        try:
            response = await handler(http)
        except asyncio.CancelledError:
            emit("engine", "cancelled", identity=http.get("attempt"), started=started, error="cancelled")
            raise
        except web.HTTPException as exc:
            code = {
                400: "invalid",
                403: "policy",
                409: "duplicate",
                429: "overload",
                502: "worker",
                503: "not_ready",
                504: "timeout",
            }.get(exc.status, "request")
            emit("engine", "rejected", identity=http.get("attempt"), started=started, error=code)
            raise
        except Exception:
            emit("engine", "failed", identity=http.get("attempt"), started=started, error="internal")
            raise web.HTTPInternalServerError() from None
        if response.status in (401, 403):
            emit("engine", "rejected", error="authorization", started=started)
        return response

    app = web.Application(client_max_size=1024 * 1024, middlewares=[observe])
    for method, path, handler in adapter._http_route_table():
        if path in {"/health", "/health/detailed", "/v1/models"}:
            app.router.add_route(method, path, handler)
    capacity = int(os.getenv("SOC_ENGINE_CONCURRENCY", "1"))
    if not 1 <= capacity <= 8:
        raise ValueError("invalid concurrency")
    slot = asyncio.Semaphore(capacity)
    recent = {}
    remaining = 24

    async def close_stores(_app):
        from gateway.platforms.api_server_drain import close_owned_stores

        close_owned_stores(adapter)
        emit("engine", "shutdown")

    async def startup(_app):
        emit("engine", "started")

    app.on_startup.append(startup)
    app.on_cleanup.append(close_stores)

    async def capabilities(http):
        original = await adapter._handle_capabilities(http)
        if original.status != 200:
            return original
        data = json.loads(original.body)
        data["features"] = {"soc_fixture": True}
        data["endpoints"] = {"execute": {"method": "POST", "path": "/v1/soc/execute"}}
        data["soc"] = {
            "version": "soc.execution.v1",
            "profiles": sorted(PROFILES),
            "synthetic": True,
        }
        data["soc_v2"] = {
            "version": v2.VERSION,
            "profiles": sorted(v2.PROFILES),
            "synthetic": True,
        }
        if local:
            if remaining <= 0:
                raise web.HTTPServiceUnavailable()
            await local_model.preflight()
            data["soc_v2"] = {"version": v2.VERSION, "profiles": sorted(v2.PROFILES), "local_model": local_model.MODEL}
            data.pop("soc", None)
        if operational:
            data["features"] = {"soc_provider": True}
            data.pop("soc")
            data["soc_v2"] = {"version": v2.VERSION, "profiles": sorted(v2.PROFILES), "provider": "soc"}
        return web.json_response(data)

    async def resume(http):
        denied = adapter._check_auth(http)
        if denied is not None:
            return denied
        try:
            result = v2.Result.model_validate_json(await http.read())
        except ValueError:
            raise web.HTTPBadRequest() from None
        pair = pending.get(result.attempt_id)
        if not pair:
            raise web.HTTPConflict()
        request, future = pair
        if future.done() or any(getattr(request, k) != getattr(result, k) for k in v2.Identity.model_fields):
            raise web.HTTPConflict()
        usage = result.usage
        if (
            result.state != "completed"
            or not usage.input_tokens
            or not usage.output_tokens
            or usage.output_tokens > request.options.max_tokens
        ):
            raise web.HTTPBadRequest()
        future.set_result(
            json.dumps(
                dict(text=result.text, input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                     cached_tokens=usage.cached_tokens, reasoning_tokens=usage.reasoning_tokens)
            ).encode()
            + b"\n"
        )
        return web.Response(status=204)

    async def delegated(http, request, started):
        stream = web.StreamResponse(headers={"Content-Type": "application/x-ndjson"})

        async def relay():
            emit("engine", "worker_ready", identity=request, started=started, retries=0)
            future = asyncio.get_running_loop().create_future()
            pending[request.attempt_id] = (request, future)
            try:
                await stream.prepare(http)
                await stream.write((str(request.attempt_id) + "\n").encode())
                relay_start = time.monotonic()
                response = await future
                emit("engine", "relay_completed", identity=request, started=relay_start, retries=0)
                return response
            finally:
                pending.pop(request.attempt_id, None)

        result = await run_worker(request, relay=relay)
        await stream.write(result.model_dump_json().encode())
        await stream.write_eof()
        emit("engine", result.state, identity=request, started=started, retries=0, usage=result.usage, error=result.error)
        return stream

    async def turn(http):
        nonlocal remaining
        denied = adapter._check_auth(http)
        if denied is not None:
            return denied
        try:
            body = await http.read()
            raw = json.loads(body)
            if not isinstance(raw, dict):
                raise ValueError
            if raw.get("version") == v2.VERSION:
                request = v2.Attempt.model_validate_json(body)
                key_id = request.attempt_id
                deadline = request.timeout_ms / 1000
            else:
                request = ExecutionRequest.model_validate_json(body)
                if len(request.messages) != 3 or set(raw) != set(ExecutionRequest.model_fields):
                    raise ValueError
                key_id = request.run_id
                deadline = request.budget.timeout_ms / 1000
        except ValueError:
            raise web.HTTPBadRequest() from None
        if operational != (http.headers.get("X-SOC-Provider") == "soc") or (
            operational and not isinstance(request, v2.Attempt)
        ):
            raise web.HTTPForbidden()
        if local:
            if not isinstance(request, v2.Attempt) or http.headers.get(local_model.HEADER) != local_model.MODEL:
                raise web.HTTPForbidden()
            local_model.payload(request)
            if remaining <= 0:
                raise web.HTTPTooManyRequests()
        elif local_model.HEADER in http.headers:
            raise web.HTTPForbidden()
        http["attempt"] = request
        now = asyncio.get_running_loop().time()
        while recent and next(iter(recent.values())) <= now:
            recent.pop(next(iter(recent)))
        if key_id in recent:
            raise web.HTTPConflict()
        if slot.locked() or len(recent) >= 8192:
            raise web.HTTPTooManyRequests()
        async with slot:
            if local:
                remaining -= 1
            recent[key_id] = now + 900
            started = time.monotonic()
            emit("engine", "admitted", identity=request)
            try:
                async with asyncio.timeout(deadline):
                    if operational:
                        return await delegated(http, request, started)
                    result = await run_worker(request, local=local)
            except TimeoutError:
                raise web.HTTPGatewayTimeout() from None
            except ValueError:
                raise web.HTTPBadGateway() from None
        emit("engine", result.state, identity=request, started=started, usage=result.usage, error=result.error)
        return web.Response(text=result.model_dump_json(), content_type="application/json")

    if operational:
        app.router.add_post("/v1/soc/result", resume)
    app.router.add_get("/v1/capabilities", capabilities)
    app.router.add_post("/v1/soc/execute", turn)
    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logging.getLogger("soc.execution").setLevel(logging.INFO)
    key = Path(os.environ["SOC_ENGINE_KEY_FILE"]).read_text(encoding="ascii").strip()
    host = os.getenv("SOC_ENGINE_BIND", "127.0.0.1")
    if host not in {"127.0.0.1", "0.0.0.0"}:
        raise ValueError("unsupported bind address")
    with tempfile.TemporaryDirectory() as state:
        os.environ.update(HOME=state, HERMES_HOME=state + "/state")
        web.run_app(
            application(key),
            host=host,
            port=8097,
            handler_cancellation=True,
            shutdown_timeout=15,
            access_log=None,
        )
