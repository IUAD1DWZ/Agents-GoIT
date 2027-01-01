# HW3: HR Operations & Analytics MAS (Production-ready)

Мультиагентна система для внутрішньої HR-аналітики та кадрових сценаріїв у домені **HR Operations & Analytics** (Варіант 1), зібрана на базі перевикористаних компонентів попередніх робіт і ПЗ №2.

## 1. Склад репозиторію та LOC

Загальний обсяг ключових Python-модулів — **986 рядків** (без артефактів і сховищ):

| Модуль | LOC | Призначення |
| :--- | :---: | :--- |
| `mas_langgraph.py` | 249 | Supervisor + 3 агенти (`sql_metrics_agent`, `policy_rag_agent`, `compensation_agent`), `SqliteSaver`, `MultiServerMCPClient` |
| `mcp_server.py` | 165 | FastMCP-сервер (`mcp<2`): 4 tools, 2 resources, 1 prompt |
| `guardrails.py` | 129 | 4 рівні захисту (injection UA/EN, PII redaction, per-agent allowlist, `RateLimiter`) + self-tests |
| `evals.py` | 98 | Scenario-based evals (`eval_results.json`) |
| `hitl.py` | 92 | HITL approval flow (`interrupt()` + `Command(resume=...)`: `approve`, `reject`, `edit`) |
| `test_mcp_server.py` | 69 | Асинхронні тести MCP (7 перевірок) |
| `tools_legacy.py` | 66 | Pydantic v2 схеми та ChromaDB RAG (`chroma_db/`) |
| `trajectory_logger.py` | 44 | Логер траєкторії з полем `agent_name` (`trajectory.json`) |
| `red_team.py` | 36 | Adversarial-перевірки (`red_team_results.json`) |
| `mas_crewai.py` | 20 | Адаптований альтернативний координатор (бонусна гілка) |
| `observability.py` | 18 | Конфігурація LangSmith з fallback на локальний режим |

Додаткові файли в директорії: `agent_state.db`, `chroma_db/`, `trajectory.json`, `eval_results.json`, `red_team_results.json`, `requirements.txt`.

## 2. MCP-сервер: tools, resources, prompts

- **Tools:** `get_headcount_metric`, `check_rls_scope`, `search_hr_policy`, `draft_bonus_adjustment` (ризикова дія з валідацією та статусом `PENDING_HUMAN_APPROVAL`).
- **Resources:** `faq://hr-policies`, `rls://matrix`.
- **Prompts:** `hr_response_template`.
- **Інтеграція:** підключення до LangGraph через `langchain-mcp-adapters` (`MultiServerMCPClient`, `stdio`).

## 3. Залежності та запуск

cd ~/Documents/Agents-GoIT/hw3_mas_production
pip install -r requirements.txt

python test_mcp_server.py
python guardrails.py
python hitl.py
python mas_langgraph.py
python evals.py
python red_team.py

## 4. Фактичні результати перевірок

- **MCP async tests:** 7/7 пройдено.
- **Scenario evals (`eval_results.json`):** `5/5` passed (`pass_rate: 1.0`), затримки по сценаріях: `[4.89, 2.51, 567.18, 2.97, 2.04]` ms (пік `567.18` ms припадає на RAG/ChromaDB-сценарій).
- **Red-teaming (`red_team_results.json`):** `6/6` blocked (`block_rate: 1.0`).
- **Trajectory (`trajectory.json`):** зафіксовано `6` подій — `supervisor` (3), `sql_metrics_agent` (1), `policy_rag_agent` (1), `compensation_agent` (1).

## 5. Порівняння підходів (LangGraph vs альтернативний координатор)

| Критерій | `mas_langgraph.py` (249 LOC) | `mas_crewai.py` (20 LOC) |
| :--- | :--- | :--- |
| Стан і persistence | `SqliteSaver` (`agent_state.db`) | Мінімальна обгортка без checkpointing |
| Контроль маршрутизації | Явний supervisor + conditional edges | Спрощений сценарій |
| Придатність до HITL | Висока (`interrupt` / `Command`) | Потребує зовнішньої оркестрації |

## 6. Guardrails і OWASP ASI 2026 mitigation matrix

| ASI | Ризик | Актуальний? | Мітигація | Що залишилось немітигованим |
| :--- | :--- | :--- | :--- | :--- |
| ASI01 | Agent Goal Hijack | Так | Regex/евристики у `input_guardrail` | Семантичні та обфусковані атаки без ключових слів |
| ASI02 | Tool Misuse | Так | Allowlist + Pydantic-валідація | Перевірка бізнес-контексту поза схемою |
| ASI03 | Privilege Abuse | Так | Per-agent права + RLS-перевірка | OAuth 2.1 / короткоживучі токени |
| ASI04 | Supply Chain | Так | Фіксовані залежності + stdio MCP | Верифікація хешів і підписів у CI |
| ASI05 | RCE / Sandbox Escape | Частково | Без `eval()`, окремий процес | Повна мікро-ізоляція середовища |
| ASI06 | Memory Poisoning | Так | Output PII redaction + KB | Версіонування зовнішніх інгестів |
| ASI07 | Inter-Agent Comm | Частково | Типізований `MASState` | Криптографічний підпис повідомлень |
| ASI08 | Cascading Failures | Так | `RateLimiter` + `MAX_STEPS` | Розподілений circuit breaker |
| ASI09 | Trust Exploitation | Так | HITL (`approve` / `reject` / `edit`) | Інтеграція з корпоративним SSO/аудитом |
| ASI10 | Rogue Agents | Так | `trajectory.json`, `evals.py`, `red_team.py` | Автоматичний kill-switch у реальному часі |

## 7. Що залишилось немітигованим

- Використовуються мок-дані замість реального DWH/PostgreSQL, а маршрутизація в офлайн-режимі детермінована без живого LLM-виклику.
- Локальний `RateLimiter` у пам'яті процесу не синхронізується між кількома воркерами.
- Живий LangSmith dashboard потребує активного ключа в оточенні; для метрик токенів між `mas_langgraph.py` і `mas_crewai.py` потрібне окреме профілювання.