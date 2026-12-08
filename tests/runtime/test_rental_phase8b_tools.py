from __future__ import annotations

import asyncio

from rentalmind.app import build_application
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.actions import AgentAction
from rentalmind.runtime.messages import ToolCall


def _run_tool(tool_name: str, arguments: dict[str, object], message: str = "请执行租房检查"):
    def responder(messages, context, index):
        del messages, context, index
        if not responder.called:
            responder.called = True
            return AgentAction.call_capability(
                ToolCall(id="phase8b-call", name=tool_name, arguments=arguments)
            )
        return AgentAction.final_answer("已完成")

    responder.called = False
    assembly = build_application(
        llm=ScriptedFakeLLM(responder=responder),
        memory_mode="none",
    )
    result = asyncio.run(
        assembly.runtime.run(
            user_message=message,
            user_id="phase8b-user",
            session_id="phase8b-session",
        )
    )
    return assembly, result


def test_runtime_executes_comparison_tool() -> None:
    assembly, result = _run_tool(
        "compare_rental_listings",
        {
            "listings": [
                {"name": "A", "monthly_rent": 5000},
                {"name": "B", "monthly_rent": 4800, "recurring_fee": 300},
            ]
        },
        "比较两个房源",
    )

    assert result.final_message == "已完成"
    assert assembly.registry.resolve("compare_rental_listings") is not None


def test_runtime_executes_risk_and_checklist_tools() -> None:
    _, risk_result = _run_tool(
        "check_rental_listing_risk",
        {"listing_text": "看房前先付款且不提供合同"},
        "检查房源风险",
    )
    _, checklist_result = _run_tool(
        "build_rental_viewing_checklist",
        {"focus": "合同和风险"},
        "生成看房清单",
    )

    assert risk_result.final_message == "已完成"
    assert checklist_result.final_message == "已完成"


def test_runtime_executes_contract_review_workflow_adapter() -> None:
    _, result = _run_tool(
        "review_rental_contract",
        {"contract_text": "月租金5000元，押二付一。维修由出租方负责。"},
        "审查这份租赁合同",
    )

    assert result.final_message == "已完成"


def test_contract_review_keeps_unknown_listing_reference_explicit() -> None:
    observed: dict[str, object] = {}

    def responder(messages, context, index):
        del context
        if index == 0:
            return AgentAction.call_capability(
                ToolCall(
                    id="unknown-ref",
                    name="review_rental_contract",
                    arguments={
                        "contract_text": "月租金5000元，押二付一。",
                        "listing_ref": "Z",
                    },
                )
            )
        observed["tool_message"] = messages[-1].content
        return AgentAction.final_answer("已完成")

    assembly = build_application(
        llm=ScriptedFakeLLM(responder=responder),
        memory_mode="none",
    )
    result = asyncio.run(
        assembly.runtime.run(
            user_message="审查合同并核对Z房源",
            user_id="phase8b-error-user",
            session_id="phase8b-error-session",
        )
    )

    content = observed["tool_message"]
    assert result.final_message == "已完成"
    assert isinstance(content, dict)
    assert content["status"] == "success"
    assert content["output"]["error_type"] == "listing_reference_unknown"


def test_contract_review_does_not_silently_truncate_long_text() -> None:
    observed: dict[str, object] = {}

    def responder(messages, context, index):
        del context
        if index == 0:
            return AgentAction.call_capability(
                ToolCall(
                    id="long-contract",
                    name="review_rental_contract",
                    arguments={
                        "contract_text": "月租金5000元。" + ("附加条款。" * 7000)
                    },
                )
            )
        observed["tool_message"] = messages[-1].content
        return AgentAction.final_answer("已完成")

    assembly = build_application(
        llm=ScriptedFakeLLM(responder=responder),
        memory_mode="none",
    )
    result = asyncio.run(
        assembly.runtime.run(
            user_message="审查超长合同",
            user_id="phase8b-long-user",
            session_id="phase8b-long-session",
        )
    )

    content = observed["tool_message"]
    assert result.final_message == "已完成"
    assert isinstance(content, dict)
    assert content["status"] == "success"
    assert content["output"]["error_type"] == "contract_too_long"


def test_runtime_resolves_current_session_refs_for_compare_and_contract() -> None:
    def responder(messages, context, index):
        del messages, context
        if index == 0:
            return AgentAction.call_capability(
                ToolCall(
                    id="recommend-for-8b",
                    name="recommend_rental_listings",
                    arguments={"city": "上海", "bedrooms": 2},
                )
            )
        if index == 1:
            return AgentAction.call_capability(
                ToolCall(
                    id="select-for-8b",
                    name="save_rental_listing_decision",
                    arguments={"listing_ref": "A", "action": "select"},
                )
            )
        if index == 2:
            return AgentAction.call_capability(
                ToolCall(
                    id="compare-for-8b",
                    name="compare_rental_listings",
                    arguments={"listing_refs": ["A", "B"]},
                )
            )
        if index == 3:
            return AgentAction.call_capability(
                ToolCall(
                    id="contract-for-8b",
                    name="review_rental_contract",
                    arguments={"contract_text": "月租金5600元，押二付一。维修由出租方负责。"},
                )
            )
        return AgentAction.final_answer("已完成")

    assembly = build_application(
        llm=ScriptedFakeLLM(responder=responder),
        memory_mode="none",
    )
    result = asyncio.run(
        assembly.runtime.run(
            user_message="推荐房源，选择A，比较A和B并审查合同",
            user_id="phase8b-chain-user",
            session_id="phase8b-chain-session",
        )
    )

    assert result.final_message == "已完成"
    state = asyncio.run(
        assembly.decision_store.get_context(
            "phase8b-chain-user",
            "phase8b-chain-session",
        )
    )
    assert state.selected == {"listing_id": "sh-pudong-001", "reason": ""}
