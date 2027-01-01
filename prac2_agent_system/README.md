# Практичне завдання №2: HR Operations & Analytics MAS

Мультиагентна система для внутрішньої HR-аналітики та кадрових запитів у домені HR Operations & Analytics (Варіант 1). Проєкт реалізовано у спільному середовищі .venv312 (Python 3.12) з єдиною точкою входу run.py, кастомним FastMCP-сервером mcp_server.py, графом LangGraph з HITL, альтернативним координатором team_alt.py, guardrails та локальним/LangSmith tracing.

## 1. Архітектура та компоненти

- run.py — єдина точка входу (CLI): запуск mcp, langgraph (з параметрами --query, --approve-hitl, --employee-id, --amount, --reason), alt та test.
- mcp_server.py — кастомний FastMCP-сервер (hr-analytics-mcp, mcp<2 / mcp==1.30.0) з 4 інструментами:
  - get_headcount_metric — метрики headcount, turnover_pct, avg_tenure_months за департаментом (IT, HR, Retail).
  - check_rls_scope — перевірка дозволених департаментів за роллю (hr_analyst, dept_lead_it, guest).
  - search_hr_policy — пошук регламентів (бонус, звільнення, rls).
  - draft_bonus_adjustment — ризиковий інструмент під HITL (валідація суми та причини, статус PENDING_HUMAN_APPROVAL).
- graph_langgraph.py — LangGraph MAS (MemorySaver, interrupt_before=["compensation_agent"]):
  - hr_supervisor — input guardrail та маршрутизація.
  - policy_rag_agent — пошук HR-регламентів.
  - sql_metrics_agent — перевірка RLS і вибірка метрик.
  - compensation_agent — формування чернетки премії після підтвердження людини.
- team_alt.py — альтернативний координатор у стилі CrewAI для зіставлення сценаріїв.
- guardrails.py — input injection detection, per-agent tool allowlist + валідація аргументів, output PII redaction (email, телефон, ІПН).
- tracing.py — підключення LangSmith (LANGCHAIN_TRACING_V2, LANGCHAIN_PROJECT=prac2-hr-mas) із fallback-записом у artifacts/trace_sample.json.
- tests/test_prac2.py — модульні тести pytest (4 тести MCP tools + 3 тести guardrails).

## 2. Встановлення та запуск

cd ~/Documents/Agents-GoIT/prac2_agent_system
source /Users/valeriya/Desktop/GoIT/hw1_react_agent/.venv312/bin/activate
pip install -r requirements.txt

# Тести (зберігає вивід у artifacts/pytest_output.txt)
python run.py test

# LangGraph MAS: пауза на HITL та підтвердження
python run.py langgraph --query "Підготуй чернетку премії"
python run.py langgraph --query "Підготуй чернетку премії" --approve-hitl

# Альтернативний координатор
python run.py alt --query "Покажи headcount для IT"

# Окремий запуск FastMCP-сервера
python run.py mcp

## 3. Порівняльна таблиця підходів

| Критерій | LangGraph (graph_langgraph.py) | CrewAI-style (team_alt.py) |
| :--- | :--- | :--- |
| Контроль стану та HITL | Високий (MemorySaver, interrupt_before) | Базовий (залежить від обв'язки координатора) |
| Прозорість дебагу | Явні вузли графа й послідовний лог у trace_sample.json | Швидкий старт, менше контролю переходів |
| Гнучкість маршрутизації | Висока (умовні ребра, повторний запуск стану) | Середня (лінійніший сценарний потік) |
| Накладні витрати / складність | Вища через стан і checkpointing | Нижча для простих запитів |

## 4. Результати перевірки та трасування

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

Фрагмент artifacts/trace_sample.json:
{
  "generated_at": "2027-01-01T15:50:20.903384+00:00",
  "events": [
    {
      "tracing": {
        "enabled": false,
        "provider": "local_json",
        "project": "prac2-hr-mas"
      }
    },
    {
      "node": "hr_supervisor",
      "route": "compensation_agent"
    },
    {
      "node": "compensation_agent",
      "raw": "{\"status\": \"ok\", \"data\": {\"employee_id\": \"EMP-101\", \"amount_uah\": 15000.0, \"reason\": \"Квартальне виконання KPI\", \"approval_status\": \"PENDING_HUMAN_APPROVAL\"}}"
    }
  ]
}

## 5. Аналітичні питання

- Чому для HR-аналітики критичний детермінований шар поруч із LLM? Метрики headcount, turnover і права доступу (RLS) не можуть залежати від генерації моделі. Усе, що стосується розрахунків і меж доступу, має жити в SQL/DWH/RLS та валідаторах, а LLM доцільно лишати для маршрутизації й пояснень.
- Чому HITL потрібен саме на draft_bonus_adjustment? Навіть мок-чернетка компенсації несе фінансовий і репутаційний ризик. Пауза перед вузлом compensation_agent і перевірка employee_id / amount_uah / reason не дають автоматизувати чутливі зміни без підтвердження.
- Які протокольні ризики MCP варто врахувати далі? При підключенні кількох MCP-серверів без жорсткої прив'язки інструмента до провайдера та перевірки версій зростає ризик колізій імен і підміни викликів (OWASP ASI03/ASI10), тому у production потрібні підписи, allowlist і трасування кожного span.