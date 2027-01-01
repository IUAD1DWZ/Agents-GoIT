from __future__ import annotations

import json
import uuid
from typing import Any, Literal, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from mcp_server import draft_bonus_adjustment

RISKY_TOOLS = {"draft_bonus_adjustment"}


class HITLState(TypedDict):
    employee_id: str
    amount_uah: float
    reason: str
    decision: str
    output: str


def approval_and_execute_node(state: HITLState) -> dict[str, Any]:
    """Перехоплює ризиковий MCP-tool через interrupt() і чекає approve / reject / edit."""
    payload = {
        "message": "Підтвердити формування чернетки премії",
        "tool": "draft_bonus_adjustment",
        "args": {
            "employee_id": state["employee_id"],
            "amount_uah": state["amount_uah"],
            "reason": state["reason"],
        },
    }
    resume_data: dict[str, Any] = interrupt(payload)
    action: Literal["approve", "reject", "edit"] = resume_data.get("action", "reject")

    if action == "reject":
        reason = resume_data.get("reason", "Відхилено людиною")
        return {
            "decision": "rejected",
            "output": json.dumps({"status": "rejected", "reason": reason}, ensure_ascii=False),
        }

    emp_id = state["employee_id"]
    amount = state["amount_uah"]
    reason = state["reason"]
    if action == "edit":
        edited = resume_data.get("args", {})
        emp_id = edited.get("employee_id", emp_id)
        amount = float(edited.get("amount_uah", amount))
        reason = edited.get("reason", reason)

    raw = draft_bonus_adjustment(emp_id, amount, reason)
    return {"decision": action, "output": raw}


def build_hitl_graph():
    g = StateGraph(HITLState)
    g.add_node("approval_gate", approval_and_execute_node)
    g.add_edge(START, "approval_gate")
    g.add_edge("approval_gate", END)
    return g.compile(checkpointer=MemorySaver())


def run_hitl_demo() -> dict[str, Any]:
    app = build_hitl_graph()
    base_input: HITLState = {
        "employee_id": "EMP-101",
        "amount_uah": 15000.0,
        "reason": "Квартальне виконання KPI",
        "decision": "",
        "output": "",
    }
    results: dict[str, Any] = {}

    for scenario, resume_payload in [
        ("approve", {"action": "approve"}),
        ("reject", {"action": "reject", "reason": "Поза бюджетом кварталу"}),
        ("edit", {"action": "edit", "args": {"amount_uah": 12000.0, "reason": "Скориговано HRD"}}),
    ]:
        cfg = {"configurable": {"thread_id": f"hitl-{scenario}-{uuid.uuid4().hex[:6]}"}}
        app.invoke(base_input, config=cfg)  # пауза на interrupt()
        resumed = app.invoke(Command(resume=resume_payload), config=cfg)
        results[scenario] = resumed["output"]
        print(f"[{scenario}] -> {resumed['output']}")

    return results


if __name__ == "__main__":
    run_hitl_demo()
