# core/tools.py
"""
Інструменти домену E-commerce Customer Support (ДЗ1 -> перевикористання у ФП).

Бізнес-логіка винесена у функції *_payload(), щоб у фінальному ДЗ №3
підключити їх у FastMCP-сервер без дублювання коду.
"""

from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.tools import tool
from pydantic import BaseModel, ConfigDict, Field, field_validator

# ── Демонстраційні дані (у ФП замінюються на БД / MCP resources) ──

ORDERS: dict[str, dict[str, Any]] = {
    "ORD-12345": {
        "status": "shipped",
        "total": 1500.0,
        "currency": "UAH",
        "tracking": "UA123",
        "delay_reason": "Затримка на сортувальному вузлі через погодні умови",
        "eta_days": 2,
    },
    "ORD-67890": {
        "status": "delivered",
        "total": 890.0,
        "currency": "UAH",
        "tracking": "UA456",
        "delay_reason": None,
        "eta_days": 0,
    },
}

PAYMENTS: dict[str, dict[str, Any]] = {
    "PAY-12345": {
        "status": "completed",
        "amount": 1500.0,
        "currency": "UAH",
        "method": "Visa *4242",
    },
    "PAY-67890": {
        "status": "completed",
        "amount": 890.0,
        "currency": "UAH",
        "method": "Apple Pay",
    },
}

FAQ_KB: dict[str, str] = {
    "delay": "Якщо замовлення затримується, клієнт може обрати очікування або узгодити повернення коштів.",
    "refund": "Повернення коштів оформлюється після перевірки замовлення та підтвердження оператора.",
    "tracking": "Статус доставки та ТТН можна перевірити через check_order_status.",
    "payment": "Оплата перевіряється за ідентифікатором PAY-XXXXX через check_payment.",
}

# ── Чисті функції бізнес-логіки (спільні для @tool і MCP) ───────


def get_order_status_payload(order_id: str) -> dict[str, Any]:
    """Повертає статус замовлення або структуровану помилку."""
    order = ORDERS.get(order_id)
    if not order:
        return {"error": f"Замовлення {order_id} не знайдено."}
    return {"order_id": order_id, **order}


def get_payment_payload(payment_id: str) -> dict[str, Any]:
    """Повертає статус оплати або структуровану помилку."""
    payment = PAYMENTS.get(payment_id)
    if not payment:
        return {"error": f"Платіж {payment_id} не знайдено."}
    return {"payment_id": payment_id, **payment}


def search_faq_payload(query: str) -> list[dict[str, str]]:
    """Пошук релевантних статей FAQ за ключем або словами."""
    q = query.lower().strip()
    hits = [
        {"topic": topic, "answer": text}
        for topic, text in FAQ_KB.items()
        if q in topic or any(word in text.lower() for word in q.split() if len(word) > 3)
    ]
    return hits or [{"topic": "not_found", "answer": f"Не знайдено FAQ для запиту: {query}"}]


def process_refund_payload(order_id: str, reason: str) -> dict[str, Any]:
    """Формує результат повернення коштів (у ФП обгортається HITL interrupt)."""
    order = ORDERS.get(order_id)
    if not order:
        return {"error": f"Замовлення {order_id} не знайдено."}
    return {
        "refund_id": f"REF-{order_id}",
        "order_id": order_id,
        "amount": order["total"],
        "currency": order["currency"],
        "reason": reason,
        "status": "processed_draft",
    }

# ── Pydantic v2 схеми параметрів ─────────────────────────────────


class OrderStatusInput(BaseModel):
    """Параметри для перевірки статусу замовлення."""

    model_config = ConfigDict(str_strip_whitespace=True)

    order_id: str = Field(
        description='Ідентифікатор замовлення у форматі ORD-XXXXX, наприклад "ORD-12345"'
    )

    @field_validator("order_id")
    @classmethod
    def validate_order_id(cls, v: str) -> str:
        upper = v.upper()
        if not re.fullmatch(r"ORD-[A-Z0-9-]{3,15}", upper):
            raise ValueError("Некоректний order_id. Очікується формат ORD-XXXXX.")
        return upper


class PaymentStatusInput(BaseModel):
    """Параметри для перевірки статусу оплати."""

    model_config = ConfigDict(str_strip_whitespace=True)

    payment_id: str = Field(
        description='Ідентифікатор платежу у форматі PAY-XXXXX, наприклад "PAY-12345"'
    )

    @field_validator("payment_id")
    @classmethod
    def validate_payment_id(cls, v: str) -> str:
        upper = v.upper()
        if not re.fullmatch(r"PAY-[A-Z0-9-]{3,15}", upper):
            raise ValueError("Некоректний payment_id. Очікується формат PAY-XXXXX.")
        return upper


class FaqSearchInput(BaseModel):
    """Параметри пошуку у базі знань FAQ."""

    model_config = ConfigDict(str_strip_whitespace=True)

    query: str = Field(
        description="Короткий пошуковий запит щодо доставки, оплати або повернення"
    )

    @field_validator("query")
    @classmethod
    def validate_query(cls, v: str) -> str:
        if len(v) < 2:
            raise ValueError("Запит для FAQ має містити мінімум 2 символи.")
        return v


class RefundInput(BaseModel):
    """Параметри для оформлення повернення коштів."""

    model_config = ConfigDict(str_strip_whitespace=True)

    order_id: str = Field(
        description="Ідентифікатор замовлення у форматі ORD-XXXXX"
    )
    reason: str = Field(
        description="Причина повернення коштів (мінімум 5 символів)"
    )

    @field_validator("order_id")
    @classmethod
    def validate_refund_order_id(cls, v: str) -> str:
        upper = v.upper()
        if not re.fullmatch(r"ORD-[A-Z0-9-]{3,15}", upper):
            raise ValueError("Некоректний order_id для повернення.")
        return upper

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, v: str) -> str:
        if len(v) < 5:
            raise ValueError("Причина повернення має бути не коротшою за 5 символів.")
        return v

# ── LangChain tools ──────────────────────────────────────────────


@tool(args_schema=OrderStatusInput)
def check_order_status(order_id: str) -> str:
    """Перевірити статус замовлення, трекінг та причину затримки."""
    return json.dumps(get_order_status_payload(order_id), ensure_ascii=False)


@tool(args_schema=PaymentStatusInput)
def check_payment(payment_id: str) -> str:
    """Перевірити статус і суму оплати за ідентифікатором платежу."""
    return json.dumps(get_payment_payload(payment_id), ensure_ascii=False)


@tool(args_schema=FaqSearchInput)
def search_faq(query: str) -> str:
    """Знайти правила доставки, затримок або повернення у базі знань FAQ."""
    return json.dumps(search_faq_payload(query), ensure_ascii=False)


@tool(args_schema=RefundInput)
def process_refund(order_id: str, reason: str) -> str:
    """Оформити повернення коштів за замовленням після перевірки підстав."""
    return json.dumps(process_refund_payload(order_id, reason), ensure_ascii=False)


TOOLS = [check_order_status, check_payment, search_faq, process_refund]


if __name__ == "__main__":
    print(check_order_status.invoke({"order_id": " ord-12345 "}))
    print(search_faq.invoke({"query": "delay"}))

    for bad_input, fn in [
        ({"order_id": "BAD"}, check_order_status),
        ({"payment_id": "123"}, check_payment),
        ({"query": "a"}, search_faq),
        ({"order_id": "ORD-12345", "reason": "no"}, process_refund),
    ]:
        try:
            fn.invoke(bad_input)
        except Exception as exc:
            print(f"OK validation error for {bad_input}: {exc}")