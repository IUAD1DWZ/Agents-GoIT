from __future__ import annotations

import os
import sqlite3
from typing import Annotated, Literal, Optional, TypedDict

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage, BaseMessage
from langgraph.graph.message import add_messages
from langgraph.types import Command, interrupt
from langchain_google_genai import ChatGoogleGenerativeAI
from importlib import import_module

SqliteSaver = getattr(import_module("langgraph.checkpoint.sqlite"), "SqliteSaver")
from langgraph.graph import START, StateGraph
from pydantic import BaseModel, Field

from core.logger import TrajectoryLogger
from core.safety import SafetyGuard
try:
    from .react_agent import build_react_agent
except ImportError:
    from react_agent import build_react_agent

from core.tools import process_refund

load_dotenv()

MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")


class Plan(BaseModel):
    """Структурований план виконання задачі."""

    goal: str = Field(description="Головна ціль запиту")
    steps: list[str] = Field(min_length=1, max_length=5, description="Кроки виконання")


class ReplanDecision(BaseModel):
    """Рішення replanner після виконання чергового кроку."""

    action: Literal["continue", "replan", "finish"]
    updated_steps: Optional[list[str]] = None
    reasoning: str


class PlanExecuteState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    plan: list[str]
    current_step: int
    results: list[str]
    completed: bool
    refund_order_id: str
    refund_amount: float
    refund_reason: str


def build_plan_execute_app(
    db_path: str = "agent_state.db",
    interrupt_before_refund: bool = True,
    logger: TrajectoryLogger | None = None,
):
    """Будує Plan-and-Execute граф з вкладеним ReAct-executor, SqliteSaver та interrupt_before."""
    logger = logger or TrajectoryLogger("trajectory.json")
    llm = ChatGoogleGenerativeAI(model=MODEL_NAME)
    planner_llm = llm.with_structured_output(Plan)
    replanner_llm = llm.with_structured_output(ReplanDecision)
    react_executor_factory = lambda step_guard: build_react_agent(guard=step_guard, logger=logger)

    def planner_node(state: PlanExecuteState) -> dict:
        query = next((m.content for m in reversed(state.get("messages", [])) if isinstance(m, HumanMessage)), "")
        plan = planner_llm.invoke(
            f"Склади план з 2-4 кроків для задачі підтримки E-commerce: {query}"
        )
        logger.log("plan", {"goal": plan.goal, "steps": plan.steps})
        return {
            "plan": plan.steps,
            "current_step": 0,
            "results": [],
            "completed": False,
            "messages": [AIMessage(content=f"План: {plan.steps}")],
        }

    def executor_node(state: PlanExecuteState) -> dict:
        idx = state["current_step"]
        plan = state["plan"]
        if idx >= len(plan):
            return {"completed": True}
        step = plan[idx]
        step_guard = SafetyGuard(max_steps=10, timeout_sec=120.0)
        react_executor = react_executor_factory(step_guard)
        sub_res = react_executor.invoke(
            {
                "messages": [HumanMessage(content=f"Виконай крок: {step}. Контекст: {state['results']}")],
                "final_answer": "",
            }
        )
        answer = sub_res.get("final_answer", "")
        logger.log("executor_step", {"step_index": idx, "step": step, "answer": answer})
        return {
            "current_step": idx + 1,
            "results": [*state["results"], f"Крок {idx + 1}: {answer}"],
            "messages": [AIMessage(content=answer)],
        }

    def refund_node(state: PlanExecuteState) -> dict:
        """Викликає refund тільки після явного HITL-рішення."""
        payload = interrupt({
            "action": "refund_approval",
            "order_id": state["refund_order_id"],
            "amount": state["refund_amount"],
            "reason": state["refund_reason"],
            "options": ["approve", "reject"],
        })
        if not isinstance(payload, dict):
            return {"completed": True, "results": [*state["results"], "HITL: очікується рішення"]}
        if payload.get("action") == "reject":
            logger.log("refund_rejected", {"order_id": state["refund_order_id"]})
            return {"completed": True, "results": [*state["results"], "HITL: refund відхилено"]}

        result = process_refund.invoke({
            "order_id": state["refund_order_id"],
            "amount": state["refund_amount"],
            "reason": state["refund_reason"],
        })
        logger.log("refund_executed", {
            "order_id": state["refund_order_id"],
            "amount": state["refund_amount"],
            "reason": state["refund_reason"],
            "result": result,
        })
        return {"completed": True, "results": [*state["results"], f"HITL approve: {result}"]}

    def replanner_node(state: PlanExecuteState) -> dict:
        if state["current_step"] >= len(state["plan"]):
            return {"completed": True}
        decision = replanner_llm.invoke(
            f"План: {state['plan']}, виконано: {state['current_step']}, результати: {state['results']}. "
            "Обери continue, replan або finish."
        )
        logger.log("replan", decision.model_dump())
        if decision.action == "finish":
            return {"completed": True}
        if decision.action == "replan" and decision.updated_steps:
            return {"plan": decision.updated_steps, "current_step": 0}
        return {}

    def route_after_replanner(state: PlanExecuteState) -> Literal["executor", "refund_node", "__end__"]:
        if not state.get("completed"):
            return "executor"
        query = str(next((m.content for m in reversed(state.get("messages", [])) if isinstance(m, HumanMessage)), "")).lower()
        if any(word in query for word in ("поверн", "refund", "відшкоду")):
            return "refund_node"
        return "__end__"

    conn = sqlite3.connect(db_path, check_same_thread=False)
    saver = SqliteSaver(conn)

    graph = StateGraph(PlanExecuteState)
    graph.add_node("planner", planner_node)
    graph.add_node("executor", executor_node)
    graph.add_node("replanner", replanner_node)
    graph.add_node("refund_node", refund_node)

    def route_after_planner(state: PlanExecuteState) -> Literal["executor", "refund_node"]:
        query = str(next((m.content for m in reversed(state.get("messages", [])) if isinstance(m, HumanMessage)), "")).lower()
        if any(word in query for word in ("поверн", "refund", "відшкоду")):
            return "refund_node"
        return "executor"

    graph.add_edge(START, "planner")
    graph.add_conditional_edges("planner", route_after_planner)
    graph.add_edge("executor", "replanner")
    graph.add_conditional_edges("replanner", route_after_replanner)
    graph.add_edge("refund_node", "__end__")

    interrupt_nodes = ["refund_node"] if interrupt_before_refund else []
    return graph.compile(checkpointer=saver, interrupt_before=interrupt_nodes)


