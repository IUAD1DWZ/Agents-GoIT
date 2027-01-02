from __future__ import annotations

import json
import os
from typing import Any

from crewai import Agent, Crew, LLM, Task
from crewai.tools import tool
from dotenv import load_dotenv

from guardrails import check_input_injection, redact_pii
from mcp_server import check_rls_scope, get_headcount_metric, search_hr_policy
from tracing import configure_tracing, save_trace_sample

load_dotenv()


@tool("hr_headcount")
def hr_headcount(department: str) -> str:
    """Отримати HR-метрики для конкретного департаменту IT, HR або Retail."""
    rls = json.loads(check_rls_scope("hr_analyst"))
    allowed = rls.get("data", {}).get("allowed_departments", [])
    if department not in allowed:
        return json.dumps({"status": "error", "error": f"RLS заборонив '{department}'"}, ensure_ascii=False)
    return get_headcount_metric(department)


@tool("hr_policy_search")
def hr_policy_search(query: str) -> str:
    """Пошук відповідного HR-регламенту."""
    return search_hr_policy(query)


def run_alt_mas(query: str) -> dict[str, Any]:
    info = configure_tracing()
    ok, reason = check_input_injection(query)
    if not ok:
        msg = f"[CrewAI] Заблоковано: {reason}"
        print(msg)
        return {"blocked": True, "result": msg, "tracing": info}

    if not os.getenv("GOOGLE_API_KEY"):
        raise RuntimeError("Для CrewAI реалізації потрібен GOOGLE_API_KEY.")

    llm = LLM(
        model="gemini/" + os.getenv("GOOGLE_MODEL", "gemini-3.5-flash-lite"),
        temperature=0,
        api_key=os.getenv("GOOGLE_API_KEY"),
    )
    supervisor = Agent(
        role="HR Supervisor",
        goal="Маршрутизувати запит і виділити департамент користувача",
        backstory="Повертає short classification в форматі route=...; department=...",
        llm=llm,
        verbose=False,
    )
    worker = Agent(
        role="HR Operations Worker",
        goal="Виконати правильну операцію та підсумувати результат",
        backstory="Має доступ лише до HR policy або headcount tools, які відповідають запиту.",
        llm=llm,
        tools=[hr_policy_search, hr_headcount],
        verbose=False,
    )

    classification = Task(
        description=(
            "Класифікуй запит: " + query
            + " Поверни рівно: route=<sql_metrics_agent|policy_rag_agent>; department=<IT|HR|Retail|unknown>."
        ),
        expected_output="Один рядок route=...; department=...",
        agent=supervisor,
    )
    execution = Task(
        description=(
            "За попередньою класифікацією виконай запит користувача. Для метрик виклич hr_headcount "
            "з конкретним department, для регламенту виклич hr_policy_search. Запит: " + query
        ),
        expected_output="Короткий текстовий результат із даними MCP tool або HR-регламентом.",
        agent=worker,
        context=[classification],
    )

    crew = Crew(
        agents=[supervisor, worker],
        tasks=[classification, execution],
        verbose=False,
    )
    result = crew.kickoff()
    text = redact_pii(str(result))
    events = [
        {"node": "crewai_supervisor", "classification_task": str(classification.output) if classification.output else "ok"},
        {"node": "crewai_worker", "crew_result": text},
        {"tracing": info},
    ]
    save_trace_sample(events, "artifacts/crewai_trace_sample.json")
    print(text)
    return {"blocked": False, "result": text, "tracing": info, "trace": events}
