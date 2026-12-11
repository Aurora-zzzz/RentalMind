"""Native tools for updating execution state and asking for input."""

from dataclasses import dataclass

from ..capabilities.registry import CapabilityRegistry
from ..tools.spec import ToolSpec

PLAN_STATUSES = ("pending", "in_progress", "completed", "blocked")


@dataclass(frozen=True)
class FrameworkResult:
    output: dict
    plan: tuple[dict[str, str], ...] | None = None
    question: str | None = None


def _update_plan(arguments, _context):
    steps = arguments["steps"]
    if len(steps) > 32:
        raise ValueError("At most 32 plan steps are allowed")
    seen = set()
    for step in steps:
        if not isinstance(step, dict) or set(step) - {"id", "title", "status", "note"}:
            raise ValueError("Invalid plan step")
        for field in ("id", "title", "status"):
            if not isinstance(step.get(field), str) or not step[field].strip():
                raise ValueError(f"Invalid plan step {field}")
        if step["id"] in seen or step["status"] not in PLAN_STATUSES:
            raise ValueError("Duplicate step ID or invalid status")
        if any(not isinstance(value, str) or len(value) > 500 for value in step.values()):
            raise ValueError("Plan fields must be short strings")
        seen.add(step["id"])
    return FrameworkResult({"updated": True, "step_count": len(steps)}, tuple(steps))


def _ask_user(arguments, _context):
    question = arguments["question"].strip()
    options = arguments.get("options", [])
    if not question or len(question) > 2000 or len(options) > 10:
        raise ValueError("Invalid question or options length")
    if any(not isinstance(option, str) or not option.strip() or len(option) > 500 for option in options):
        raise ValueError("Options must be short nonempty strings")
    return FrameworkResult({"question": question, "options": options}, question=question)


def register_framework_tools(registry: CapabilityRegistry) -> None:
    tools = (ToolSpec(
        name="update_plan",
        description="Replace the optional advisory checklist for this run.",
        input_schema={
            "type": "object", "required": ["steps"], "additionalProperties": False,
            "properties": {"steps": {"type": "array", "items": {
                "type": "object", "required": ["id", "title", "status"],
                "additionalProperties": False, "properties": {
                    "id": {"type": "string"}, "title": {"type": "string"},
                    "status": {"type": "string", "enum": list(PLAN_STATUSES)},
                    "note": {"type": "string"},
                },
            }}},
        },
        side_effect="write", handler=_update_plan,
    ), ToolSpec(
        name="ask_user",
        description=("Suspend this run only for a blocking decision during an ongoing task that must "
                     "resume after confirmation. Use final text for routine clarification, advice or tradeoffs."),
        input_schema={
            "type": "object", "required": ["question"], "additionalProperties": False,
            "properties": {
                "question": {"type": "string"},
                "options": {"type": "array", "items": {"type": "string"}},
            },
        },
        side_effect="write", handler=_ask_user,
    ))
    for tool in tools:
        current = registry.resolve(tool.name)
        if current is None:
            registry.register(tool)
        elif current != tool:
            raise ValueError(f"Reserved framework tool name: {tool.name}")
