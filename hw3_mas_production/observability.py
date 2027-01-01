from __future__ import annotations

import os
from dotenv import load_dotenv

load_dotenv()


def configure_observability(project: str = "hw3-mas-hr") -> dict[str, object]:
    """Налаштовує LangSmith tracing за змінними оточення (з безпечним fallback)."""
    enabled = os.getenv("LANGSMITH_TRACING", "false").lower() == "true"
    api_key = os.getenv("LANGSMITH_API_KEY", "").strip()
    proj = os.getenv("LANGSMITH_PROJECT", project).strip() or project
    if enabled and api_key:
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ["LANGCHAIN_PROJECT"] = proj
        return {"enabled": True, "provider": "langsmith", "project": proj}
    return {"enabled": False, "provider": "local_json", "project": proj}
