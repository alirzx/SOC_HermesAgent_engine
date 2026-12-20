"""Offline behavior checks. Run with an empty environment and disposable home."""

import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from .contract import ExecutionMode, ExecutionRequest, Message
from .offline import offline
from .worker import FixtureAgent, Rejected


class ToolPolicy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.agent = FixtureAgent(
            ExecutionRequest(
                profile="soc-tool-test",
                role="summary",
                mode=ExecutionMode.TOOL,
                agent="fixture",
                agent_version="1",
                messages=(
                    Message(role="system", content="test"),
                    Message(role="user", content="fixture"),
                ),
            )
        )

    def invoke(self, name="test.echo", arguments='{"value":"fixture"}'):
        fn = SimpleNamespace(name=name, arguments=arguments)
        self.agent._execute_tool_calls(SimpleNamespace(tool_calls=[SimpleNamespace(function=fn)]), [], "fixture")

    def test_recovery_disabled(self):
        from agent.turn_recovery_autorecover import auto_recovery_cycles

        self.assertEqual(auto_recovery_cycles(self.agent), 0)

    def test_denied(self):
        with self.assertRaisesRegex(Rejected, "denied"):
            self.invoke(name="test.unknown")

    def test_schema(self):
        for args in (
            "{}",
            '{"value":"other"}',
            '{"value":"fixture","extra":0}',
            "broken",
        ):
            with self.assertRaisesRegex(Rejected, "invalid"):
                self.invoke(arguments=args)

    def test_limit(self):
        with (
            patch.object(self.agent, "echoes", 1),
            self.assertRaisesRegex(Rejected, "limit"),
        ):
            self.invoke()
        with (
            patch.object(self.agent, "calls", 2),
            self.assertRaisesRegex(Rejected, "limit"),
        ):
            self.agent._interruptible_api_call({})

    def test_failed_dispatch(self):
        with (
            patch("run_agent.AIAgent._execute_tool_calls"),
            self.assertRaisesRegex(Rejected, "tool"),
        ):
            self.invoke()

    def test_network_denied(self):
        import socket

        with self.assertRaises(PermissionError):
            socket.getaddrinfo("offline.invalid", 80)


class NativeRoutes(unittest.TestCase):
    def test_native_routes(self):
        import asyncio

        asyncio.run(self.routes())

    async def routes(self):
        import secrets

        from aiohttp.test_utils import make_mocked_request
        from gateway.config import PlatformConfig
        from gateway.platforms.api_server import APIServerAdapter

        key = secrets.token_hex(24)
        adapter = APIServerAdapter(PlatformConfig(enabled=True, extra={"key": key}))
        routes = {path: (method, handler) for method, path, handler in adapter._http_route_table()}
        for path in (
            "/health",
            "/health/detailed",
            "/v1/models",
            "/v1/toolsets",
            "/v1/capabilities",
            "/v1/chat/completions",
            "/v1/responses",
            "/v1/runs",
            "/v1/runs/{run_id}",
            "/v1/runs/{run_id}/events",
            "/v1/runs/{run_id}/stop",
        ):
            method, handler = routes[path]
            with self.subTest(path=path):
                req = make_mocked_request(method, path, match_info={"run_id": "fixture"})
                self.assertEqual((await handler(req)).status, 200 if path == "/health" else 401)
                if path in {"/v1/chat/completions", "/v1/responses", "/v1/runs"}:
                    req = make_mocked_request(method, path, headers={"Authorization": "Bearer " + key})
                    req.json = unittest.mock.AsyncMock(return_value={})
                    self.assertEqual((await handler(req)).status, 400)
                if path == "/v1/toolsets":
                    req = make_mocked_request(method, path, headers={"Authorization": "Bearer " + key})
                    self.assertEqual((await handler(req)).status, 200)
        from gateway.platforms.api_server_drain import close_owned_stores

        close_owned_stores(adapter)


class WorkerLifecycle(unittest.IsolatedAsyncioTestCase):
    async def test_crash_and_cancel(self):
        import asyncio
        from unittest.mock import AsyncMock, Mock

        from aiohttp.web import HTTPBadGateway

        from .server import run_worker

        request = Mock()
        request.model_dump_json.return_value = "{}"
        crashed = Mock(returncode=1, communicate=AsyncMock(return_value=(b"", b"")))
        pending = Mock(returncode=None, communicate=AsyncMock(side_effect=asyncio.CancelledError), wait=AsyncMock())
        with patch("asyncio.create_subprocess_exec", side_effect=[crashed, pending]) as spawn:
            with self.assertRaises(HTTPBadGateway):
                await run_worker(request)
            crashed.kill.assert_not_called()
            self.assertEqual(spawn.await_count, 1)
            with self.assertRaises(asyncio.CancelledError):
                await run_worker(request)
            pending.kill.assert_called_once()
            pending.wait.assert_awaited_once()
            self.assertEqual(spawn.await_count, 2)


if __name__ == "__main__":
    sys.addaudithook(offline)
    unittest.main()
