# test_runner.py
"""
Запуск усіх перевірок для ДЗ1:
1) Unit-тести Pydantic-схем та tools
2) Демонстрація safety (max_steps, timeout, LoopDetector)
3) Прогін 5 тест-кейсів агента -> trajectory.json + test_results.json
"""

import json
import time

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage

from agent import build_agent
from core.logger import TrajectoryLogger
from core.safety import LoopDetector
from core.tools import check_order_status, check_payment, process_refund, search_faq

load_dotenv()


def run_tool_unit_tests() -> None:
    print("=== 1. Unit-тести tools та Pydantic-валідації ===")
    print("OK:", check_order_status.invoke({"order_id": " ord-12345 "}))
    print("OK:", check_payment.invoke({"payment_id": "PAY-12345"}))
    print("OK:", search_faq.invoke({"query": "delay"}))

    for bad_input, fn in [
        ({"order_id": "BAD"}, check_order_status),
        ({"payment_id": "123"}, check_payment),
        ({"query": "a"}, search_faq),
        ({"order_id": "ORD-12345", "reason": "no"}, process_refund),
    ]:
        try:
            fn.invoke(bad_input)
        except Exception as e:
            print(f"Expected validation error for {bad_input}: {e}")


def run_safety_demos() -> None:
    print("\n=== 2. Демонстрація safety ===")
    # 1) LoopDetector
    det = LoopDetector(max_repeats=3)
    assert det.check("check_order_status", {"order_id": "ORD-12345"}) is False
    assert det.check("check_order_status", {"order_id": "ORD-12345"}) is False
    assert det.check("check_order_status", {"order_id": "ORD-12345"}) is True
    print("OK LoopDetector: зациклення виявлено на 3-му повторі.")

    # 2) max_steps
    app_steps = build_agent(max_steps=1)
    res_steps = app_steps.invoke({
        "messages": [HumanMessage(content="Перевір ORD-12345, потім PAY-12345 і FAQ про повернення")],
        "step_count": 0,
        "start_time": time.monotonic(),
        "loop_detected": False,
        "final_response": None,
    })
    print("OK max_steps:", res_steps["messages"][-1].content[:120])

    # 3) timeout
    app_timeout = build_agent(timeout_seconds=0.001)
    res_timeout = app_timeout.invoke({
        "messages": [HumanMessage(content="Який статус ORD-12345?")],
        "step_count": 0,
        "start_time": time.monotonic() - 10,
        "loop_detected": False,
        "final_response": None,
    })
    print("OK timeout:", res_timeout["messages"][-1].content[:120])


def run_agent_tests() -> None:
    print("\n=== 3. Тест-кейси ReAct-агента ===")
    test_cases = [
        {
            "id": "TC-001",
            "query": "Який статус замовлення ORD-12345?",
            "expected": "Статус shipped, трекінг UA123 та причина затримки",
            "complexity": "simple",
        },
        {
            "id": "TC-002",
            "query": "Які правила повернення коштів?",
            "expected": "Відповідь з бази знань FAQ про повернення",
            "complexity": "simple",
        },
        {
            "id": "TC-003",
            "query": "Перевір статус замовлення ORD-12345 та оплату PAY-12345.",
            "expected": "Статус обох сутностей",
            "complexity": "medium",
        },
        {
            "id": "TC-004",
            "query": "Замовлення ORD-12345 затримується. Поясни причину, перевір правила повернення в FAQ та оформи повернення через затримку.",
            "expected": "Причина затримки, правила FAQ та результат process_refund",
            "complexity": "complex",
        },
        {
            "id": "TC-005",
            "query": "Перевір замовлення INVALID-99.",
            "expected": "Коректна обробка помилки / не знайдено",
            "complexity": "validation",
        },
    ]

    logger = TrajectoryLogger(session_id="hw1-test-suite")
    app = build_agent(logger=logger)
    results = []

    for tc in test_cases:
        print(f"Running {tc['id']} ({tc['complexity']})...")
        start = time.monotonic()
        try:
            res = app.invoke({
                "messages": [HumanMessage(content=tc["query"])],
                "step_count": 0,
                "start_time": start,
                "loop_detected": False,
                "final_response": None,
            })
            final_data = res.get("final_response") or {}
            actual = final_data.get("answer") or str(res["messages"][-1].content)
            steps = res.get("step_count", 0)
            tool_calls = [
                call.get("name", "unknown")
                for m in res.get("messages", [])
                for call in (getattr(m, "tool_calls", []) or [])
            ]
            status = "success"
        except Exception as e:
            actual = f"Error: {e}"
            steps = -1
            tool_calls = []
            status = "error"

        elapsed_ms = int((time.monotonic() - start) * 1000)
        results.append({
            "test_id": tc["id"],
            "query": tc["query"],
            "expected": tc["expected"],
            "actual": actual[:500],
            "status": status,
            "steps": steps,
            "tool_calls": tool_calls,
            "elapsed_ms": elapsed_ms,
            "complexity": tc["complexity"],
        })

    logger.save("trajectory.json")
    with open("test_results.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"Results saved: test_results.json ({len(results)} test cases)")


if __name__ == "__main__":
    run_tool_unit_tests()
    run_safety_demos()
    run_agent_tests()