from __future__ import annotations

import asyncio

from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.observability.cost import CostCalculator, Pricing
from rentalmind.observability.metrics import MetricsAggregator
from rentalmind.observability.prometheus import render_prometheus
from rentalmind.observability.trace import TraceProjector
from rentalmind.runtime.messages import Message
from rentalmind.runtime.loop import Runtime
from rentalmind.runtime.messages import ToolCall
from rentalmind.capabilities.registry import CapabilityRegistry
from rentalmind.tools.spec import ToolExecutionContext, ToolSpec


def _echo(arguments, context: ToolExecutionContext):
    return {"echo": arguments["text"]}


def _runtime():
    registry = CapabilityRegistry()
    registry.register(
        ToolSpec(
            name="echo",
            description="echo",
            input_schema={
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
                "additionalProperties": False,
            },
            handler=_echo,
        )
    )

    def responder(messages, context, index):
        del context, index
        if not any(message.role == "tool" for message in messages):
            return Message.assistant(tool_calls=(
                ToolCall(id="obs-echo", name="echo", arguments={"text": "hello"}),
            ))
        return Message.assistant("done")

    return Runtime(llm=ScriptedFakeLLM(responder=responder), registry=registry)


def test_trace_metrics_cost_and_prometheus_are_projected_from_events() -> None:
    runtime = _runtime()
    result = asyncio.run(runtime.run(user_message="hello"))
    events = runtime.event_log.for_run(result.run_id)
    trace = TraceProjector().project(events)
    assert trace.status == "completed"
    assert trace.tool_spans[0].tool_name == "echo"

    aggregator = MetricsAggregator(
        cost_calculator=CostCalculator(default=Pricing(input_per_1k=1.0, output_per_1k=2.0))
    )
    aggregator.observe(events)
    snapshot = aggregator.snapshot()
    assert snapshot.runs_total == 1
    assert snapshot.runs_completed == 1
    assert snapshot.tool_stats["echo"]["success_rate"] == 1.0
    text = render_prometheus(snapshot)
    assert "rentalmind_runs_total 1" in text
    assert 'rentalmind_tool_calls_total{tool="echo"} 1' in text
