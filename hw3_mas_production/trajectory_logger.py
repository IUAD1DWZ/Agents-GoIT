from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class TrajectoryLogger:
    """Логер траєкторії MAS з полем agent_name для post-mortem аналізу."""

    output_path: Path = Path("trajectory.json")
    events: list[dict[str, Any]] = field(default_factory=list)

    def log(
        self,
        agent_name: str,
        node: str,
        action: str,
        output: str,
        thread_id: str = "default",
        tools: list[str] | None = None,
    ) -> dict[str, Any]:
        record = {
            "thread_id": thread_id,
            "agent_name": agent_name,
            "node": node,
            "action": action[:240],
            "output": output[:400],
            "tools": tools or [],
            "timestamp": time.time(),
        }
        self.events.append(record)
        return record

    def save(self) -> Path:
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.output_path.write_text(
            json.dumps({"events": self.events}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return self.output_path
