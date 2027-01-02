from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from langchain_core.messages import AIMessage
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = ROOT.parent
for path in (str(WORKSPACE_ROOT), str(ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from core.safety import SafetyGuard
from core.tools import OrderInput, PaymentInput, RefundInput, TicketInput, check_order_status, check_payment


def test_order_input_valid():
    item = OrderInput(order_id="ord-12345")
    assert item.order_id == "ORD-12345"


def test_order_input_invalid():
    with pytest.raises(ValidationError):
        OrderInput(order_id="BAD-ID")


def test_payment_input_valid():
    item = PaymentInput(payment_id="pay-12345")
    assert item.payment_id == "PAY-12345"


def test_refund_input_invalid_reason():
    with pytest.raises(ValidationError):
        RefundInput(order_id="ORD-12345", reason="ok", amount=500)


def test_refund_input_invalid_amount():
    with pytest.raises(ValidationError):
        RefundInput(order_id="ORD-12345", reason="Затримка доставки", amount=-10)


def test_ticket_input_valid():
    item = TicketInput(order_id="ORD-12345", priority="high", summary="Потрібна перевірка")
    assert item.priority == "high"


def test_tools_json_contract():
    order_res = json.loads(check_order_status.invoke({"order_id": "ORD-12345"}))
    pay_res = json.loads(check_payment.invoke({"payment_id": "PAY-12345"}))
    assert order_res["status"] == "ok"
    assert order_res["data"]["order_id"] == "ORD-12345"
    assert pay_res["status"] == "ok"


def test_safety_guard_loop_detection():
    guard = SafetyGuard(max_steps=10, timeout_sec=120.0, max_repeats=2)
    assert guard.allow_tool_call("check_order_status", {"order_id": "ORD-12345"})[0] is True
    assert guard.allow_tool_call("check_order_status", {"order_id": "ORD-12345"})[0] is True
    allowed, _ = guard.allow_tool_call("check_order_status", {"order_id": "ORD-12345"})
    assert allowed is False


def test_react_cycle_mocked():
    from prac1_agent_system.react_agent import run_react_query

    first = AIMessage(
        content="",
        tool_calls=[{"id": "call_1", "name": "check_order_status", "args": {"order_id": "ORD-12345"}}],
    )
    second = AIMessage(content="Замовлення ORD-12345 відправлено.")

    fake_llm = MagicMock()
    fake_llm.bind_tools.return_value = fake_llm
    fake_llm.invoke.side_effect = [first, second]

    with patch("prac1_agent_system.react_agent.ChatGoogleGenerativeAI", return_value=fake_llm):
        out = run_react_query("Перевір ORD-12345", log_path=str(ROOT / "tests_trajectory.json"))
    assert "ORD-12345" in out["final_answer"]