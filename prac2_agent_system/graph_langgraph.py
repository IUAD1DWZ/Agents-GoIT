from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Any, Literal, TypedDict

from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import create_react_agent
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from guardrails import check_input_injection, redact_pii, validate_tool_call
from tracing import configure_tracing, save_trace_sample

load_dotenv()


class SupervisorDecision(BaseModel):
    route: Literal["policy_rag_agent", "sql_metrics_agent", "compensation_agent"]
    department: str = Field(description="Департамент із запиту: IT, HR, Retail або unknown")


class HRState(TypedDict, total=False):
    query: str
    route: str
    role: str
    department: str
    employee_id: str
    amount_uah: float
    reason: str
    trace: list[dict[str, Any]]
    result: str
    blocked: bool


def _llm() -> ChatGoogleGenerativeAI:
    if not os.getenv("GOOGLE_API_KEY"):
        raise RuntimeError("Для LangGraph MAS потрібен GOOGLE_API_KEY.")
    return ChatGoogleGenerativeAI(
        model=os.getenv("GOOGLE_MODEL", "gemini-3.5-flash-lite"),
    )


def _mcp_tools():
    server = Path(__file__).resolve().parent / "mcp_server.py"
    client = MultiServerMCPClient({
        "hr": {
            "transport": "stdio",
            "command": sys.executable,
            "args": [str(server)],
        }
    })
    return asyncio.run(client.get_tools())


async def _invoke_agent_async(state: HRState, agent_name: str, allowed_tools: set[str]) -> dict[str, Any]:
    client = MultiServerMCPClient({
        "hr": {
            "transport": "stdio",
            "command": sys.executable,
            "args": [str(Path(__file__).resolve().parent / "mcp_server.py")],
        }
    })
    tools = [tool for tool in await client.get_tools() if tool.name in allowed_tools]
    model = _llm()
    agent = create_react_agent(model, tools)
    if agent_name == "sql_metrics_agent":
        prompt = (
            f"Запит: {state['query']}\nРоль: {state.get('role', 'hr_analyst')}\n"
            f"Департамент: {state.get('department', 'unknown')}. "
            "Спочатку перевір RLS, потім отримай метрики для конкретного департаменту."
        )
    elif agent_name == "policy_rag_agent":
        prompt = f"Знайди актуальний HR-регламент для запиту: {state['query']}"
    else:
        prompt = (
            f"Створи чернетку премії: employee_id={state['employee_id']}, "
            f"amount_uah={state['amount_uah']}, reason={state['reason']}"
        )
    response = await agent.ainvoke({"messages": [("user", prompt)]})
    content = response["messages"][-1].content
    return {"result": redact_pii(str(content))}


def _invoke_agent(state: HRState, agent_name: str, allowed_tools: set[str]) -> dict[str, Any]:
    return asyncio.run(_invoke_agent_async(state, agent_name, allowed_tools))


def supervisor_node(state: HRState) -> dict[str, Any]:
    ok, reason = check_input_injection(state["query"])
    trace = list(state.get("trace", []))
    if not ok:
        trace.append({"node": "hr_supervisor", "blocked": reason})
        return {"blocked": True, "route": END, "result": f"Заблоковано: {reason}", "trace": trace}

    prompt = (
        "Вибери агент і департамент. Маршрути: compensation_agent для премії/бонусу, "
        "sql_metrics_agent для headcount/turnover/плинності/метрик, policy_rag_agent для регламентів. "
        "Департамент має бути лише IT, HR, Retail або unknown. Запит користувача: "
        + state["query"]
    )
    decision = _llm().with_structured_output(SupervisorDecision).invoke(prompt)
    trace.append({"node": "hr_supervisor", "llm_route": decision.route, "department": decision.department})
    return {"blocked": False, "route": decision.route, "department": decision.department, "trace": trace}


