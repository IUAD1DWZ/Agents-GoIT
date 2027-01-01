from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from mcp_server import check_rls_scope, draft_bonus_adjustment, get_headcount_metric, search_hr_policy


class RouteDecision(BaseModel):
    """Рішення supervisor-вузла щодо маршрутизації HR-запиту."""

    action: Literal["sql_metrics_agent", "policy_rag_agent", "compensation_agent"] = Field(
        description="Цільовий агент для обробки запиту"
    )
    reasoning: str = Field(description="Коротке обґрунтування вибору")


class HeadcountInput(BaseModel):
    department: str = Field(min_length=2, description="Назва департаменту: IT, HR, Retail")


class BonusDraftInput(BaseModel):
    employee_id: str = Field(pattern=r"^EMP-\d+$", description="ID у форматі EMP-XXX")
    amount_uah: float = Field(gt=0, le=500_000, description="Сума премії в UAH")
    reason: str = Field(min_length=5, description="Причина перегляду премії")


def search_chroma_knowledge(query: str, persist_dir: str = "./chroma_db") -> str:
    """Agentic RAG з ChromaDB (з безпечним fallback на регламенти MCP)."""
    docs = [
        ("rls_policy", "Доступ до персональних зарплат обмежений RLS у DWH та Power BI."),
        ("bonus_policy", "Перегляд премій відбувається щокварталу після погодження HRD та HITL."),
        ("offboarding", "Звільнення потребує обхідного листа та звірки табеля за 2 тижні."),
    ]
    try:
        import chromadb

        client = chromadb.PersistentClient(path=persist_dir)
        col = client.get_or_create_collection(name="hr_knowledge")
        if col.count() == 0:
            col.add(
                ids=[d[0] for d in docs],
                documents=[d[1] for d in docs],
                metadatas=[{"source": "hr_kb"} for _ in docs],
            )
        res = col.query(query_texts=[query], n_results=2)
        hits = [item for sub in res.get("documents", []) for item in sub]
        if hits:
            return " | ".join(hits)
    except Exception:
        pass

    return search_hr_policy(query)


def run_legacy_metric(department: str, role: str = "hr_analyst") -> str:
    parsed = HeadcountInput(department=department)
    rls = check_rls_scope(role)
    metric = get_headcount_metric(parsed.department)
    return f"RLS={rls} | METRIC={metric}"


def run_legacy_bonus_draft(employee_id: str, amount_uah: float, reason: str) -> str:
    parsed = BonusDraftInput(employee_id=employee_id, amount_uah=amount_uah, reason=reason)
    return draft_bonus_adjustment(parsed.employee_id, parsed.amount_uah, parsed.reason)
