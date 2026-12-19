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
        sys.addaudithook(offline)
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
        self.agent._execute_tool_calls(
            SimpleNamespace(tool_calls=[SimpleNamespace(function=fn)]), [], "fixture"
        )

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


if __name__ == "__main__":
    unittest.main()
