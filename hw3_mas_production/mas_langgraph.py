from __future__ import annotations

import asyncio
import operator
import os
import sqlite3
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from guardrails import RateLimiter, input_guardrail, output_guardrail, tool_guardrail
from tools_legacy import RouteDecision, run_legacy_bonus_draft, run_legacy_metric, search_chroma_knowledge
from trajectory_logger import TrajectoryLogger

load_dotenv()

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "agent_state.db"
TRAJ_PATH = ROOT / "trajectory.json"
MAX_STEPS = 5

_LOGGER = TrajectoryLogger(output_path=TRAJ_PATH)
_RATE_LIMITER = RateLimiter(max_calls=30, window_sec=60)


class MASState(TypedDict):
    messages: Annotated[list[Any], operator.add]
    thread_id: str
    current_agent: str
    plan: list[str]
    current_step: int
    results: Annotated[list[str], operator.add]
    step_count: int
    trajectory: Annotated[list[dict[str, Any]], operator.add]
    completed: bool
    blocked: bool


def _rule_route(query: str) -> RouteDecision:
    low = query.lower()
    if any(k in low for k in ["премі", "бонус", "bonus", "виплат"]):
        return RouteDecision(action="compensation_agent", reasoning="Запит стосується компенсацій та премій.")
    if any(k in low for k in ["регламент", "правил", "політик", "faq", "звільнен"]):
        return RouteDecision(action="policy_rag_agent", reasoning="Довідковий запит за регламентом.")
    if any(k in low for k in ["headcount", "turnover", "плинн", "штат", "метрик", "rls"]):
        return RouteDecision(action="sql_metrics_agent", reasoning="Запит потребує RLS та HR-метрик.")
    return RouteDecision(action="policy_rag_agent", reasoning="Довідковий запит за регламентом.")


def supervisor_node(state: MASState) -> dict[str, Any]:
    tid = state.get("thread_id", "default")
    ok_rl, rl_msg = _RATE_LIMITER.check(tid)
    if not ok_rl:
        rec = _LOGGER.log("supervisor", "rate_limit", "", rl_msg, thread_id=tid)
        return {"blocked": True, "completed": True, "current_agent": "supervisor", "trajectory": [rec]}

    user_msg = state["messages"][-1].content if state.get("messages") else ""
    safe, sanitized = input_guardrail(user_msg)
    if not safe:
        rec = _LOGGER.log("supervisor", "input_guardrail", user_msg, sanitized, thread_id=tid)
        return {
            "blocked": True,
            "completed": True,
            "current_agent": "supervisor",
            "results": [sanitized],
            "messages": [AIMessage(content=sanitized)],
            "trajectory": [rec],
        }

    if state.get("step_count", 0) >= MAX_STEPS:
        msg = f"Досягнуто ліміт кроків ({MAX_STEPS})."
        rec = _LOGGER.log("supervisor", "max_steps", sanitized, msg, thread_id=tid)
        return {"completed": True, "current_agent": "supervisor", "trajectory": [rec]}

    decision = _rule_route(sanitized)
    rec = _LOGGER.log(
        "supervisor",
        "route",
        sanitized,
        f"-> {decision.action}: {decision.reasoning}",
        thread_id=tid,
    )
    return {
        "current_agent": decision.action,
        "step_count": state.get("step_count", 0) + 1,
        "trajectory": [rec],
    }


def sql_metrics_node(state: MASState) -> dict[str, Any]:
    tid = state.get("thread_id", "default")
    assert tool_guardrail("sql_metrics_agent", "get_headcount_metric")
    raw = run_legacy_metric("IT", role="hr_analyst")
    safe_out, _ = output_guardrail(raw)
    rec = _LOGGER.log(
        "sql_metrics_agent",
        "react_metrics",
        "get_headcount_metric(IT)",
        safe_out,
        thread_id=tid,
        tools=["check_rls_scope", "get_headcount_metric"],
    )
    return {
        "results": [safe_out],
        "messages": [AIMessage(content=safe_out)],
        "completed": True,
        "trajectory": [rec],
    }


