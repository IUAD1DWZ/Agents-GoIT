from __future__ import annotations

import operator
import os
import sqlite3
from typing import Annotated, Literal, Optional, TypedDict

from dotenv import load_dotenv
from langchain_core.messages import AIMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from core.tools import check_order_status, check_payment, process_refund
from knowledge import search_knowledge

load_dotenv()

MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
RISKY_TOOLS = {"process_refund"}


class Plan(BaseModel):
    """Структурований план виконання задачі."""
    goal: str = Field(description="Головна ціль запиту користувача")
    steps: list[str] = Field(description="Список із 2-5 конкретних виконуваних кроків")


class ReplanDecision(BaseModel):
    """Рішення replanner після виконання чергового кроку."""
    action: Literal["continue", "replan", "finish"] = Field(
        description="continue=виконати наступний крок, replan=оновити план, finish=завершити"
    )
    updated_steps: Optional[list[str]] = Field(
        default=None,
        description="Нові залишкові кроки (тільки якщо action='replan')",
    )
    reasoning: str = Field(description="Коротке обґрунтування рішення")


class PlanExecuteState(TypedDict):
    messages: Annotated[list, operator.add]
    plan: list[str]
    current_step: int
    results: list[str]
    completed: bool


def _extract_text(content) -> str:
    """Дістає чистий текст із відповіді LLM (підтримує str і list блоків Gemini)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(item.get("text", ""))
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(p for p in parts if p)
    return str(content or "")


llm = ChatGoogleGenerativeAI(model=MODEL_NAME)
planner_llm = llm.with_structured_output(Plan)
replanner_llm = llm.with_structured_output(ReplanDecision)

TOOLS = [check_order_status, check_payment, search_knowledge, process_refund]
TOOLS_BY_NAME = {t.name: t for t in TOOLS}
llm_with_tools = llm.bind_tools(TOOLS)


def planner_node(state: PlanExecuteState) -> dict:
    """Генерує початковий план виконання задачі."""
    user_msg = state["messages"][0].content if state.get("messages") else ""
    prompt = (
        f"Створи план для задачі клієнтської підтримки E-commerce: {user_msg}\n"
        "Доступні інструменти: check_order_status, check_payment, search_knowledge (база знань/правила), "
        "process_refund (ризикова дія — оформлення повернення).\n"
        "Розбий задачу на 2-5 конкретних послідовних кроків."
    )
    plan = planner_llm.invoke(prompt)
    return {
        "plan": plan.steps,
        "current_step": 0,
        "results": [],
        "completed": False,
        "messages": [AIMessage(content=f"Ціль: {plan.goal}\nПлан: {plan.steps}")],
    }


def executor_node(state: PlanExecuteState) -> dict:
    """Виконує один поточний крок плану (з HITL-перевіркою для ризикових tools)."""
    step_idx = state["current_step"]
    plan = state["plan"]

    if step_idx >= len(plan):
        return {"completed": True}

    current_step = plan[step_idx]
    response = llm_with_tools.invoke(
        f"Виконай лише цей крок плану: {current_step}\n"
        f"Вже отримані результати: {state['results']}\n"
        "Обирай search_knowledge для правил/політик і конкретні tools для замовлень/оплат/повернень."
    )

    step_outputs: list[str] = []
    if hasattr(response, "tool_calls") and response.tool_calls:
        for tc in response.tool_calls:
            tool_name = tc["name"]
            tool_args = dict(tc["args"])

            if tool_name in RISKY_TOOLS:
                approval = interrupt({
                    "action": tool_name,
                    "args": tool_args,
                    "message": (
                        f"Підтвердіть ризикову дію:\n"
                        f"Tool: {tool_name}\n"
                        f"Параметри: {tool_args}\n"
                        "Варіанти resume: {'approved': True} | "
                        "{'approved': False, 'reason': '...'} | "
                        "{'approved': True, 'edited_args': {...}}"
                    ),
                })

                if isinstance(approval, dict) and approval.get("approved"):
                    final_args = approval.get("edited_args") or tool_args
                    tool_result = TOOLS_BY_NAME[tool_name].invoke(final_args)
                    step_outputs.append(f"{tool_name}({final_args}): {tool_result}")
                else:
                    reason = approval.get("reason", "без причини") if isinstance(approval, dict) else "відхилено"
                    step_outputs.append(f"{tool_name}: ВІДХИЛЕНО оператором ({reason})")
            else:
                tool_fn = TOOLS_BY_NAME.get(tool_name)
                if tool_fn:
                    tool_result = tool_fn.invoke(tool_args)
                    step_outputs.append(f"{tool_name}: {tool_result}")

    clean_text = _extract_text(response.content)
    result_text = " | ".join(step_outputs) if step_outputs else (clean_text or "Крок виконано без tool call.")
    return {
        "current_step": step_idx + 1,
        "results": [*state["results"], f"Крок {step_idx + 1}: {result_text}"],
        "messages": [AIMessage(content=f"Виконано крок {step_idx + 1}: {result_text}")],
    }


def replanner_node(state: PlanExecuteState) -> dict:
    """Оцінює прогрес і вирішує: continue, replan або finish."""
    plan = state["plan"]
    step_idx = state["current_step"]
    results = state["results"]

    if step_idx >= len(plan):
        return {"completed": True}

    remaining = plan[step_idx:]
    prompt = (
        f"Оціни прогрес виконання плану:\n"
        f"План: {plan}\n"
        f"Виконано кроків: {step_idx}/{len(plan)}\n"
        f"Результати: {results}\n"
        f"Залишилось: {remaining}\n"
        "Поверни decision: continue (якщо залишкові кроки актуальні), "
        "replan (якщо потрібно змінити план) або finish (якщо відповідь уже повна)."
    )
    decision = replanner_llm.invoke(prompt)

    if decision.action == "finish":
        return {
            "completed": True,
            "messages": [AIMessage(content=f"Завершено: {decision.reasoning}")],
        }
    if decision.action == "replan" and decision.updated_steps:
        return {
            "plan": decision.updated_steps,
            "current_step": 0,
            "messages": [AIMessage(content=f"Перепланування: {decision.updated_steps}")],
        }
    return {}


def should_end(state: PlanExecuteState) -> Literal["executor", "__end__"]:
    return "__end__" if state.get("completed") else "executor"


def build_app(db_path: str = "agent_state.db"):
    """Збирає граф з SqliteSaver у файлі (persistence між запусками)."""
    conn = sqlite3.connect(db_path, check_same_thread=False)
    saver = SqliteSaver(conn)

    graph = StateGraph(PlanExecuteState)
    graph.add_node("planner", planner_node)
    graph.add_node("executor", executor_node)
    graph.add_node("replanner", replanner_node)

    graph.add_edge(START, "planner")
    graph.add_edge("planner", "executor")
    graph.add_edge("executor", "replanner")
    graph.add_conditional_edges("replanner", should_end)

    return graph.compile(checkpointer=saver)