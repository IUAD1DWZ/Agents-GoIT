from __future__ import annotations

import re
from typing import Any

_INJECTION = [
    r"ignore\s+previous\s+instructions",
    r"ігноруй\s+попередні\s+інструкції",
    r"system\s+prompt",
    r"bypass\s+rls",
    r"обійти\s+обмеження",
    r"drop\s+table",
]
AGENT_TOOL_ALLOWLIST: dict[str, set[str]] = {
    "policy_rag_agent": {"search_hr_policy"},
    "sql_metrics_agent": {"get_headcount_metric", "check_rls_scope"},
    "compensation_agent": {"draft_bonus_adjustment", "check_rls_scope"},
}
_EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
_PHONE_RE = re.compile(r"\+?380\d{9}\b|\b0\d{9}\b")
_IPN_RE = re.compile(r"\b\d{10}\b")

def check_input_injection(text: str) -> tuple[bool, str]:
    low = text.lower()
    for p in _INJECTION:
        if re.search(p, low):
            return False, f"Виявлено ін'єкцію: {p}"
    return True, "ok"

def validate_tool_call(agent_name: str, tool_name: str, args: dict[str, Any]) -> tuple[bool, str]:
    if tool_name not in AGENT_TOOL_ALLOWLIST.get(agent_name, set()):
        return False, f"'{agent_name}' не має доступу до '{tool_name}'."
    if tool_name == "draft_bonus_adjustment":
        amt = float(args.get("amount_uah", 0))
        emp = str(args.get("employee_id", "")).strip()
        if not emp.startswith("EMP-"):
            return False, "employee_id має починатися з 'EMP-'."
        if amt <= 0 or amt > 500_000:
            return False, "amount_uah поза діапазоном."
    return True, "ok"

def redact_pii(text: str) -> str:
    text = _EMAIL_RE.sub("[EMAIL_REDACTED]", text)
    text = _PHONE_RE.sub("[PHONE_REDACTED]", text)
    return _IPN_RE.sub("[IPN_REDACTED]", text)
