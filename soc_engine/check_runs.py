"""Loopback-only exercise of stock handlers. Never mounted on the SOC app."""

import asyncio
import secrets
import sys
import threading
from uuid import uuid4

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from .offline import offline
from .v2 import VERSION, Attempt, Message, Options


async def check():
    app = web.Application()
    server = TestServer(app, host="127.0.0.1")

    def restrict(event, args):
        if event == "socket.connect" and args[1] == ("127.0.0.1", server.port):
            return
        offline(event, args)

    sys.addaudithook(restrict)
    from gateway.config import PlatformConfig
    from gateway.platforms.api_server import APIServerAdapter
    from gateway.platforms.api_server_drain import close_owned_stores
    from .attempt import SingleAttempt

    key = secrets.token_hex(24)
    adapter = APIServerAdapter(PlatformConfig(enabled=True, extra={"key": key}))
    pending = threading.Event()
    release = threading.Event()
    agents = []

    class Controlled(SingleAttempt):
        def run_conversation(self, *args, **kwargs):
            if len(agents) == 2:
                pending.set()
                if not release.wait(5):
                    raise RuntimeError("stop never issued")
            return super().run_conversation(*args, **kwargs)

    def create(**kwargs):
        agent = Controlled(
            Attempt(
                version=VERSION,
                run_id=uuid4(),
                turn_id=uuid4(),
                attempt_id=uuid4(),
                profile="summary",
                role="summary",
                timeout_ms=15000,
                options=Options(max_tokens=256, temperature=0),
                messages=(
                    Message(role="system", content="privacy"),
                    Message(role="system", content="SOC"),
                    Message(role="user", content="fixture"),
                ),
            )
        )
        agents.append(agent)
        return agent

    adapter._create_agent = create
    for method, path, handler in adapter._http_route_table():
        if path in {"/v1/runs", "/v1/runs/{run_id}", "/v1/runs/{run_id}/events", "/v1/runs/{run_id}/stop"}:
            app.router.add_route(method, path, handler)
    try:
        async with TestClient(server, headers={"Authorization": "Bearer " + key}) as client:

            async def submit(identifier):
                r = await client.post("/v1/runs", json={"input": "fixture"}, headers={"Idempotency-Key": identifier})
                assert r.status == 202, r.status
                return await r.json()

            first = await submit("first")
            url = "/v1/runs/" + first["run_id"]
            sse = await client.get(url + "/events")
            events = await sse.text()
            assert sse.status == 200 and "run.completed" in events and "Synthetic summary" in events, events[-320:]
            assert (await (await client.get(url)).json())["status"] == "completed"
            replay = await submit("first")
            assert replay["replayed"] and replay["run_id"] == first["run_id"] and len(agents) == 1 and agents[0].calls == 1
            url = "/v1/runs/" + (await submit("second"))["run_id"]
            assert await asyncio.to_thread(pending.wait, 4)
            stop = await client.post(url + "/stop")
            assert (await stop.json())["status"] == "stopping"
            release.set()
            events = await (await client.get(url + "/events")).text()
            assert "run.cancelled" in events, events[-300:]
            assert (await (await client.get(url)).json())["status"] == "cancelled"
            print("original Runs, SSE, idempotency and stop passed")
    finally:
        release.set()
        close_owned_stores(adapter)


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(check(), 25))
