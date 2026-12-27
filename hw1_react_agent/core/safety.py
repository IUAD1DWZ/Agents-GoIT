# core/safety.py
"""
Захисні механізми агента: max_steps, timeout та детекція зациклення.
"""

import hashlib
import time
from typing import Any

MAX_STEPS = 10
TIMEOUT_SECONDS = 60


def is_timeout(start_time: float, timeout_seconds: float = TIMEOUT_SECONDS) -> bool:
    """Перевіряє, чи перевищено ліміт часу виконання."""
    return (time.monotonic() - start_time) >= timeout_seconds


class LoopDetector:
    """Виявляє повторювані виклики одного й того самого tool з однаковими аргументами."""

    def __init__(self, max_repeats: int = 3):
        self.max_repeats = max_repeats
        self.recent_calls: list[str] = []

    def check(self, tool_name: str, args: dict[str, Any]) -> bool:
        """Повертає True, якщо останні max_repeats викликів ідентичні."""
        payload = f"{tool_name}:{sorted(args.items())}"
        call_hash = hashlib.md5(payload.encode("utf-8")).hexdigest()
        self.recent_calls.append(call_hash)

        if len(self.recent_calls) >= self.max_repeats:
            last_n = self.recent_calls[-self.max_repeats:]
            if len(set(last_n)) == 1:
                return True
        return False

    def reset(self) -> None:
        self.recent_calls.clear()


if __name__ == "__main__":
    detector = LoopDetector(max_repeats=3)
    assert detector.check("check_order_status", {"order_id": "ORD-12345"}) is False
    assert detector.check("check_order_status", {"order_id": "ORD-12345"}) is False
    assert detector.check("check_order_status", {"order_id": "ORD-12345"}) is True
    print("Safety self-test passed.")