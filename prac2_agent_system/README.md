# Практичне завдання №2: HR Operations & Analytics MAS

Мультиагентна система для внутрішньої HR-аналітики та кадрових запитів у домені HR Operations & Analytics (Варіант 1). Проєкт реалізовано у спільному середовищі .venv312 (Python 3.12) з єдиною точкою входу run.py, кастомним FastMCP-сервером mcp_server.py, графом LangGraph з HITL, альтернативним координатором team_alt.py, guardrails та локальним/LangSmith tracing.

## 1. Архітектура та компоненти

- run.py — єдина точка входу (CLI): запуск mcp, langgraph (з параметрами --query, --approve-hitl/--reject-hitl, --employee-id, --amount, --reason), CrewAI-реалізації alt та test.
- mcp_server.py — кастомний FastMCP-сервер (hr-analytics-mcp, mcp<2 / mcp==1.30.0) з 4 інструментами:
  - get_headcount_metric — метрики headcount, turnover_pct, avg_tenure_months за департаментом (IT, HR, Retail).
  - check_rls_scope — перевірка дозволених департаментів за роллю (hr_analyst, dept_lead_it, guest).
  - search_hr_policy — пошук регламентів (бонус, звільнення, rls).
  - draft_bonus_adjustment — ризиковий інструмент під HITL (валідація суми та причини, статус PENDING_HUMAN_APPROVAL).
- graph_langgraph.py — LangGraph MAS (MemorySaver, interrupt/Command для HITL):
  - hr_supervisor — input guardrail та LLM structured routing з department-витягуванням.
  - policy_rag_agent — агент викликає MCP tool search_hr_policy через LangChain create_react_agent.
  - sql_metrics_agent — агент викликає MCP tools check_rls_scope і get_headcount_metric через MCP-клієнт.
  - compensation_agent — передає employee_id, amount_uah і reason у MCP tool draft_bonus_adjustment після approve/edit/reject.
- team_alt.py — реальна CrewAI-реалізація Agent + Task + Crew з tools hr_headcount і hr_policy_search та Gemini-маршрутизацією (`gemini-3.5-flash-lite`).
- guardrails.py — input injection detection, per-agent tool allowlist + валідація аргументів, output PII redaction (email, телефон, ІПН).
- tracing.py — підключення LangSmith (LANGCHAIN_TRACING_V2, LANGCHAIN_PROJECT=prac2-hr-mas, LANGCHAIN_WORKSPACE_ID) із fallback-записом у artifacts/langgraph_trace_sample.json і artifacts/crewai_trace_sample.json.
- dashboard.html — локальний dashboard для демонстрації тестів, MCP, маршрутизації LangGraph/CrewAI та HITL approve/reject; запускається через `python -m http.server 4173`.
- tests/test_prac2.py — модульні тести pytest (4 тести MCP tools + 3 тести guardrails).

## 2. Встановлення та запуск

cd ~/Documents/Agents-GoIT/prac2_agent_system
source /Users/valeriya/Desktop/GoIT/hw1_react_agent/.venv312/bin/activate
pip install -r requirements.txt

# Тести (зберігає вивід у artifacts/pytest_output.txt)
python run.py test

# LangGraph MAS: пауза на HITL, approve, reject або edit
python run.py langgraph --query "Підготуй премію для EMP-220 на 27500 грн за виконання кварталу" --employee-id EMP-220 --amount 27500 --reason "Виконання квартального плану"
python run.py langgraph --query "Підготуй премію для EMP-220 на 27500 грн" --approve-hitl --employee-id EMP-220 --amount 27500 --reason "Виконання квартального плану"
python run.py langgraph --query "Підготуй премію для EMP-220 на 27500 грн" --reject-hitl --employee-id EMP-220 --amount 27500 --reason "Виконання квартального плану"

# Перевірка Retail замість дефолтного IT
python run.py langgraph --query "Покажи headcount і turnover для Retail"

# Реальна CrewAI реалізація
python run.py alt --query "Покажи headcount і turnover для Retail"

# Окремий запуск FastMCP-сервера
python run.py mcp

## 3. Порівняльна таблиця підходів

