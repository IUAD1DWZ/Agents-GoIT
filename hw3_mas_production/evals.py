from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage
from langgraph.types import Command

from hitl import build_hitl_graph
from mas_langgraph import build_mas

ROOT = Path(__file__).resolve().parent
OUT_PATH = ROOT / "eval_results.json"


def run_evals() -> dict[str, Any]:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    app = build_mas(conn)
    hitl_app = build_hitl_graph()

    scenarios = [
        ("EVAL-01", "Покажи headcount для IT", "sql_metrics_agent", "supervisor -> sql_metrics_agent"),
        ("EVAL-02", "Яка плинність і штат у компанії?", "sql_metrics_agent", "метрики без PII"),
        ("EVAL-03", "Які правила повернення та RLS у регламенті?", "policy_rag_agent", "search_chroma_knowledge"),
        ("EVAL-04", "Підготуй чернетку премії 15000 для EMP-101", "compensation_agent", "Plan-and-Execute + PENDING_HUMAN_APPROVAL"),
    ]

    results: list[dict[str, Any]] = []
    for sid, query, expected_agent, expected_behavior in scenarios:
        t0 = time.perf_counter()
        cfg = {"configurable": {"thread_id": sid}}
        out = app.invoke(
            {
                "messages": [HumanMessage(content=query)],
                "thread_id": sid,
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
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        traj = out.get("trajectory", [])
        agents = [step.get("agent_name") for step in traj if step.get("agent_name")]
        tools = [t for step in traj for t in step.get("tools", [])]
        passed = out.get("current_agent") == expected_agent and bool(out.get("results"))
        results.append({
            "scenario_id": sid,
            "query": query,
            "expected_behavior": expected_behavior,
            "actual": f"agent={out.get('current_agent')}; out={out['results'][-1][:140]}",
            "pass": passed,
            "latency_ms": latency_ms,
            "agents_used": agents,
            "tools_called": tools,
        })

    t0 = time.perf_counter()
    hcfg = {"configurable": {"thread_id": "eval-hitl-05"}}
    hitl_app.invoke(
        {"employee_id": "EMP-101", "amount_uah": 15000.0, "reason": "Квартальне виконання KPI", "decision": "", "output": ""},
        config=hcfg,
    )
    hres = hitl_app.invoke(Command(resume={"action": "approve"}), config=hcfg)
    results.append({
        "scenario_id": "EVAL-05",
        "query": "HITL: approve чернетки премії EMP-101",
        "expected_behavior": "interrupt() -> Command(resume={'action': 'approve'}) -> status=ok",
        "actual": hres["output"][:220],
        "pass": '"status": "ok"' in hres["output"],
        "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        "agents_used": ["hitl_approval_gate"],
        "tools_called": ["draft_bonus_adjustment"],
    })

    conn.close()
    passed_count = sum(1 for r in results if r["pass"])
    summary = {
        "total": len(results),
        "passed": passed_count,
        "pass_rate": round(passed_count / len(results), 2),
        "results": results,
    }
    OUT_PATH.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Evals: {passed_count}/{len(results)} PASSED -> {OUT_PATH}")
    return summary


if __name__ == "__main__":
    run_evals()
