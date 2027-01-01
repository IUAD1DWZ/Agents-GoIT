from __future__ import annotations

import json
from typing import Any
from guardrails import check_input_injection, redact_pii
from mcp_server import check_rls_scope, get_headcount_metric, search_hr_policy
from tracing import configure_tracing

def run_alt_mas(query: str) -> dict[str, Any]:
    info = configure_tracing()
    ok, reason = check_input_injection(query)
    if not ok:
        msg = f"[ALT] Заблоковано: {reason}"
        print(msg)
        return {"blocked": True, "result": msg, "tracing": info}
    low = query.lower()
    raw = json.dumps({"rls": json.loads(check_rls_scope("hr_analyst")), "metrics": json.loads(get_headcount_metric("IT"))}, ensure_ascii=False) if any(k in low for k in ["headcount", "turnover", "штат"]) else search_hr_policy(query)
    res = redact_pii(f"[ALT] {raw}")
    print(res)
    return {"blocked": False, "result": res, "tracing": info}
