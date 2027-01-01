from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from mcp.server.fastmcp import FastMCP

# Ініціалізуємо FastMCP-сервер (гілка mcp<2 для сумісності з langchain-mcp-adapters)
mcp = FastMCP(
    name="hr_analytics_mcp",
    instructions="MCP-сервер для HR Operations & Analytics: метрики, RLS, регламенти, чернетки премій.",
)

_HR_METRICS: dict[str, dict[str, Any]] = {
    "IT": {"headcount": 142, "turnover_pct": 8.4, "avg_tenure_months": 26.5},
    "HR": {"headcount": 24, "turnover_pct": 4.2, "avg_tenure_months": 31.0},
    "Retail": {"headcount": 310, "turnover_pct": 14.1, "avg_tenure_months": 19.2},
}

_RLS_SCOPES: dict[str, list[str]] = {
    "hr_analyst": ["IT", "HR", "Retail"],
    "dept_lead_it": ["IT"],
    "guest": [],
}

_HR_POLICIES: dict[str, str] = {
    "бонус": "Перегляд премій можливий раз на квартал за погодженням HRD та керівника департаменту.",
    "звільнення": "Оформлення звільнення потребує обхідного листа та фінальної звірки табеля за 2 тижні.",
    "rls": "Доступ до персональних зарплат та окладів обмежений політикою Row-Level Security у DWH/Power BI.",
}


def _ok(data: dict[str, Any]) -> str:
    return json.dumps({"status": "ok", "data": data}, ensure_ascii=False)


def _err(message: str) -> str:
    return json.dumps({"status": "error", "error": message}, ensure_ascii=False)


@mcp.tool()
def get_headcount_metric(department: str) -> str:
    """Отримати HR-метрики департаменту (headcount, turnover_pct, avg_tenure_months).

    Args:
        department: Назва департаменту (наприклад, IT, HR, Retail).

    Returns:
        JSON із метриками або повідомлення про помилку.
    """
    try:
        dept = (department or "").strip()
        if dept not in _HR_METRICS:
            return _err(f"Невідомий департамент: {dept}. Доступні: {sorted(_HR_METRICS)}")
        return _ok({"department": dept, **_HR_METRICS[dept]})
    except Exception as exc:
        return _err(f"Помилка читання метрик: {exc}")


@mcp.tool()
def check_rls_scope(role: str) -> str:
    """Перевірити дозволені департаменти для ролі згідно з RLS-політикою.

    Args:
        role: Роль користувача (hr_analyst, dept_lead_it, guest).

    Returns:
        JSON зі списком дозволених департаментів або помилкою.
    """
    try:
        r = (role or "").strip().lower()
        if r not in _RLS_SCOPES:
            return _err(f"Роль '{role}' не знайдена в RLS-матриці.")
        return _ok({"role": r, "allowed_departments": _RLS_SCOPES[r]})
    except Exception as exc:
        return _err(f"Помилка перевірки RLS: {exc}")


@mcp.tool()
def search_hr_policy(query: str) -> str:
    """Знайти внутрішній HR-регламент за ключовим словом.

    Args:
        query: Ключове слово або тема запиту (бонус, звільнення, rls).

    Returns:
        JSON зі знайденими фрагментами політик.
    """
    try:
        q = (query or "").strip().lower()
        if not q:
            return _err("Порожній запит пошуку регламенту.")
        matches = [text for key, text in _HR_POLICIES.items() if key in q or q in key]
        if not matches:
            return _ok({"query": query, "matches": ["Регламент за запитом не знайдено."]})
        return _ok({"query": query, "matches": matches})
    except Exception as exc:
        return _err(f"Помилка пошуку регламенту: {exc}")


@mcp.tool()
def draft_bonus_adjustment(employee_id: str, amount_uah: float, reason: str) -> str:
    """Сформувати чернетку зміни премії (РИЗИКОВА ДІЯ — потребує HITL approval).

    Args:
        employee_id: Ідентифікатор співробітника у форматі EMP-XXX.
        amount_uah: Сума премії в гривнях у межах (0; 500000].
        reason: Обґрунтування перегляду премії (мінімум 5 символів).

    Returns:
        JSON із чернеткою та статусом PENDING_HUMAN_APPROVAL або помилкою валідації.
    """
    try:
        emp = (employee_id or "").strip().upper()
        if not emp.startswith("EMP-"):
            return _err("employee_id має починатися з 'EMP-'.")
        if amount_uah <= 0 or amount_uah > 500_000:
            return _err("Сума премії має бути в межах (0; 500000] UAH.")
        if len((reason or "").strip()) < 5:
            return _err("Вкажіть коректну причину перегляду премії (мін. 5 символів).")
        return _ok(
            {
                "employee_id": emp,
                "amount_uah": float(amount_uah),
                "reason": reason.strip(),
                "approval_status": "PENDING_HUMAN_APPROVAL",
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        )
    except Exception as exc:
        return _err(f"Помилка формування чернетки: {exc}")


@mcp.resource("faq://hr-policies")
def hr_policies_resource() -> str:
    """Read-only довідник внутрішніх HR-регламентів."""
    items = [{"topic": k, "policy": v} for k, v in _HR_POLICIES.items()]
    return json.dumps(items, ensure_ascii=False, indent=2)


@mcp.resource("rls://matrix")
def rls_matrix_resource() -> str:
    """Read-only матриця доступу Row-Level Security за ролями."""
    return json.dumps(_RLS_SCOPES, ensure_ascii=False, indent=2)


@mcp.prompt()
def hr_response_template(topic: str, audience: str = "hr_analyst", tone: str = "clear") -> str:
    """Шаблон стандартизованої HR-відповіді для агента.

    Args:
        topic: Тема запиту або знайденого регламенту.
        audience: Цільова роль (hr_analyst, dept_lead_it, executive).
        tone: Тон відповіді (clear, formal, concise).
    """
    return (
        f"Сформуй {tone} відповідь для ролі '{audience}' щодо теми '{topic}'. "
        "Обов'язково вкажи обмеження RLS (якщо є), не розкривай персональні дані "
        "та познач, чи потрібне погодження людини (HITL)."
    )


if __name__ == "__main__":
    mcp.run(transport="stdio")
