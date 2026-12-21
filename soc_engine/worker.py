"""One disposable, offline Hermes conversation per request."""

import json
import os
import sys
from contextlib import redirect_stdout

from openai.types.chat import ChatCompletion
from run_agent import AIAgent
from tools.registry import registry

from .contract import (
    PROFILES,
    ExecutionMode,
    ExecutionRequest,
    ExecutionResult,
    ToolDefinition,
    ToolResult,
    UsageRecord,
)
from .local_model import MODEL
from .v2 import VERSION, Attempt


class Rejected(BaseException):
    """Abort the Hermes retry loop on a fixture policy failure."""


class FixtureAgent(AIAgent):
    def __init__(self, request):
        self.request = request
        v2 = isinstance(request, Attempt)
        self.policy = None if v2 else PROFILES[request.profile]
        self.calls = self.echoes = 0
        self.system = "\n\n".join(
            m.content for m in (request.messages[:2] if v2 else request.messages[:-1])
        )
        super().__init__(
            provider="custom",
            base_url="http://127.0.0.1:1/v1",
            api_key="fixture",
            model=MODEL if v2 and os.getenv("SOC_LOCAL_PIPE") else "fixture-" + request.role,
            max_iterations=1 if v2 else self.policy.attempts,
            enabled_toolsets=[],
            skip_memory=True,
            skip_context_files=True,
            skip_background_review=True,
            quiet_mode=True,
            max_tokens=request.options.max_tokens,
            request_overrides={"temperature": request.options.temperature}
            if request.options.temperature is not None
            else {},
            run_budget_seconds=(request.timeout_ms if v2 else request.budget.timeout_ms)
            / 1000,
        )
        self._api_max_retries = 1
        # Upstream also has a separate recovery ladder after ordinary retries.
        self._auto_recovery_cycles = 0
        self.compression_enabled = False
        self._disable_streaming = True
        self.tools = []
        self.valid_tool_names = set()
        if self.policy and self.policy.tools:
            schema = {
                "name": "test.echo",
                "description": "Echo one fixture",
                "parameters": {
                    "type": "object",
                    "properties": {"value": {"type": "string", "enum": ["fixture"]}},
                    "required": ["value"],
                    "additionalProperties": False,
                },
            }
            registry.register("test.echo", "fixture", schema, self.echo)
            self.tools = [{"type": "function", "function": schema}]
            self.valid_tool_names = {"test.echo"}

    def echo(self, args):
        value = ToolDefinition.model_validate(args)
        if self.echoes or not self.policy.tools:
            raise Rejected("limit")
        self.echoes += 1
        return ToolResult(echo=value.value).model_dump_json()

    def _build_system_prompt(self, *args, **kwargs):
        return self.system

    def _execute_tool_calls(self, assistant_message, *args, **kwargs):
        calls = assistant_message.tool_calls
        if not self.policy.tools or self.echoes or len(calls) != 1:
            raise Rejected("limit")
        fn = calls[0].function
        if fn.name != "test.echo":
            raise Rejected("denied")
        try:
            ToolDefinition.model_validate_json(fn.arguments)
        except ValueError:
            raise Rejected("invalid") from None
        super()._execute_tool_calls(assistant_message, *args, **kwargs)
        if self.echoes != 1:
            raise Rejected("tool")

    def _interruptible_api_call(self, api_kwargs, **kwargs):
        if self.calls >= self.policy.attempts:
            raise Rejected("limit")
        messages = api_kwargs["messages"]
        expected = [
            ("system", self.system),
            ("user", self.request.messages[-1].content),
        ]
        if (
            [(m["role"], m["content"]) for m in messages[:2]] != expected
            or len(messages) != 2 + 2 * self.calls
            or api_kwargs["model"] != self.model
            or api_kwargs.get("max_tokens") != self.request.options.max_tokens
            or api_kwargs.get("temperature") != 0
            or [t["function"]["name"] for t in api_kwargs.get("tools", [])]
            != sorted(self.valid_tool_names)
        ):
            raise Rejected("invalid")
        self.calls += 1
        message = {"role": "assistant", "content": "Synthetic summary"}
        if self.policy.mode == ExecutionMode.STRUCTURED:
            message["content"] = '{"classification":"synthetic","confidence":0.75}'
        if self.policy and self.policy.tools:
            if self.calls == 1:
                message = {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "fixture_call",
                            "type": "function",
                            "function": {
                                "name": "test.echo",
                                "arguments": '{"value":"fixture"}',
                            },
                        }
                    ],
                }
            else:
                if messages[-1]["role"] != "tool" or json.loads(
                    messages[-1]["content"]
                ) != {"echo": "fixture"}:
                    raise Rejected("tool")
                message["content"] = "Echo verified"
        return ChatCompletion(
            id="fixture",
            model=self.model,
            created=1,
            object="chat.completion",
            choices=[
                {
                    "index": 0,
                    "finish_reason": "tool_calls"
                    if "tool_calls" in message
                    else "stop",
                    "message": message,
                }
            ],
            usage={"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
        )

    _interruptible_streaming_api_call = _interruptible_api_call


def execute(req):
    agent = FixtureAgent(req)
    error, text = None, ""
    try:
        result = agent.run_conversation(req.messages[-1].content)
        if (
            not result["completed"]
            or result["failed"]
            or result["partial"]
            or result["api_calls"] != agent.calls
            or agent.calls != agent.policy.attempts
            or agent.echoes != agent.policy.tools
            or result["input_tokens"] != agent.calls * 10
            or result["output_tokens"] != agent.calls * 2
        ):
            raise Rejected("provider")
        text = result["final_response"]
    except Rejected as exc:
        error = str(exc)
    return ExecutionResult(
        version=req.version,
        run_id=req.run_id,
        correlation_id=req.correlation_id,
        model=agent.model,
        state="failed" if error else "completed",
        text=text,
        error=error,
        usage=UsageRecord(
            attempts=agent.calls,
            tool_calls=agent.echoes,
            input_tokens=agent.calls * 10,
            output_tokens=agent.calls * 2,
        ),
    )


def main():
    with redirect_stdout(sys.stderr):
        raw = sys.stdin.buffer.readline() if os.getenv("SOC_LOCAL_PIPE") else sys.stdin.buffer.read()
        if json.loads(raw).get("version") == VERSION:
            from .attempt import execute as execute_attempt

            result = execute_attempt(Attempt.model_validate_json(raw))
        else:
            result = execute(ExecutionRequest.model_validate_json(raw))
    print(result.model_dump_json())
