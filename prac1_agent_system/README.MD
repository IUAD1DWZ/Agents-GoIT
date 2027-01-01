# Практичне завдання №1: Агентна система підтримки E-commerce

Реалізація автономної агентної системи для домену **E-commerce Customer Support** на **LangGraph**, **LangChain**, **Google Gemini API**, **ChromaDB** та **SqliteSaver** у спільному віртуальному середовищі `.venv312` (Python 3.12).

## 1. Компоненти та архітектура

- **`core/tools.py`** — доменні інструменти з Pydantic v2 валідацією (`OrderInput`, `PaymentInput`, `RefundInput`, `TicketInput`) та єдиним JSON-контрактом відповіді `{"status": "ok/error", "data/error": ...}`: `check_order_status`, `check_payment`, `process_refund`, `create_support_ticket`.
- **`core/safety.py`** — захисні механізми `SafetyGuard` (`max_steps=10`, `timeout_sec=120.0`, детекція повторних викликів інструментів).
- **`core/logger.py`** — `TrajectoryLogger` для запису траєкторії виконання у JSON-файл (`trajectory.json`).
- **`knowledge.py`** — Agentic RAG на базі `ChromaDB` (`ecommerce_support_kb`, 9 документів, інструмент `search_knowledge`).
- **`react_agent.py`** — ReAct-граф у LangGraph з циклом `llm -> tools -> llm`, нормалізацією тексту відповідей Gemini та логуванням кроків.
- **`plan_execute.py`** — Plan-and-Execute граф (`planner -> executor -> replanner -> refund_node`) з `Plan` і `ReplanDecision`, вкладеним ReAct-executor, `SqliteSaver` (`agent_state.db`) та `interrupt_before=["refund_node"]`.
- **`tests/test_agent.py`** — набір тестів `pytest` (валідація схем, JSON-контракт tools, `SafetyGuard`, мок-цикл ReAct).

## 2. Запуск та перевірка

cd ~/Documents/Agents-GoIT/prac1_agent_system
source /Users/valeriya/Desktop/GoIT/hw1_react_agent/.venv312/bin/activate
PYTHONPATH=. pytest -v | tee pytest_output.txt

## 3. Результати тестування та траєкторія

- **Тести (`pytest_output.txt`):** пройдено **9 із 9 тестів** (`9 passed`), включно з валідацією Pydantic-схем, контрактом інструментів, детекцією циклів і мок-циклом ReAct.
- **Траєкторія (`trajectory.json`):** містить 5 етапів (`query` -> `llm_step` -> `tool_result` -> `llm_step` -> `final`) із викликом `check_order_status(order_id="ORD-12345")` та фінальним кроком `steps: 2`. Зафіксований файл отримано під час мок-прогону `test_react_cycle_mocked` (без витрат квоти Gemini API).
- **Примітка щодо відповіді:** у мок-сценарії фінальна відповідь (`Замовлення ORD-12345 відправлено.`) не розгортає деталі `delay_reason` та `eta_days: 2` з payload інструмента — для реального прогону з LLM це варто враховувати під час аналізу якості.