from __future__ import annotations

import json
import re
from typing import Any, Literal

from langchain_core.tools import tool
from pydantic import BaseModel, Field, field_validator


def _ok(data: dict[str, Any]) -> str:
    """Формує стандартну JSON-відповідь успішного інструмента."""
    return json.dumps({"status": "ok", "data": data}, ensure_ascii=False)


def _err(message: str) -> str:
    """Формує стандартну JSON-відповідь помилки інструмента."""
    return json.dumps({"status": "error", "error": message}, ensure_ascii=False)


class OrderInput(BaseModel):
    """Схема валідації запиту статусу замовлення."""

    order_id: str = Field(..., description="Ідентифікатор замовлення у форматі ORD-XXXXX")

    @field_validator("order_id")
    @classmethod
    def validate_order_id(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not re.fullmatch(r"ORD-\d{4,8}", cleaned):
            raise ValueError("order_id має відповідати формату ORD-XXXXX (наприклад, ORD-12345)")
        return cleaned


class PaymentInput(BaseModel):
    """Схема валідації запиту статусу оплати."""

    payment_id: str = Field(..., description="Ідентифікатор оплати у форматі PAY-XXXXX")

    @field_validator("payment_id")
    @classmethod
    def validate_payment_id(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not re.fullmatch(r"PAY-\d{4,8}", cleaned):
            raise ValueError("payment_id має відповідати формату PAY-XXXXX (наприклад, PAY-12345)")
        return cleaned


class RefundInput(BaseModel):
    """Схема валідації ризикової операції оформлення повернення."""

    order_id: str = Field(..., description="Ідентифікатор замовлення у форматі ORD-XXXXX")
    reason: str = Field(..., min_length=5, max_length=300, description="Причина повернення")
    amount: float = Field(default=1500.0, gt=0, le=100000, description="Сума повернення в UAH")

    @field_validator("order_id")
    @classmethod
    def validate_order_id(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not re.fullmatch(r"ORD-\d{4,8}", cleaned):
            raise ValueError("order_id має відповідати формату ORD-XXXXX")
        return cleaned

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 5:
            raise ValueError("reason має містити щонайменше 5 символів")
        return cleaned


class TicketInput(BaseModel):
    """Схема валідації створення звернення оператора."""

    order_id: str = Field(..., description="Ідентифікатор замовлення у форматі ORD-XXXXX")
    priority: Literal["low", "normal", "high"] = Field(default="normal", description="Пріоритет тікета")
    summary: str = Field(..., min_length=5, max_length=250, description="Короткий опис проблеми")

    @field_validator("order_id")
    @classmethod
    def validate_order_id(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not re.fullmatch(r"ORD-\d{4,8}", cleaned):
            raise ValueError("order_id має відповідати формату ORD-XXXXX")
        return cleaned


_ORDERS_DB = {
    "ORD-12345": {
        "order_id": "ORD-12345",
        "status": "shipped",
        "total": 1500.0,
        "currency": "UAH",
        "tracking": "UA123",
        "delay_reason": "Затримка на сортувальному вузлі через погодні умови",
        "eta_days": 2,
    }
}

_PAYMENTS_DB = {
    "PAY-12345": {
        "payment_id": "PAY-12345",
        "status": "completed",
        "amount": 1500.0,
        "currency": "UAH",
        "method": "Visa *4242",
    }
}


@tool(args_schema=OrderInput)
def check_order_status(order_id: str) -> str:
    """Перевіряє статус замовлення, трек-номер та причину затримки доставки."""
    try:
        order = _ORDERS_DB.get(order_id)
        if not order:
            return _err(f"Замовлення {order_id} не знайдено")
        return _ok(order)
    except Exception as exc:
        return _err(str(exc))


@tool(args_schema=PaymentInput)
def check_payment(payment_id: str) -> str:
    """Перевіряє статус транзакції, суму та спосіб оплати."""
    try:
        payment = _PAYMENTS_DB.get(payment_id)
        if not payment:
            return _err(f"Оплату {payment_id} не знайдено")
        return _ok(payment)
    except Exception as exc:
        return _err(str(exc))


@tool(args_schema=RefundInput)
def process_refund(order_id: str, reason: str, amount: float = 1500.0) -> str:
    """Ризиковий інструмент: оформлює чернетку повернення коштів за замовленням."""
    try:
        return _ok(
            {
                "refund_id": f"REF-{order_id}",
                "order_id": order_id,
                "amount": amount,
                "currency": "UAH",
                "reason": reason,
                "status": "processed_draft",
            }
        )
    except Exception as exc:
        return _err(str(exc))


@tool(args_schema=TicketInput)
def create_support_ticket(order_id: str, summary: str, priority: str = "normal") -> str:
    """Створює сервісний тікет для подальшої перевірки оператором."""
    try:
        return _ok(
            {
                "ticket_id": f"TCK-{order_id[-5:]}",
                "order_id": order_id,
                "priority": priority,
                "summary": summary,
                "status": "open",
            }
        )
    except Exception as exc:
        return _err(str(exc))