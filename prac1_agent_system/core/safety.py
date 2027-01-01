from __future__ import annotations

import json
import time
from dataclasses import dataclass, field


@dataclass
class SafetyGuard:
    """Захисні механізми ReAct-циклу: ліміт кроків, таймаут і детекція повторів."""

    max_steps: int = 10
    timeout_sec: float = 120.0
    max_repeats: int = 2
    start_time: float = field(default_factory=time.monotonic)
    steps_used: int = 0
    seen_calls: dict[str, int] = field(default_factory=dict)

    def check_timeout(self) -> None:
        """Перевіряє, чи не перевищено ліміт часу виконання."""
        elapsed = time.monotonic() - self.start_time
        if elapsed > self.timeout_sec:
            raise TimeoutError(f"Перевищено таймаут виконання агента ({self.timeout_sec} с)")

    def record_step(self) -> None:
        """Фіксує крок і перевіряє max_steps."""
        self.check_timeout()
        self.steps_used += 1
        if self.steps_used > self.max_steps:
            raise RuntimeError(f"Досягнуто ліміт кроків max_steps={self.max_steps}")

    def allow_tool_call(self, tool_name: str, args: dict) -> tuple[bool, str]:
        """Виявляє зациклення однакових викликів інструментів."""
        sig = f"{tool_name}:{json.dumps(args, sort_keys=True, ensure_ascii=False)}"
        count = self.seen_calls.get(sig, 0) + 1
        self.seen_calls[sig] = count
        if count > self.max_repeats:
            return False, f"Виявлено повторний виклик {sig} ({count} разів)"
        return True, "ok"
