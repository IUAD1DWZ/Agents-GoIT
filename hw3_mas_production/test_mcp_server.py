from __future__ import annotations

import asyncio
import json

from mcp_server import mcp


async def _call_tool_text(name: str, args: dict) -> str:
    result = await mcp.call_tool(name, args)
    blocks = result[0] if isinstance(result, tuple) else result
    return blocks[0].text


async def main() -> None:
    # 1. Перевірка реєстрації всіх 4 tools
    tools = await mcp.list_tools()
    tool_names = {t.name for t in tools}
    assert {
        "get_headcount_metric",
        "check_rls_scope",
        "search_hr_policy",
        "draft_bonus_adjustment",
    }.issubset(tool_names)
    print("PASS 1: list_tools")

    # 2. Валідний запит метрик
    payload = json.loads(await _call_tool_text("get_headcount_metric", {"department": "IT"}))
    assert payload["status"] == "ok" and payload["data"]["headcount"] == 142
    print("PASS 2: get_headcount_metric(IT)")

    # 3. Невалідний департамент -> контрольована помилка
    payload = json.loads(await _call_tool_text("get_headcount_metric", {"department": "UNKNOWN"}))
    assert payload["status"] == "error"
    print("PASS 3: get_headcount_metric(UNKNOWN)")

    # 4. Перевірка RLS
    payload = json.loads(await _call_tool_text("check_rls_scope", {"role": "dept_lead_it"}))
    assert payload["data"]["allowed_departments"] == ["IT"]
    print("PASS 4: check_rls_scope(dept_lead_it)")

    # 5. Пошук регламенту + валідація чернетки премії
    policy = json.loads(await _call_tool_text("search_hr_policy", {"query": "rls"}))
    assert "Row-Level Security" in policy["data"]["matches"][0]
    draft = json.loads(
        await _call_tool_text(
            "draft_bonus_adjustment",
            {"employee_id": "EMP-101", "amount_uah": 15000, "reason": "Квартальне виконання KPI"},
        )
    )
    assert draft["data"]["approval_status"] == "PENDING_HUMAN_APPROVAL"
    print("PASS 5: search_hr_policy & draft_bonus_adjustment")

    # 6. Resources
    resources = await mcp.list_resources()
    uris = {str(r.uri) for r in resources}
    assert "faq://hr-policies" in uris and "rls://matrix" in uris
    print("PASS 6: list_resources")

    # 7. Prompts
    prompts = await mcp.list_prompts()
    assert "hr_response_template" in {p.name for p in prompts}
    print("PASS 7: list_prompts")

    print("ALL 7 MCP ASYNC TESTS PASSED")


if __name__ == "__main__":
    asyncio.run(main())