def run_plan_execute_query(
    query: str,
    thread_id: str = "prac1-demo",
    approve: bool = False,
    reject: bool = False,
    order_id: str = "ORD-12345",
    amount: float = 1500.0,
    reason: str = "Затримка доставки понад 2 робочі дні",
    db_path: str = "agent_state.db",
) -> dict:
    logger = TrajectoryLogger("trajectory.json")
    app = build_plan_execute_app(db_path=db_path, interrupt_before_refund=True, logger=logger)
    config = {"configurable": {"thread_id": thread_id}}
    state: PlanExecuteState = {
        "messages": [HumanMessage(content=query)],
        "plan": [],
        "current_step": 0,
        "results": [],
        "completed": False,
        "refund_order_id": order_id,
        "refund_amount": amount,
        "refund_reason": reason,
    }
    out = app.invoke(state, config=config)
    snapshot = app.get_state(config)

    if snapshot.next:
        if reject:
            out = app.invoke(Command(resume={"action": "reject"}), config=config)
        elif approve:
            out = app.invoke(Command(resume={"action": "approve"}), config=config)
        else:
            interrupts = snapshot.tasks[0].interrupts if snapshot.tasks else []
            payload = interrupts[0].value if interrupts else None
            out = {**out, "hitl_payload": payload, "result": "HITL пауза: очікується approve/reject"}

    final_snapshot = app.get_state(config)
    snapshot_values = dict(final_snapshot.values)
    snapshot_values["messages"] = [
        {"type": getattr(message, "type", message.__class__.__name__), "content": getattr(message, "content", str(message))}
        for message in snapshot_values.get("messages", [])
    ]
    out["state_snapshot"] = {"next": list(final_snapshot.next), "values": snapshot_values}

    def json_safe(value):
        if hasattr(value, "model_dump"):
            return value.model_dump()
        if hasattr(value, "content"):
            return {"type": getattr(value, "type", value.__class__.__name__), "content": getattr(value, "content", str(value))}
        if isinstance(value, dict):
            return {key: json_safe(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [json_safe(item) for item in value]
        return value

    logger.log("plan_execute_final", json_safe(out))
    logger.save()
    return out


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--query", required=True)
    parser.add_argument("--approve-hitl", action="store_true")
    parser.add_argument("--reject-hitl", action="store_true")
    parser.add_argument("--order-id", default="ORD-12345")
    parser.add_argument("--amount", type=float, default=1500.0)
    parser.add_argument("--reason", default="Затримка доставки понад 2 робочі дні")
    parser.add_argument("--thread-id", default="prac1-demo")
    args = parser.parse_args()

    result = run_plan_execute_query(
        args.query,
        thread_id=args.thread_id,
        approve=args.approve_hitl,
        reject=args.reject_hitl,
        order_id=args.order_id,
        amount=args.amount,
        reason=args.reason,
    )
    result_text = result.get("result")
    results = result.get("results", [])
    if not result_text and results:
        result_text = str(results[-1])
    if not result_text:
        messages = result.get("messages", [])
        result_text = getattr(messages[-1], "content", str(result)) if messages else str(result)
    print(result_text)


def run_checkpointer_demo(thread_id: str = "prac1-second-request") -> dict:
    logger = TrajectoryLogger("trajectory.json")
    app = build_plan_execute_app(db_path="agent_state.db", interrupt_before_refund=False, logger=logger)
    config = {"configurable": {"thread_id": thread_id}}

    first = app.invoke({
        "messages": [HumanMessage(content="Перевір статус ORD-12345")],
        "plan": [], "current_step": 0, "results": [], "completed": False,
        "refund_order_id": "ORD-12345", "refund_amount": 1500.0,
        "refund_reason": "Перевірка замовлення",
    }, config=config)
    second = app.invoke({
        "messages": [HumanMessage(content="Тепер перевір статус оплати PAY-12345")],
        "plan": [], "current_step": 0, "results": [], "completed": False,
        "refund_order_id": "ORD-12345", "refund_amount": 1500.0,
        "refund_reason": "Перевірка оплати",
    }, config=config)
    snapshot = app.get_state(config)

    return {
        "thread_id": thread_id,
        "first": first,
        "second": second,
        "snapshot": {"next": list(snapshot.next), "values": snapshot.values},
    }