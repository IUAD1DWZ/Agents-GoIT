from __future__ import annotations

import argparse
import time
from typing import Any

from langchain_core.messages import HumanMessage
from langgraph.types import Command

from prac1_agent_system.plan_execute import build_app


def _initial_state(query: str) -> dict[str, Any]:
    """Формує початковий стан для запуску Plan-and-Execute графа."""
    return {
        "messages": [HumanMessage(content=query)],
        "plan": [],
        "current_step": 0,
        "results": [],
        "completed": False,
    }


def _print_interrupts(app, config: dict[str, Any]) -> list[Any]:
    """Дістає та виводить деталі активного interrupt() з checkpoint."""
    state = app.get_state(config)
    interrupts: list[Any] = []
    for task in state.tasks:
        for intr in getattr(task, "interrupts", ()):
            interrupts.append(intr.value)
            print("\n[HITL INTERRUPT]", flush=True)
            if isinstance(intr.value, dict):
                print(intr.value.get("message", intr.value), flush=True)
            else:
                print(intr.value, flush=True)
    return interrupts


def _invoke_with_quota_guard(fn, *args, retries: int = 1, wait_sec: int = 60, **kwargs):
    """Викликає функцію і при 429 чекає вказаний час (для Free Tier Gemini)."""
    for attempt in range(retries + 1):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            msg = str(exc)
            is_429 = "429" in msg or "RESOURCE_EXHAUSTED" in msg
            if not is_429 or attempt == retries:
                raise
            print(f"[RATE LIMIT 429] Чекаємо {wait_sec} сек і повторюємо...", flush=True)
            time.sleep(wait_sec)


def demo_persistence_and_threads(db_path: str = "agent_state.db", wait_sec: int = 60) -> None:
    """Демонструє SqliteSaver persistence та незалежність різних thread_id."""
    app = build_app(db_path=db_path)
    cfg_a = {"configurable": {"thread_id": "session-a"}}
    cfg_b = {"configurable": {"thread_id": "session-b"}}

    print("\n=== Persistence + незалежні thread_id ===", flush=True)
    _invoke_with_quota_guard(
        app.invoke,
        _initial_state("Які правила повернення коштів при затримці доставки?"),
        config=cfg_a,
        wait_sec=wait_sec,
    )
    print("session-a готово", flush=True)

    _invoke_with_quota_guard(
        app.invoke,
        _initial_state("Перевір оплату PAY-12345."),
        config=cfg_b,
        wait_sec=wait_sec,
    )
    print("session-b готово", flush=True)

    state_a = app.get_state(cfg_a)
    state_b = app.get_state(cfg_b)
    print("session-a step:", state_a.values.get("current_step"), flush=True)
    print("session-a results:", state_a.values.get("results"), flush=True)
    print("session-b step:", state_b.values.get("current_step"), flush=True)
    print("session-b results:", state_b.values.get("results"), flush=True)


def run_hitl_scenario(
    scenario: str,
    thread_id: str,
    resume_payload: dict[str, Any] | None = None,
    db_path: str = "agent_state.db",
    wait_sec: int = 60,
) -> None:
    """Запускає граф до interrupt(), виводить деталі та відновлює через Command(resume=...)."""
    app = build_app(db_path=db_path)
    config = {"configurable": {"thread_id": thread_id}}
    query = (
        "Перевір замовлення ORD-12345, оплату PAY-12345, чи є підстави для повернення "
        "у базі знань і оформи повернення через затримку."
    )

    print(f"\n=== Сценарій HITL: {scenario} (thread_id={thread_id}) ===", flush=True)
    _invoke_with_quota_guard(
        app.invoke,
        _initial_state(query),
        config=config,
        wait_sec=wait_sec,
    )

    interrupts = _print_interrupts(app, config)
    if not interrupts:
        print("Граф завершився без interrupt (process_refund не викликався).", flush=True)
        return

    decision = resume_payload or {"approved": False, "reason": "Не передано рішення"}
    resumed = _invoke_with_quota_guard(
        app.invoke,
        Command(resume=decision),
        config=config,
        wait_sec=wait_sec,
    )
    print("Фінальні результати кроків:", flush=True)
    for item in resumed.get("results", []):
        print(" -", item, flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Демонстрація Persistence, RAG та HITL для ДЗ №2.")
    parser.add_argument(
        "--only",
        choices=["persistence", "approve", "reject", "edit", "all"],
        default="all",
        help="Який сценарій запустити",
    )
    parser.add_argument(
        "--sleep",
        type=int,
        default=0,
        help="Пауза між сценаріями в секундах (для режиму --only all)",
    )
    parser.add_argument(
        "--wait-429",
        type=int,
        default=60,
        help="Очікування при 429 RESOURCE_EXHAUSTED перед повтором",
    )
    parser.add_argument(
        "--db",
        default="agent_state.db",
        help="Шлях до SQLite файлу чекпоінтера",
    )
    args = parser.parse_args()

    def _pause() -> None:
        if args.only == "all" and args.sleep > 0:
            print(f"\n[PAUSE] Чекаємо {args.sleep} сек перед наступним сценарієм...", flush=True)
            time.sleep(args.sleep)

    if args.only in ("persistence", "all"):
        demo_persistence_and_threads(db_path=args.db, wait_sec=args.wait_429)
        _pause()

    if args.only in ("approve", "all"):
        run_hitl_scenario(
            scenario="approve",
            thread_id="hitl-approve",
            resume_payload={"approved": True},
            db_path=args.db,
            wait_sec=args.wait_429,
        )
        _pause()

    if args.only in ("reject", "all"):
        run_hitl_scenario(
            scenario="reject",
            thread_id="hitl-reject",
            resume_payload={"approved": False, "reason": "Затримка в межах допуску, повернення скасовано"},
            db_path=args.db,
            wait_sec=args.wait_429,
        )
        _pause()

    if args.only in ("edit", "all"):
        run_hitl_scenario(
            scenario="edit",
            thread_id="hitl-edit",
            resume_payload={
                "approved": True,
                "edited_args": {
                    "order_id": "ORD-12345",
                    "reason": "Затримка понад 2 робочі дні (узгоджено з оператором)",
                },
            },
            db_path=args.db,
            wait_sec=args.wait_429,
        )


if __name__ == "__main__":
    main()