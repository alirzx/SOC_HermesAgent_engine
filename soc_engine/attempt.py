"""One original Hermes turn, no domain loop or real model endpoint."""

import json

from openai.types.chat import ChatCompletion

from .v2 import Attempt, Identity, Result, Usage
from .worker import FixtureAgent, Rejected


def synthetic_text(profile):
    if profile in ("auto", "specialist"):
        return '{"verdict":"true_positive","confidence":0.55,"rationale":"Synthetic fixture only."}'
    if profile == "registry":
        return '{"classification":"synthetic","confidence":0.55}'
    if profile == "investigation":
        return '{"action":"conclude","output":{}}'
    if profile == "planner":
        return '{"action":"insufficient_evidence"}'
    if profile in ("assessment", "forensic", "advisory", "siem"):
        return json.dumps(
            {"summary": "Synthetic assessment", "confidence": 0.55, "searches": []}
        )
    if profile == "persian":
        return "# گزارش رخداد آزمایشی"
    if profile == "report":
        return "# Synthetic report\n\nNo verified activity in the supplied fixture."
    return "Synthetic " + profile


class SingleAttempt(FixtureAgent):
    def _interruptible_api_call(self, api_kwargs, **kwargs):
        if self.calls:
            raise Rejected("limit")
        expected = [("system", self.system)] + [
            (m.role, m.content) for m in self.request.messages[2:]
        ]
        # Restore only outer whitespace trimmed during turn assembly.
        for message, (role, content) in zip(api_kwargs["messages"], expected):
            if message["role"] == role and message["content"] == content.strip():
                message["content"] = content
        actual = [(m["role"], m["content"]) for m in api_kwargs["messages"]]
        if (
            actual != expected
            or api_kwargs.get("tools")
            or api_kwargs["model"] != self.model
            or api_kwargs.get("temperature") != self.request.options.temperature
            or api_kwargs.get("max_tokens") != self.request.options.max_tokens
        ):
            raise Rejected("invalid")
        self.calls += 1
        return ChatCompletion(
            id="fixture",
            model=self.model,
            created=1,
            object="chat.completion",
            choices=[
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {
                        "role": "assistant",
                        "content": synthetic_text(self.request.profile),
                    },
                }
            ],
            usage={"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
        )

    _interruptible_streaming_api_call = _interruptible_api_call

    def _execute_tool_calls(self, *args, **kwargs):
        raise Rejected("denied")


def execute(request: Attempt):
    agent = SingleAttempt(request)
    error = None
    text = ""
    try:
        history = [dict(m) for m in request.messages[2:-1]]
        response = agent.run_conversation(
            request.messages[-1].content, conversation_history=history
        )
        if (
            not response["completed"]
            or response["failed"]
            or response["partial"]
            or response["interrupted"]
            or agent.calls != 1
            or response["api_calls"] != 1
            or response["final_response"] != synthetic_text(request.profile)
            or (response["input_tokens"], response["output_tokens"]) != (10, 2)
        ):
            raise Rejected("provider")
        text = response["final_response"]
    except Rejected as exc:
        error = str(exc)
    except Exception:
        error = "provider"
    return Result(
        **{k: getattr(request, k) for k in Identity.model_fields},
        state="failed" if error else "completed",
        text=text,
        error=error,
        usage=Usage(
            attempts=agent.calls,
            input_tokens=10 * agent.calls,
            output_tokens=2 * agent.calls,
            auxiliary_calls=0,
            tool_calls=0,
        ),
    )
