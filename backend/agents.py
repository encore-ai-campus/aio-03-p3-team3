"""Typed state and a fixed set of tools for the three promotion agents."""
import asyncio
import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

import httpx
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field


BenefitKind = Literal["logistics", "saver"]


class Benefit(BaseModel):
    starts: str
    ends: str
    scope: Literal["ALL"]


class Mission(BaseModel):
    eligible: bool
    waiting: bool
    stowed_count: int = Field(ge=0)
    previous_stow: bool
    first_stow_date: str | None
    achieved_at: str | None
    promotion_id: str
    counted_vis: list[str]
    all_vis: list[str]
    expected: dict[BenefitKind, Benefit]


class State(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seller_id: str = Field(min_length=1)
    status: str = "시작"
    mission: Mission | None = None
    actual: dict[BenefitKind, dict] = Field(default_factory=dict)
    missing: list[BenefitKind] = Field(default_factory=list)
    attempted: dict[BenefitKind, str] = Field(default_factory=dict)


class ToolArguments(BaseModel):
    # The model cannot choose a seller, change policy, or specify the mutation.
    model_config = ConfigDict(extra="forbid")
    rationale: str = Field(min_length=1, max_length=200)


@dataclass(frozen=True)
class Agent:
    role: str
    tool: str
    description: str

    async def request_tool(self, evidence, key):
        parameters = ToolArguments.model_json_schema()
        payload = {
            "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            "messages": [
                {"role": "system", "content": f"NSP {self.role} 담당입니다. 제공된 집계만 참조해 도구 호출 근거를 한국어 한 문장으로 작성하세요."},
                {"role": "user", "content": json.dumps(evidence, ensure_ascii=False)},
            ],
            "tools": [{"type": "function", "function": {
                "name": self.tool, "description": self.description, "parameters": parameters,
            }}],
            "tool_choice": {"type": "function", "function": {"name": self.tool}},
            "parallel_tool_calls": False,
        }
        async with httpx.AsyncClient(timeout=None, trust_env=False) as client:
            response = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {key}"}, json=payload,
            )
            response.raise_for_status()
            call, = response.json()["choices"][0]["message"]["tool_calls"]
            if call["type"] != "function" or call["function"]["name"] != self.tool:
                raise ValueError("허용되지 않은 도구")
            return ToolArguments.model_validate_json(call["function"]["arguments"]).rationale

    def plan(self, evidence):
        key = os.getenv("OPENAI_API_KEY")
        if not key or os.getenv("NSP_AGENT_AI", "").lower() not in {"1", "true"}:
            return None
        start = time.monotonic()
        details = {"tool": self.tool, "started_at": datetime.now(timezone.utc).isoformat(),
                   "timed_out": False, "next_action": self.tool}
        try:
            rationale = asyncio.run(asyncio.wait_for(self.request_tool(evidence, key), 20))
            details.update(result="완료", rationale=rationale)
        except (TimeoutError, httpx.TimeoutException):
            details.update(result="시간 초과", timed_out=True, next_action="규칙 기반 도구 실행")
        except (httpx.HTTPError, ValueError, IndexError, KeyError, TypeError):
            details.update(result="호출 실패", next_action="규칙 기반 도구 실행")
        details["elapsed_seconds"] = round(time.monotonic() - start, 3)
        return details

    def bind(self, tool):
        """Route only validated tool calls to the local function for this role."""
        def run(state: State):
            evidence = {"status": state.status}
            if state.mission:
                evidence.update(stowed_count=state.mission.stowed_count,
                                eligible=state.mission.eligible, missing=state.missing)
            result = tool(state, self.plan(evidence))
            return State.model_validate({**state.model_dump(), **result})
        return run


ELIGIBILITY = Agent("자격 검증", "check_mission", "기존 입고 이력과 유효한 고유 VI를 정책과 대조합니다.")
DETECTION = Agent("오류 탐지", "compare_benefits", "전체 상품 등록 상태와 예상 기간, 적용 범위를 비교합니다.")
RECOVERY = Agent("자동 복구", "apply_missing", "서버에서 자격과 횟수를 재확인한 단순 누락 건만 복구합니다.")


def build_graph(eligibility, detection, recovery, recheck):
    graph = StateGraph(State)
    graph.add_node("eligibility", ELIGIBILITY.bind(eligibility))
    graph.add_node("detection", DETECTION.bind(detection))
    graph.add_node("recovery", RECOVERY.bind(recovery))
    # A readback is mandatory and has its own 5s timeout. Never wait on an LLM here.
    graph.add_node("recheck", recheck)
    graph.add_edge(START, "eligibility")
    graph.add_conditional_edges("eligibility", lambda s: "detection" if s.status == "계속" else END)
    graph.add_conditional_edges("detection", lambda s: "recovery" if s.status == "복구 필요" else END)
    graph.add_edge("recovery", "recheck")
    graph.add_edge("recheck", END)
    return graph.compile()
