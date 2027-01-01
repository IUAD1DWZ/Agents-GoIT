from __future__ import annotations

import json, os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

def configure_tracing(project_name: str = "prac2-hr-mas") -> dict[str, Any]:
    key = os.getenv("LANGCHAIN_API_KEY") or os.getenv("LANGSMITH_API_KEY")
    if key:
        os.environ.setdefault("LANGCHAIN_TRACING_V2", "true")
        os.environ.setdefault("LANGCHAIN_PROJECT", project_name)
        return {"enabled": True, "provider": "langsmith", "project": project_name}
    return {"enabled": False, "provider": "local_json", "project": project_name}

def save_trace_sample(events: list[dict[str, Any]], path: str = "artifacts/trace_sample.json") -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"generated_at": datetime.now(timezone.utc).isoformat(), "events": events}, ensure_ascii=False, indent=2), encoding="utf-8")
    return p
