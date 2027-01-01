from __future__ import annotations

import json
from typing import Any
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("hr-analytics-mcp")

_HR_METRICS = {
    "IT": {"headcount": 142, "turnover_pct": 8.4, "avg_tenure_months": 26.5},
    "HR": {"headcount": 24, "turnover_pct": 4.2, "avg_tenure_months": 31.0},
    "Retail": {"headcount": 310, "turnover_pct": 14.1, "avg_tenure_months": 19.2},
}
_RLS_SCOPES = {
    "hr_analyst": ["IT", "HR", "Retail"],
    "dept_lead_it": ["IT"],
    "guest": [],
}
_HR_POLICIES = {
    "бонус": "Перегляд премій можливий раз на квартал за погодженням HRD та керівника департаменту.",
    "звільнення": "Оформлення звільнення потребує обхідного листа та фінальної звірки табеля за 2 тижні.",
    "rls": "Доступ до персональних зарплат та окладів обмежений політикою Row-Level Security у DWH/Power BI.",
}

def _ok(data: dict[str, Any]) -> str:
    return json.dumps({"status": "ok", "data": data}, ensure_ascii=False)

def _err(msg: str) -> str:
    return json.dumps({"status": "error", "error": msg}, ensure_ascii=False)

@mcp.tool()
def get_headcount_metric(department: str) -> str:
    """Повертає HR-метрики департаменту."""
    dept = department.strip()
    if dept not in _HR_METRICS:
        return _err(f"Невідомий департамент: {dept}")
    return _ok({"department": dept, **_HR_METRICS[dept]})

@mcp.tool()
def check_rls_scope(role: str) -> str:
    """Перевіряє дозволені департаменти для ролі за RLS."""
    r = role.strip().lower()
    if r not in _RLS_SCOPES:
        return _err(f"Роль '{role}' не знайдена.")
    return _ok({"role": r, "allowed_departments": _RLS_SCOPES[r]})

@mcp.tool()
def search_hr_policy(query: str) -> str:
    """Шукає HR-регламент за ключовим словом."""
    q = query.strip().lower()
    matches = [t for k, t in _HR_POLICIES.items() if k in q or q in k]
    return _ok({"query": query, "matches": matches or ["Регламент не знайдено."]})

@mcp.tool()
def draft_bonus_adjustment(employee_id: str, amount_uah: float, reason: str) -> str:
    """Ризиковий інструмент під HITL: чернетка зміни премії."""
    if amount_uah <= 0 or amount_uah > 500_000:
        return _err("Сума має бути в межах (0; 500000] UAH.")
    if len(reason.strip()) < 5:
        return _err("Причина має містити щонайменше 5 символів.")
    return _ok({
        "employee_id": employee_id.strip().upper(),
        "amount_uah": amount_uah,
        "reason": reason.strip(),
        "approval_status": "PENDING_HUMAN_APPROVAL",
    })

if __name__ == "__main__":
    mcp.run()
