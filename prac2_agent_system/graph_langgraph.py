from __future__ import annotations

import json
from typing import Any, Literal, TypedDict
from dotenv import load_dotenv
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from guardrails import check_input_injection, redact_pii, validate_tool_call
from mcp_server import check_rls_scope, draft_bonus_adjustment, get_headcount_metric, search_hr_policy
from tracing import configure_tracing, save_trace_sample

load_dotenv()

class HRState(TypedDict):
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

def supervisor_node(state: HRState) -> dict[str, Any]:
    ok, reason = check_input_injection(state["query"])
    trace = list(state.get("trace", []))
    if not ok:
        trace.append({"node": "hr_supervisor", "blocked": reason})
        return {"blocked": True, "route": END, "result": f"Заблоковано: {reason}", "trace": trace}
    low = state["query"].lower()
    route = "compensation_agent" if any(k in low for k in ["премі", "бонус", "bonus"]) else (
        "sql_metrics_agent" if any(k in low for k in ["headcount", "turnover", "плинн", "штат"]) else "policy_rag_agent"
    )
    trace.append({"node": "hr_supervisor", "route": route})
    return {"blocked": False, "route": route, "trace": trace}

def policy_rag_node(state: HRState) -> dict[str, Any]:
    raw = search_hr_policy(state["query"])
    trace = list(state["trace"]) + [{"node": "policy_rag_agent", "raw": raw}]
    return {"result": redact_pii(raw), "trace": trace}

def sql_metrics_node(state: HRState) -> dict[str, Any]:
    dept = state.get("department") or "IT"
    role = state.get("role") or "hr_analyst"
    rls = json.loads(check_rls_scope(role))
    if dept not in rls.get("data", {}).get("allowed_departments", []):
        return {"result": f"RLS заборонив '{dept}' для '{role}'."}
    raw = get_headcount_metric(dept)
    trace = list(state["trace"]) + [{"node": "sql_metrics_agent", "raw": raw}]
    return {"result": redact_pii(raw), "trace": trace}

def compensation_node(state: HRState) -> dict[str, Any]:
    args = {"employee_id": state.get("employee_id", "EMP-101"), "amount_uah": state.get("amount_uah", 15000.0), "reason": state.get("reason", "KPI")}
    ok, msg = validate_tool_call("compensation_agent", "draft_bonus_adjustment", args)
    if not ok:
        return {"result": msg}
    raw = draft_bonus_adjustment(**args)
    trace = list(state["trace"]) + [{"node": "compensation_agent", "raw": raw}]
    return {"result": redact_pii(raw), "trace": trace}

def route_from_supervisor(state: HRState) -> Literal["policy_rag_agent", "sql_metrics_agent", "compensation_agent", "__end__"]:
    return END if state.get("blocked") else state["route"]  # type: ignore[return-value]

def build_hr_graph():
    g = StateGraph(HRState)
    for name, fn in [("hr_supervisor", supervisor_node), ("policy_rag_agent", policy_rag_node), ("sql_metrics_agent", sql_metrics_node), ("compensation_agent", compensation_node)]:
        g.add_node(name, fn)
    g.add_edge(START, "hr_supervisor")
    g.add_conditional_edges("hr_supervisor", route_from_supervisor)
    for name in ["policy_rag_agent", "sql_metrics_agent", "compensation_agent"]:
        g.add_edge(name, END)
    return g.compile(checkpointer=MemorySaver(), interrupt_before=["compensation_agent"])

def run_langgraph_mas(
    query: str,
    approve_hitl: bool = False,
    employee_id: str = "EMP-101",
    amount_uah: float = 15000.0,
    reason: str = "Квартальне виконання KPI",
) -> dict[str, Any]:
    info = configure_tracing()
    app = build_hr_graph()
    cfg = {"configurable": {"thread_id": "hr-prac2-demo"}}
    state: HRState = {"query": query, "route": "", "role": "hr_analyst", "department": "IT", "employee_id": "EMP-101", "amount_uah": 15000.0, "reason": "Квартальне виконання KPI", "trace": [{"tracing": info}], "result": "", "blocked": False}
    out = app.invoke(state, config=cfg)
    snap = app.get_state(cfg)
    if snap.next and "compensation_agent" in snap.next:
        out = app.invoke(None, config=cfg) if approve_hitl else {**out, "result": "HITL пауза: очікується підтвердження."}
    save_trace_sample(out.get("trace", []))
    print(out.get("result", ""))
    return out
