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
    async def test_local_provider_cancellation(self):
        import asyncio
        from unittest.mock import AsyncMock, Mock

        from .server import run_worker

        request = Mock()
        request.model_dump_json.return_value = "{}"
        proc = Mock(returncode=None, wait=AsyncMock())
        proc.stdin.drain = AsyncMock()
        proc.stdout.readline = AsyncMock(return_value=b"invoke\n")
        with (
            patch("asyncio.create_subprocess_exec", return_value=proc),
            patch("soc_engine.local_model.infer", side_effect=asyncio.CancelledError) as infer,
            self.assertRaises(asyncio.CancelledError),
        ):
            await run_worker(request, local=True)
        infer.assert_awaited_once()
        proc.kill.assert_called_once()
        proc.wait.assert_awaited_once()

    async def test_operational_worker_cancellation(self):
        import asyncio
        from unittest.mock import AsyncMock, Mock

        from .server import run_worker

        request = Mock()
        request.model_dump_json.return_value = "{}"
        proc = Mock(returncode=None, wait=AsyncMock())
        proc.stdin.drain = AsyncMock()
        proc.stdout.readline = AsyncMock(return_value=b"invoke\n")
        relay = AsyncMock(side_effect=asyncio.CancelledError)
        with (
            patch("asyncio.create_subprocess_exec", return_value=proc) as spawn,
            self.assertRaises(asyncio.CancelledError),
        ):
            await run_worker(request, relay=relay)
        relay.assert_awaited_once()
        env = spawn.call_args.kwargs["env"]
        self.assertEqual(env["SOC_LOCAL_PIPE"], "soc")
        self.assertNotIn("SOC_ENGINE_KEY_FILE", env)
        self.assertNotIn("OPENAI_API_KEY", env)
        proc.kill.assert_called_once()
        proc.wait.assert_awaited_once()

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


class LocalModel(unittest.TestCase):
    def test_opt_in(self):
        from .local_model import MODEL, enabled

        with patch.dict("os.environ", {}, clear=True):
            self.assertFalse(enabled())
        env = {"SOC_ENGINE_LOCAL_MODEL": MODEL, "AISOC_ENV": "test"}
        with patch.dict("os.environ", env, clear=True):
            self.assertTrue(enabled())
        for bad in (
            {"ENV": "prod"},
            {"SOC_ENGINE_BIND": "0.0.0.0"},
            {"AISOC_ENV": "dev"},
            {"SOC_ENGINE_LOCAL_MODEL": "unknown"},
        ):
            with patch.dict("os.environ", {**env, **bad}, clear=True), self.assertRaises(ValueError):
                enabled()

    def test_local_identity(self):
        from .local_model import DIGEST, MODEL, installed

        self.assertFalse(installed({"models": [{"name": MODEL, "digest": "other"}]}))
        self.assertFalse(installed({"models": [{"name": "other", "digest": DIGEST}]}))
        self.assertTrue(installed({"models": [{"name": MODEL, "digest": DIGEST}]}))
        with patch.dict(
            "os.environ",
            {"SOC_ENGINE_LOCAL_MODEL": MODEL, "AISOC_ENV": "test", "SOC_ENGINE_CONCURRENCY": "2"},
            clear=True,
        ):
            from .local_model import enabled

            with self.assertRaises(ValueError):
                enabled()

    def test_provider_contract(self):
        from .local_model import MODEL, checked

        data = dict(
            model=MODEL,
            done=True,
            done_reason="stop",
            prompt_eval_count=3,
            eval_count=5,
            message=dict(role="assistant", content="ok"),
        )
        self.assertEqual(checked(data, 5), {"text": "ok", "input_tokens": 3, "output_tokens": 5})
        for bad in (
            dict(model="other"),
            dict(done=False),
            dict(done_reason="length"),
            dict(eval_count=6),
            dict(prompt_eval_count=True),
            dict(message={**data["message"], "tool_calls": [{}]}),
        ):
            with self.assertRaises(ValueError):
                checked({**data, **bad}, 5)

    def test_projection(self):
        from aiohttp.web import HTTPBadRequest

        from .local_model import payload

        req = SimpleNamespace(
            profile="registry",
            options=SimpleNamespace(max_tokens=10, temperature=0),
            messages=[
                Message(role=role, content=text)
                for role, text in [("system", "first"), ("system", "second"), ("user", "last")]
            ],
        )
        body = payload(req)
        self.assertEqual(
            body["messages"], [{"role": "system", "content": "first\n\nsecond"}, {"role": "user", "content": "last"}]
        )
        self.assertEqual(body["format"], "json")
        req.options.max_tokens = 2049
        with self.assertRaises(HTTPBadRequest):
            payload(req)


if __name__ == "__main__":
    sys.addaudithook(offline)
    unittest.main()
