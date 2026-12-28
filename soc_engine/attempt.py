"""One original Hermes turn, no domain loop or worker egress."""

import json
import os
import re
import sys

from openai.types.chat import ChatCompletion

from .v2 import Attempt, Identity, Result, Usage
from .worker import FixtureAgent, Rejected


def synthetic_text(request):
    profile = request.profile
    content = request.messages[-1].content
    if profile in ("summary", "api") and "A03 projection" in content:
        alias = re.search(r"HOST_[A-Za-z0-9]{16,48}", content)
        if not alias or "canary.corp.example" in content:
            raise Rejected("denied")
        return "Protected " + alias[0]
    if profile == "investigation" and "A03 registry" in content:
        found = re.search(r"evidence_id=([0-9a-f-]{36}):", content)
        if not found:
            return json.dumps(
                {"action": "tool", "tool": "test.lookup_fixture", "arguments": {"evidence_id": "fixture-1"}}
            )
        return json.dumps(
            {
                "action": "conclude",
                "output": {
                    "status": "completed",
                    "claims": [{"claim": "Fixture observed", "confidence": 0.7, "evidence_ids": [found[1]]}],
                },
            }
        )
    if profile in ("planner", "assessment") and "A03 history" in content:
        root = "00000000-0000-0000-0000-000000000007"
        peer = "00000000-0000-0000-0000-000000000008"
        if profile == "planner" and root in content:
            return json.dumps(
                {
                    "action": "call_tool",
                    "tool": "get_timeline" if peer in content else "get_neighbors",
                    "arguments": {"entity": peer if peer in content else root},
                }
            )
        if profile == "assessment":
            ref = re.search(r'"citation_ref"\s*:\s*"([a-f0-9-]{36}/[a-f0-9-]{36})"', content)
            if not ref or "2025-01-02T03:04:05" not in content:
                raise Rejected("invalid")
            return json.dumps(
                {
                    "summary": "Synthetic history",
                    "historical_claims": [
                        {"claim": "Observed", "citations": [ref[1]]},
                        {"claim": "Invented", "citations": ["invalid"]},
                    ],
                }
            )

    if profile in ("auto", "specialist", "identity", "cloud", "phishing", "insider"):
        return '{"verdict":"true_positive","confidence":0.55,"rationale":"Synthetic fixture only."}'
    if profile == "registry":
        return '{"classification":"synthetic","confidence":0.55}'
    if profile == "investigation":
        return '{"action":"conclude","output":{}}'
    if profile == "planner":
        return '{"action":"insufficient_evidence"}'
    if profile == "siem":
        return json.dumps({"summary": "Synthetic plan", "searches": [{"query": "index=fixture host=synthetic"}]})
    if profile in ("assessment", "forensic", "advisory"):
        return json.dumps({"summary": "Synthetic assessment", "confidence": 0.55, "searches": []})
    if profile == "persian":
        return "# گزارش رخداد آزمایشی"
    if profile == "report":
        return "# Synthetic report\n\nNo verified activity in the supplied fixture."
    return "Synthetic " + profile


class SingleAttempt(FixtureAgent):
    reported = None

    def _interruptible_api_call(self, api_kwargs, **kwargs):
        if self.calls:
            raise Rejected("limit")
        expected = [("system", self.system)] + [(m.role, m.content) for m in self.request.messages[2:]]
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
        if os.getenv("SOC_LOCAL_PIPE"):
            print("invoke", file=sys.__stdout__, flush=True)
            self.reported = json.loads(sys.stdin.buffer.readline())
            text = self.reported["text"]
        else:
            text = synthetic_text(self.request)
            self.reported = {"input_tokens": 10, "output_tokens": 2}
        return ChatCompletion(
            id=str(self.request.attempt_id),
            model=self.model,
            created=1,
            object="chat.completion",
            choices=[
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {
                        "role": "assistant",
                        "content": text,
                    },
                }
            ],
            usage={
                "prompt_tokens": self.reported["input_tokens"],
                "completion_tokens": self.reported["output_tokens"],
                "total_tokens": self.reported["input_tokens"] + self.reported["output_tokens"],
            },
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
        response = agent.run_conversation(request.messages[-1].content, conversation_history=history)
        if (
            not response["completed"]
            or response["failed"]
            or response["partial"]
            or response["interrupted"]
            or agent.calls != 1
            or response["api_calls"] != 1
            or not agent.reported
            or response["final_response"]
            != (agent.reported["text"] if "text" in agent.reported else synthetic_text(request))
            or (response["input_tokens"], response["output_tokens"])
            != (agent.reported["input_tokens"], agent.reported["output_tokens"])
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
            input_tokens=agent.reported["input_tokens"] if agent.reported else None,
            output_tokens=agent.reported["output_tokens"] if agent.reported else None,
            cached_tokens=agent.reported.get("cached_tokens") if agent.reported else None,
            reasoning_tokens=agent.reported.get("reasoning_tokens") if agent.reported else None,
            auxiliary_calls=0,
            tool_calls=0,
        ),
    )
