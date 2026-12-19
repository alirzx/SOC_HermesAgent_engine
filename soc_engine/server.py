"""Whitelist a subset of the pinned API and add one disposable fixture turn."""

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

from aiohttp import web

from .contract import PROFILES, ExecutionRequest, ExecutionResult


async def run_worker(request):
    with tempfile.TemporaryDirectory() as home:
        env = {
            "HOME": home,
            "HERMES_HOME": home + "/state",
            "PATH": "/usr/bin:/bin",
            "PYTHONPATH": os.pathsep.join(sys.path),
            "PYTHONNOUSERSITE": "1",
        }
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
            output, _ = await proc.communicate(request.model_dump_json().encode())
            if proc.returncode:
                raise web.HTTPBadGateway()
            return ExecutionResult.model_validate_json(output)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()


def application(key):
    if len(key) < 32 or not key.isascii() or not key.isalnum():
        raise ValueError("use a random alphanumeric service key")
    from gateway.config import PlatformConfig
    from gateway.platforms.api_server import APIServerAdapter

    adapter = APIServerAdapter(PlatformConfig(enabled=True, extra={"key": key, "model_name": "fixture-summary"}))
    app = web.Application(client_max_size=128 * 1024)
    for method, path, handler in adapter._http_route_table():
        if path in {"/health", "/health/detailed", "/v1/models"}:
            app.router.add_route(method, path, handler)
    slot = asyncio.Lock()

    async def close_stores(_app):
        from gateway.platforms.api_server_drain import close_owned_stores

        close_owned_stores(adapter)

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
        return web.json_response(data)

    async def turn(http):
        denied = adapter._check_auth(http)
        if denied is not None:
            return denied
        try:
            body = await http.read()
            request = ExecutionRequest.model_validate_json(body)
            if len(request.messages) != 3 or set(json.loads(body)) != set(ExecutionRequest.model_fields):
                raise ValueError
        except ValueError:
            raise web.HTTPBadRequest() from None
        if slot.locked():
            raise web.HTTPTooManyRequests()
        async with slot:
            try:
                async with asyncio.timeout(request.budget.timeout_ms / 1000):
                    result = await run_worker(request)
            except TimeoutError:
                raise web.HTTPGatewayTimeout() from None
            except ValueError:
                raise web.HTTPBadGateway() from None
        return web.Response(text=result.model_dump_json(), content_type="application/json")

    app.router.add_get("/v1/capabilities", capabilities)
    app.router.add_post("/v1/soc/execute", turn)
    return app


if __name__ == "__main__":
    key = Path(os.environ["SOC_ENGINE_KEY_FILE"]).read_text().strip()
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
            access_log=None,
        )