def policy_rag_node(state: HRState) -> dict[str, Any]:
    out = _invoke_agent(state, "policy_rag_agent", {"search_hr_policy"})
    trace = list(state.get("trace", [])) + [{"node": "policy_rag_agent", "tool_calls": "search_hr_policy"}]
    return {**out, "trace": trace}


def sql_metrics_node(state: HRState) -> dict[str, Any]:
    out = _invoke_agent(state, "sql_metrics_agent", {"get_headcount_metric", "check_rls_scope"})
    trace = list(state.get("trace", [])) + [{"node": "sql_metrics_agent", "department": state.get("department")}]
    return {**out, "trace": trace}


def compensation_node(state: HRState) -> dict[str, Any]:
    args = {
        "employee_id": state["employee_id"],
        "amount_uah": state["amount_uah"],
        "reason": state["reason"],
    }
    ok, msg = validate_tool_call("compensation_agent", "draft_bonus_adjustment", args)
    if not ok:
        return {"result": msg}

    decision = interrupt({
        "action": "bonus_approval",
        "employee_id": args["employee_id"],
        "amount_uah": args["amount_uah"],
        "reason": args["reason"],
        "options": ["approve", "reject", "edit"],
    })
    if not isinstance(decision, dict):
        return {"result": "HITL пауза: очікується рішення."}
    action = decision.get("action")
    if action == "reject":
        return {"result": "HITL: зміна премії відхилена користувачем.", "trace": list(state.get("trace", [])) + [{"node": "compensation_agent", "hitl": "reject"}]}
    if action == "edit":
        args.update(decision.get("edited", {}))

    ok, msg = validate_tool_call("compensation_agent", "draft_bonus_adjustment", args)
    if not ok:
        return {"result": msg}
    out = _invoke_agent({**state, **args}, "compensation_agent", {"draft_bonus_adjustment"})
    trace = list(state.get("trace", [])) + [{"node": "compensation_agent", "hitl": action, **args}]
    return {**out, "trace": trace}


def route_from_supervisor(state: HRState) -> str:
    return END if state.get("blocked") else state["route"]


def build_hr_graph():
    graph = StateGraph(HRState)
    graph.add_node("hr_supervisor", supervisor_node)
    graph.add_node("policy_rag_agent", policy_rag_node)
    graph.add_node("sql_metrics_agent", sql_metrics_node)
    graph.add_node("compensation_agent", compensation_node)
    graph.add_edge(START, "hr_supervisor")
    graph.add_conditional_edges("hr_supervisor", route_from_supervisor)
    for name in ("policy_rag_agent", "sql_metrics_agent", "compensation_agent"):
        graph.add_edge(name, END)
    return graph.compile(checkpointer=MemorySaver())


def run_langgraph_mas(
    query: str,
    approve_hitl: bool = False,
    reject_hitl: bool = False,
    employee_id: str = "EMP-101",
    amount_uah: float = 15000.0,
    reason: str = "Квартальне виконання KPI",
) -> dict[str, Any]:
    info = configure_tracing()
    app = build_hr_graph()
    cfg = {"configurable": {"thread_id": f"hr-prac2-{employee_id}"}}
    state: HRState = {
        "query": query,
        "route": "",
        "role": "hr_analyst",
        "department": "unknown",
        "employee_id": employee_id,
        "amount_uah": amount_uah,
        "reason": reason,
        "trace": [{"tracing": info}],
        "result": "",
        "blocked": False,
    }
    out = app.invoke(state, config=cfg)
    snapshot = app.get_state(cfg)
    if snapshot.next:
        if reject_hitl:
            out = app.invoke(Command(resume={"action": "reject"}), config=cfg)
        elif approve_hitl:
            out = app.invoke(Command(resume={"action": "approve"}), config=cfg)
        else:
            out = {**out, "result": "HITL пауза: очікується рішення approve/reject.", "hitl_payload": snapshot.tasks[0].interrupts[0].value}
    save_trace_sample(out.get("trace", []) + [{"langsmith": info}], "artifacts/langgraph_trace_sample.json")
    print(out.get("result", ""))
    return out
