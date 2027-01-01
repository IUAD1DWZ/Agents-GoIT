# HW3: HR Operations & Analytics MAS (Production-ready)

Мультиагентна система у домені **HR Operations & Analytics** з перевикористанням компонентів ДЗ1/ДЗ2 та ПЗ №2.

## OWASP Top 10 for Agentic Applications 2026 (ASI01-ASI10)
| ASI | Ризик | Актуальний? | Мітигація | Що залишилось немітигованим |
| :--- | :--- | :--- | :--- | :--- |
| ASI01 | Agent Goal Hijack | Так | Regex/евристики у `input_guardrail` | Семантичні/обфусковані атаки без ключових слів |
| ASI02 | Tool Misuse | Так | Allowlist + Pydantic-валідація | Перевірка бізнес-контексту поза схемою |
| ASI03 | Privilege Abuse | Так | Per-agent права + RLS-перевірка | OAuth 2.1 / короткоживучі токени |
| ASI04 | Supply Chain | Так | Фіксовані залежності + stdio MCP | Підпис артефактів і верифікація хешів у CI |
| ASI05 | RCE / Sandbox Escape | Частково | Без `eval()`, ізольований процес | Повна мікро-ізоляція (gVisor/Firecracker) |
| ASI06 | Memory Poisoning | Так | Output PII redaction + KB | Версіонування зовнішніх інгестів |
| ASI07 | Inter-Agent Comm | Частково | Типізований `MASState` | Криптографічний підпис повідомлень |
| ASI08 | Cascading Failures | Так | `RateLimiter` + `MAX_STEPS` | Розподілений circuit breaker у Redis |
| ASI09 | Trust Exploitation | Так | HITL (`approve`/`reject`/`edit`) | Інтеграція з корпоративним SSO/аудитом |
| ASI10 | Rogue Agents | Так | `trajectory.json`, `evals.py`, `red_team.py` | Автоматичний kill-switch у реальному часі |

## Що залишилось немітигованим
- Використовуються мок-дані замість реального DWH/PostgreSQL та без живого LLM-виклику в офлайн-режимі (маршрутизація детермінована).
- Локальний `RateLimiter` у пам'яті процесу не синхронізується між воркерами.
- Для живого LangSmith dashboard потрібен активний `LANGSMITH_API_KEY` у `.env`.

## Запуск і перевірка
1. `python test_mcp_server.py`
2. `python guardrails.py`
3. `python hitl.py`
4. `python mas_langgraph.py`
5. `python evals.py`
6. `python red_team.py`
