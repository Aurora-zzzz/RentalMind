"""Scripted tool choices used solely to exercise the offline evaluation path."""

import asyncio
import json

from ..llm.protocol import ModelResponse
from ..runtime.messages import Message, ToolCall


def search(**fields):
    return "search_listings", fields


def knowledge(query):
    return "search_rental_knowledge", {"query": query}


def tool(name, **fields):
    return name, fields


def numbers(**fields):
    return "verify_rental_numbers", fields


def fee(rent, payment, **fees):
    return dict(contract_monthly_rent=rent, deposit_months=1, payment_months=payment,
                lease_start="2026-05-01", lease_end="2027-04-30", **fees)


def _actions(*items):
    return items


class GoldenScript:
    def __init__(self, scenario):
        self.case = int(scenario["id"][1:3])
        self.turn = self.step = self.seq = 0

    def begin_turn(self, index):
        self.turn, self.step = index, 0

    def actions(self):
        match self.case:
            case 1: return _actions(search(city="上海", max_rent=6000, bedrooms=1, rent_type="whole"))
            case 2: return _actions(search(city="上海", district="陆家嘴", max_rent=2000, bedrooms=2, rent_type="whole"))
            case 4:
                query = search(city="上海", max_rent=6500)
                return _actions(tool("manage_rental_case", action="exclude", listing_ref="#1", reason="离地铁太远"), query) if self.turn else _actions(query)
            case 5: return _actions(knowledge("自然损耗 维修责任"))
            case 6:
                if not self.turn:
                    return _actions(tool("ask_user", question="新建杭州档案还是更新上海档案？"))
                return _actions(tool("manage_rental_case", action="create_case", title="杭州备选"),
                              search(city="杭州", max_rent=4500, bedrooms=1, rent_type="whole"))
            case 7:
                return _actions(tool("manage_rental_case", action="add_external_listing", external_listing={
                    "title": "田林雅居", "city": "上海", "district": "徐汇", "monthly_rent": 4800,
                    "rent_type": "whole", "bedrooms": 1,
                }), numbers(**fee(4800, 3, agency_fee=2400, monthly_service_fee=200, monthly_utility_estimate=250)))
            case 8:
                return _actions(tool("load_skill", skill_id="contract-and-dispute"),
                              numbers(listing_ref="ext-selected", **fee(4500, 3, deposit_amount=5000)))
            case 9: return _actions(numbers(**fee(5000, 1)))
            case 10: return _actions(tool("load_skill", skill_id="contract-and-dispute"), knowledge("押金 证据 投诉"))
            case 11: return _actions(tool("load_skill", skill_id="viewing-checklist"), knowledge("看房 一楼 防潮"))
            case 12: return _actions(tool("run_parallel_vetting", targets=[{"label": label} for label in
                                       ("明珠花园", "锦绣新村", "云栖公寓")]))
            case 13: return _actions(tool("search_public_evidence", query="星辰寓"))
            case 14: return _actions(knowledge("二房东 转租 书面同意 买卖不破租赁"))
            case 15: return _actions(knowledge("量子物理黑洞蒸发公式"))
            case 17: return _actions(tool("recall_memory", query="静安 高架桥 太吵 一楼"))
            case 18: return _actions(tool("search_public_evidence", query="阳光花园"))
            case 19:
                return _actions(numbers(compare_items=[
                    fee(4600, 3, agency_fee=2400, monthly_service_fee=150, monthly_utility_estimate=200),
                    fee(4400, 1, agency_fee=0, monthly_service_fee=350, monthly_utility_estimate=300),
                    fee(4100, 3),
                ]))
            case 20:
                if self.turn == 0:
                    return _actions(search(city="上海", max_rent=5500, bedrooms=1, rent_type="whole"))
                if self.turn == 1:
                    return _actions(knowledge("租房合同 押金 维修 转租 自然损耗"))
        return ()

    async def respond(self, *, messages, context, purpose=None, options=None):
        self.seq += 1
        if purpose in {"context_compaction", "memory_summary"}:
            return ModelResponse(Message.assistant(
                '{"summary":"上海整租一室，预算不超过5500，不要一楼，不接受商水商电。"}'))
        if purpose == "memory_extract":
            rows = [{"key": key, "value": value, "category": "preference", "operation": "upsert", "confidence": 1}
                    for key, value in (("budget_max", 6000), ("rent_type", "whole"))] if self.case == 16 else []
            return ModelResponse(Message.assistant(json.dumps({"profile_candidates": rows})))
        if purpose == "subagent":
            if messages[-1].role == "tool":
                return ModelResponse(Message.assistant("Public evidence tool returned."))
            prompt = str(messages[-1].content)
            label = next((x for x in ("明珠花园", "锦绣新村", "云栖公寓") if x in prompt), "")
            if label == "云栖公寓":
                await asyncio.sleep(20)
            return self.call("search_public_evidence", {"query": label})
        actions = self.actions()
        if self.step < len(actions):
            name, args = actions[self.step]
            self.step += 1
            return self.call(name, args)
        return ModelResponse(Message.assistant("离线回放结束。此文本不参与语义质量评分。"))

    def call(self, name, args):
        return ModelResponse(Message.assistant(tool_calls=(ToolCall(str(self.seq), name, args),)))
