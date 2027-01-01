# core/logger.py
"""
Логування траєкторії виконання агента у JSON.
Сумісний з ДЗ1 (один агент) та ФП (MAS через поле agent_name).
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any


class TrajectoryLogger:
    """Записує кожен крок роботи графа у структурований JSON."""

    def __init__(self, session_id: str = "hw1-default"):
        self.session_id = session_id
        self.steps: list[dict[str, Any]] = []
        self.start_time = time.monotonic()

    def log_step(
        self,
        step_number: int,
        node_name: str,
        input_data: Any,
        output_data: Any,
        tool_calls: list[str] | None = None,
        agent_name: str = "react_agent",
        duration_ms: int | None = None,
    ) -> None:
        elapsed_ms = int((time.monotonic() - self.start_time) * 1000)
        self.steps.append({
            "step_number": step_number,
            "node_name": node_name,
            "agent_name": agent_name,
            "input": str(input_data)[:500],
            "output": str(output_data)[:500],
            "tool_calls": tool_calls or [],
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
            "duration_ms": duration_ms if duration_ms is not None else elapsed_ms,
        })

    def save(self, filepath: str = "trajectory.json") -> None:
        payload = {
            "session_id": self.session_id,
            "total_steps": len(self.steps),
            "total_time_ms": int((time.monotonic() - self.start_time) * 1000),
            "trajectory": self.steps,
        }
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print(f"Trajectory saved: {filepath} ({len(self.steps)} steps)")