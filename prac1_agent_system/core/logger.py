from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class TrajectoryLogger:
    """Зберігає траєкторію виконання агента у JSON-файл."""

    def __init__(self, path: str = "trajectory.json") -> None:
        self.path = Path(path)
        self.events: list[dict[str, Any]] = []

    def log(self, stage: str, payload: dict[str, Any]) -> None:
        """Додає подію з міткою часу."""
        self.events.append(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "stage": stage,
                "payload": payload,
            }
        )

    def save(self) -> Path:
        """Записує траєкторію на диск."""
        self.path.write_text(
            json.dumps(self.events, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return self.path