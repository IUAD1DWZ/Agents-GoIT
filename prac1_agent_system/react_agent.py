from __future__ import annotations

import json
import os
from typing import Annotated, Any, Literal, TypedDict

from dotenv import load_dotenv
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph.message import add_messages
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.graph import END, START, StateGraph

from core.logger import TrajectoryLogger
from core.safety import SafetyGuard
from core.tools import check_order_status, check_payment, create_support_ticket
try:
    from .knowledge import search_knowledge
except ImportError:
    from knowledge import search_knowledge

load_dotenv()

MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
SYSTEM_PROMPT = (
    "Ти агент клієнтської підтримки E-commerce. "
    "Для правил і політик використовуй search_knowledge. "
    "Для перевірки конкретних замовлень/оплат використовуй check_order_status та check_payment. "
    "Не викликай process_refund без явної потреби."
)

TOOLS = [check_order_status, check_payment, search_knowledge, create_support_ticket]
TOOLS_BY_NAME = {t.name: t for t in TOOLS}


class ReActState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    final_answer: str


def _extract_text(content: Any) -> str:
    """Нормалізує текстовий вміст відповіді Gemini."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            item.get("text", "")
            for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        ]
        return "\n".join(p for p in parts if p)
    return str(content or "")


def build_react_agent(guard: SafetyGuard | None = None, logger: TrajectoryLogger | None = None):
    """Будує ReAct-граф у LangGraph із захисними механізмами та JSON-логуванням."""
    guard = guard or SafetyGuard(max_steps=10, timeout_sec=120.0)
    logger = logger or TrajectoryLogger("trajectory.json")
    llm = ChatGoogleGenerativeAI(model=MODEL_NAME).bind_tools(TOOLS)

    def llm_node(state: ReActState) -> dict[str, Any]:
        guard.record_step()
        msgs = state["messages"]
        if not msgs or not isinstance(msgs[0], SystemMessage):
            msgs = [SystemMessage(content=SYSTEM_PROMPT), *msgs]
        response = llm.invoke(msgs)
        tool_calls = getattr(response, "tool_calls", []) or []
        logger.log(
            "llm_step",
            {
                "step": guard.steps_used,
                "text": _extract_text(response.content),
                "tool_calls": tool_calls,
            },
        )
        return {"messages": [response], "final_answer": _extract_text(response.content)}

    def tools_node(state: ReActState) -> dict[str, Any]:
        last = state["messages"][-1]
        outputs: list[ToolMessage] = []
        for tc in getattr(last, "tool_calls", []) or []:
            name = tc["name"]
            args = dict(tc["args"])
            allowed, reason = guard.allow_tool_call(name, args)
            if not allowed:
                payload = json.dumps({"status": "error", "error": reason}, ensure_ascii=False)
                logger.log("tool_blocked", {"tool": name, "args": args, "reason": reason})
                outputs.append(ToolMessage(content=payload, tool_call_id=tc["id"]))
                continue
            tool_fn = TOOLS_BY_NAME.get(name)
            result = tool_fn.invoke(args) if tool_fn else json.dumps({"status": "error", "error": "Unknown tool"})
            logger.log("tool_result", {"tool": name, "args": args, "result": result})
            outputs.append(ToolMessage(content=result, tool_call_id=tc["id"]))
        return {"messages": outputs}

    def route_after_llm(state: ReActState) -> Literal["tools", "__end__"]:
        last = state["messages"][-1]
        if getattr(last, "tool_calls", None):
            return "tools"
        return END

    graph = StateGraph(ReActState)
    graph.add_node("llm", llm_node)
    graph.add_node("tools", tools_node)
    graph.add_edge(START, "llm")
    graph.add_conditional_edges("llm", route_after_llm)
    graph.add_edge("tools", "llm")
    return graph.compile()


def run_react_query(query: str, log_path: str = "trajectory.json") -> dict[str, Any]:
    """Запускає ReAct-агент і зберігає trajectory.json."""
    guard = SafetyGuard(max_steps=10, timeout_sec=120.0)
    logger = TrajectoryLogger(log_path)
    logger.log("query", {"query": query})
    app = build_react_agent(guard=guard, logger=logger)
    result = app.invoke({"messages": [HumanMessage(content=query)], "final_answer": ""})
    logger.log("final", {"answer": result.get("final_answer", ""), "steps": guard.steps_used})
    logger.save()
    return result


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--query", required=True)
    args = parser.parse_args()
    result = run_react_query(args.query)
    print(result.get("final_answer", ""))