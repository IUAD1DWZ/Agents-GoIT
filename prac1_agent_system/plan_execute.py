from __future__ import annotations

import operator
import os
import sqlite3
from typing import Annotated, Literal, Optional, TypedDict

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import START, StateGraph
from pydantic import BaseModel, Field

from core.logger import TrajectoryLogger
from core.safety import SafetyGuard
from prac1_agent_system.react_agent import build_react_agent

load_dotenv()

MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")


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
    messages: Annotated[list, operator.add]
    plan: list[str]
    current_step: int
    results: list[str]
    completed: bool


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
    react_executor = build_react_agent(guard=SafetyGuard(max_steps=10, timeout_sec=120.0), logger=logger)

    def planner_node(state: PlanExecuteState) -> dict:
        query = state["messages"][0].content if state.get("messages") else ""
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
        """Окремий вузол ризикової дії під interrupt_before для HITL approve/reject."""
        logger.log("refund_executed", {"results_count": len(state["results"])})
        return {
            "completed": True,
            "results": [*state["results"], "HITL: process_refund затверджено (REF-ORD-12345)"],
        }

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
        query = str(state["messages"][0].content).lower()
        if any(word in query for word in ("повернен", "refund")):
            return "refund_node"
        return "__end__"

    conn = sqlite3.connect(db_path, check_same_thread=False)
    saver = SqliteSaver(conn)

    graph = StateGraph(PlanExecuteState)
    graph.add_node("planner", planner_node)
    graph.add_node("executor", executor_node)
    graph.add_node("replanner", replanner_node)
    graph.add_node("refund_node", refund_node)

    graph.add_edge(START, "planner")
    graph.add_edge("planner", "executor")
    graph.add_edge("executor", "replanner")
    graph.add_conditional_edges("replanner", route_after_replanner)
    graph.add_edge("refund_node", "__end__")

    interrupt_nodes = ["refund_node"] if interrupt_before_refund else []
    return graph.compile(checkpointer=saver, interrupt_before=interrupt_nodes)