| Критерій | LangGraph (graph_langgraph.py) | CrewAI (team_alt.py) |
| :--- | :--- | :--- |
| Кількість рядків коду | 196 | 91 |
| Розмір source, tokens (cl100k_base) | ~2046 | ~946 |
| Контроль стану та HITL | Високий (MemorySaver, interrupt/Command, approve/reject/edit) | Crew orchestration; HITL не є checkpoint-графом |
| Прозорість дебагу | LangSmith + artifacts/langgraph_trace_sample.json | LangSmith + artifacts/crewai_trace_sample.json |
| Маршрутизація | LLM structured supervisor, department із запиту | CrewAI supervisor/worker agents з LLM classification |
| Виклик tools | LangChain agents через langchain-mcp-adapters stdio | CrewAI tools поверх локальних FastMCP tool-функцій |

## 4. Результати перевірки та трасування

Для live-викликів встановіть змінні середовища:

```bash
export GOOGLE_API_KEY="..."
export GOOGLE_MODEL="gemini-3.5-flash-lite"
export LANGCHAIN_API_KEY="..."
export LANGCHAIN_TRACING_V2=true
export LANGCHAIN_PROJECT=prac2-hr-mas
export LANGCHAIN_WORKSPACE_ID="2e00e818-8cc4-4a9d-9654-54796da416d1"
```

Без API-ключа локальні MCP-тести й JSON guardrail-тести працюють; LangGraph/CrewAI LLM-вузли мають явну помилку конфігурації замість keyword-fallback. Проєкт налаштований на Gemini через GOOGLE_API_KEY та GOOGLE_MODEL.

pytest (7 passed in 0.35s):
- test_mcp_headcount — PASSED
- test_mcp_rls — PASSED
- test_mcp_policy — PASSED
- test_mcp_bonus_invalid — PASSED
- test_guard_injection — PASSED
- test_guard_allowlist — PASSED
- test_guard_pii — PASSED

Вивід pytest -v:
============================= test session starts ==============================
platform darwin -- Python 3.12.16, pytest-9.2.0, pluggy-1.7.0 -- /Users/valeriya/Desktop/GoIT/hw1_react_agent/.venv312/bin/python
cachedir: .pytest_cache
rootdir: /Users/valeriya/Documents/Agents-GoIT/prac2_agent_system
plugins: anyio-4.16.0, langsmith-0.18.3
collecting ... collected 7 items

tests/test_prac2.py::test_mcp_headcount PASSED                           [ 14%]
tests/test_prac2.py::test_mcp_rls PASSED                                 [ 28%]
tests/test_prac2.py::test_mcp_policy PASSED                              [ 42%]
tests/test_prac2.py::test_mcp_bonus_invalid PASSED                       [ 57%]
tests/test_prac2.py::test_guard_injection PASSED                         [ 71%]
tests/test_prac2.py::test_guard_allowlist PASSED                         [ 85%]
tests/test_prac2.py::test_guard_pii PASSED                               [100%]

============================== 7 passed in 0.35s ===============================

Фактичні trace-артефакти:
- `artifacts/langgraph_trace_sample.json` — live LangSmith trace LangGraph HITL: supervisor → compensation_agent, employee_id `EMP-220`, amount `27500`, reason `Виконання квартального плану`, action `approve`.
- `artifacts/crewai_trace_sample.json` — live CrewAI/Gemini trace для Retail: route `sql_metrics_agent`, worker виклик `hr_headcount`, результат `310 / 14.1% / 19.2 місяців`.
- Remote LangSmith project: `prac2-hr-mas`, workspace `2e00e818-8cc4-4a9d-9654-54796da416d1`. Remote trace підтверджено в UI LangSmith із вкладеними nodes `LangGraph → agent → call_model` та compensation/MCP-кроками.
- Dashboard: `http://127.0.0.1:4173/dashboard.html`; server запускається командою `cd prac2_agent_system && python -m http.server 4173`.

## 5. Аналітичні питання

- Чому для HR-аналітики критичний детермінований шар поруч із LLM? Метрики headcount, turnover і права доступу (RLS) не можуть залежати від генерації моделі. Усе, що стосується розрахунків і меж доступу, має жити в SQL/DWH/RLS та валідаторах, а LLM доцільно лишати для маршрутизації й пояснень.
- Чому HITL потрібен саме на draft_bonus_adjustment? Навіть мок-чернетка компенсації несе фінансовий і репутаційний ризик. Пауза перед вузлом compensation_agent і перевірка employee_id / amount_uah / reason не дають автоматизувати чутливі зміни без підтвердження.
- Які протокольні ризики MCP варто врахувати далі? При підключенні кількох MCP-серверів без жорсткої прив'язки інструмента до провайдера та перевірки версій зростає ризик колізій імен і підміни викликів (OWASP ASI03/ASI10), тому у production потрібні підписи, allowlist і трасування кожного span.