def policy_rag_node(state: MASState) -> dict[str, Any]:
    tid = state.get("thread_id", "default")
    assert tool_guardrail("policy_rag_agent", "search_hr_policy")
    query = state["messages"][-1].content
    raw = search_chroma_knowledge(query, persist_dir=str(ROOT / "chroma_db"))
    safe_out, _ = output_guardrail(raw)
    rec = _LOGGER.log(
        "policy_rag_agent",
        "chroma_rag",
        query,
        safe_out,
        thread_id=tid,
        tools=["search_chroma_knowledge"],
    )
    return {
        "results": [safe_out],
        "messages": [AIMessage(content=safe_out)],
        "completed": True,
        "trajectory": [rec],
    }


def compensation_plan_execute_node(state: MASState) -> dict[str, Any]:
    """Plan-and-Execute підцикл для компенсацій (planner -> executor -> replanner)."""
    tid = state.get("thread_id", "default")
    assert tool_guardrail("compensation_agent", "draft_bonus_adjustment")
    plan = state.get("plan") or [
        "1. Перевірити регламент преміювання",
        "2. Сформувати чернетку для EMP-101 (PENDING_HUMAN_APPROVAL)",
    ]
    draft = run_legacy_bonus_draft("EMP-101", 15000.0, "Квартальне виконання KPI")
    safe_out, _ = output_guardrail(f"PLAN={plan} | DRAFT={draft}")
    rec = _LOGGER.log(
        "compensation_agent",
        "plan_and_execute",
        plan[-1],
        safe_out,
        thread_id=tid,
        tools=["draft_bonus_adjustment"],
    )
    return {
        "plan": plan,
        "current_step": len(plan),
        "results": [safe_out],
        "messages": [AIMessage(content=safe_out)],
        "completed": True,
        "trajectory": [rec],
    }


def route_supervisor(
    state: MASState,
) -> Literal["sql_metrics_agent", "policy_rag_agent", "compensation_agent", "__end__"]:
    if state.get("completed") or state.get("blocked"):
        return "__end__"
    return state.get("current_agent", "policy_rag_agent")  # type: ignore[return-value]


def build_mas(conn: sqlite3.Connection):
    saver = SqliteSaver(conn)
    g = StateGraph(MASState)
    g.add_node("supervisor", supervisor_node)
    g.add_node("sql_metrics_agent", sql_metrics_node)
    g.add_node("policy_rag_agent", policy_rag_node)
    g.add_node("compensation_agent", compensation_plan_execute_node)

    g.add_edge(START, "supervisor")
    g.add_conditional_edges("supervisor", route_supervisor)
    for node in ["sql_metrics_agent", "policy_rag_agent", "compensation_agent"]:
        g.add_edge(node, END)
    return g.compile(checkpointer=saver)


async def try_load_mcp_tools() -> list[str]:
    """Демонстрація підключення MCP-сервера через MultiServerMCPClient."""
    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        client = MultiServerMCPClient(
            {
                "hr_analytics": {
                    "command": "python",
                    "args": [str(ROOT / "mcp_server.py")],
                    "transport": "stdio",
                }
            }
        )
        tools = await client.get_tools()
        return [t.name for t in tools]
    except Exception as exc:
        return [f"fallback:{exc}"]


def run_demo() -> None:
    mcp_tools = asyncio.run(try_load_mcp_tools())
    print(f"MCP adapter tools: {mcp_tools}")

    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    app = build_mas(conn)

    queries = [
        ("demo-metrics", "Покажи headcount та RLS для IT"),
        ("demo-policy", "Які правила повернення та RLS у регламенті?"),
        ("demo-bonus", "Підготуй чернетку премії 15000 для EMP-101"),
    ]
    for tid, q in queries:
        cfg = {"configurable": {"thread_id": tid}}
        out = app.invoke(
            {
                "messages": [HumanMessage(content=q)],
                "thread_id": tid,
                "current_agent": "",
                "plan": [],
                "current_step": 0,
                "results": [],
                "step_count": 0,
                "trajectory": [],
                "completed": False,
                "blocked": False,
            },
            config=cfg,
        )
        print(f"[{tid}] agent={out['current_agent']} -> {out['results'][-1][:140]}")

    # Демонстрація persistence: відновлення стану з того самого thread_id
    snap = app.get_state({"configurable": {"thread_id": "demo-bonus"}})
    print(f"Persistence check (demo-bonus): completed={snap.values.get('completed')}, steps={len(snap.values.get('trajectory', []))}")

    _LOGGER.save()
    conn.close()
    print(f"Saved trajectory to {TRAJ_PATH}")


if __name__ == "__main__":
    run_demo()
