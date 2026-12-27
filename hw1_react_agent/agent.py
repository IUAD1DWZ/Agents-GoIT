# agent.py
"""
ReAct-агент у LangGraph з циклом LLM -> tools -> LLM,
захисними механізмами (max_steps, timeout, LoopDetector),
логуванням траєкторії та structured output.
"""

from __future__ import annotations

import operator
import os
import time
from typing import Annotated, Any, Dict, List, Literal, Optional, TypedDict

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode
from pydantic import BaseModel, Field

from core.logger import TrajectoryLogger
from core.safety import MAX_STEPS, TIMEOUT_SECONDS, LoopDetector, is_timeout
from core.tools import TOOLS

load_dotenv()

# ── Structured output для фінальної відповіді ─────────────────────


class AgentResponse(BaseModel):
    answer: str = Field(
        description="Зрозуміла фінальна відповідь користувачу українською мовою"
    )
    confidence: float = Field(
        ge=0.0, le=1.0, description="Впевненість у відповіді від 0 до 1"
    )
    sources: List[str] = Field(
        default_factory=list,
        description="Список використаних інструментів або джерел",
    )


# ── Стан графа ────────────────────────────────────────────────────


class AgentState(TypedDict):
    messages: Annotated[List[BaseMessage], operator.add]
    step_count: int
    start_time: float
    loop_detected: bool
    final_response: Optional[Dict[str, Any]]


# ── Ініціалізація LLM ─────────────────────────────────────────────

MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
llm = ChatGoogleGenerativeAI(model=MODEL_NAME)
llm_with_tools = llm.bind_tools(TOOLS)
structured_llm = llm.with_structured_output(AgentResponse)

raw_tool_node = ToolNode(TOOLS)


def build_agent(
    logger: Optional[TrajectoryLogger] = None,
    max_steps: int = MAX_STEPS,
    timeout_seconds: float = TIMEOUT_SECONDS,
    max_repeats: int = 3,
):
    """Збирає скомпільований LangGraph з налаштовуваними лімітами."""
    detector = LoopDetector(max_repeats=max_repeats)

    def agent_node(state: AgentState) -> Dict[str, Any]:
        step = state.get("step_count", 0)
        start_time = state.get("start_time", time.monotonic())
        last_input = state["messages"][-1].content if state.get("messages") else ""

        if step >= max_steps:
            msg = f"Досягнуто ліміт кроків ({max_steps}). Повертаю часткову відповідь."
            if logger:
                logger.log_step(step + 1, "agent", last_input, msg)
            return {"messages": [AIMessage(content=msg)], "step_count": step}

        if is_timeout(start_time, timeout_seconds):
            msg = f"Перевищено тайм-аут ({timeout_seconds} сек). Зупиняю виконання."
            if logger:
                logger.log_step(step + 1, "agent", last_input, msg)
            return {"messages": [AIMessage(content=msg)], "step_count": step}

        response = llm_with_tools.invoke(state["messages"])
        tool_calls = getattr(response, "tool_calls", []) or []
        tool_names = [tc.get("name", "unknown") for tc in tool_calls]

        if logger:
            logger.log_step(
                step_number=step + 1,
                node_name="agent",
                input_data=last_input,
                output_data=response.content or f"tool_calls={tool_names}",
                tool_calls=tool_names,
            )

        return {"messages": [response], "step_count": step + 1}

    def tools_node(state: AgentState) -> Dict[str, Any]:
        last_msg = state["messages"][-1]
        tool_calls = getattr(last_msg, "tool_calls", []) or []

        # Перевірка на зациклення перед виконанням tools
        for tc in tool_calls:
            tool_name = tc.get("name", "")
            tool_args = tc.get("args", {}) or {}
            if detector.check(tool_name, tool_args):
                msg = f"Виявлено зациклення на інструменті '{tool_name}'. Зупиняю виконання."
                if logger:
                    logger.log_step(
                        state["step_count"], "tools", tc, msg, [tool_name]
                    )
                return {
                    "messages": [AIMessage(content=msg)],
                    "loop_detected": True,
                }

        result = raw_tool_node.invoke(state)
        if logger:
            out_preview = "; ".join(
                str(m.content)
                for m in result.get("messages", [])
                if isinstance(m, ToolMessage)
            )
            logger.log_step(
                step_number=state["step_count"],
                node_name="tools",
                input_data=tool_calls,
                output_data=out_preview,
                tool_calls=[tc.get("name", "") for tc in tool_calls],
            )
        return result

    def formatter_node(state: AgentState) -> Dict[str, Any]:
        last_content = state["messages"][-1].content if state.get("messages") else ""
        used_tools: List[str] = []
        for msg in state.get("messages", []):
            for tc in getattr(msg, "tool_calls", []) or []:
                name = tc.get("name")
                if name and name not in used_tools:
                    used_tools.append(name)

        try:
            structured = structured_llm.invoke(
                f"Сформуй структуровану відповідь на основі цього тексту:\n\n{last_content}\n\n"
                f"Використані інструменти: {used_tools}"
            )
            payload = structured.model_dump()
        except Exception:
            payload = {
                "answer": str(last_content),
                "confidence": 0.7,
                "sources": used_tools,
            }

        if logger:
            logger.log_step(
                step_number=state["step_count"],
                node_name="formatter",
                input_data=last_content,
                output_data=payload,
                tool_calls=used_tools,
            )
        return {"final_response": payload}

    def should_continue(state: AgentState) -> Literal["tools", "formatter"]:
        last_msg = state["messages"][-1]
        if getattr(last_msg, "tool_calls", None):
            return "tools"
        return "formatter"

    def after_tools(state: AgentState) -> Literal["agent", "formatter"]:
        if state.get("loop_detected"):
            return "formatter"
        return "agent"

    graph = StateGraph(AgentState)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", tools_node)
    graph.add_node("formatter", formatter_node)

    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", should_continue)
    graph.add_conditional_edges("tools", after_tools)
    graph.add_edge("formatter", END)

    return graph.compile()