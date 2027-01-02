# Практичне завдання №1: Агентна система підтримки E-commerce

Реалізація автономної агентної системи для домену **E-commerce Customer Support** на **LangGraph**, **LangChain**, **Google Gemini API**, **ChromaDB** та **SqliteSaver** у локальному віртуальному середовищі Python 3.12.

## 1. Компоненти та архітектура

- **`core/tools.py`** — доменні інструменти з Pydantic v2 валідацією (`OrderInput`, `PaymentInput`, `RefundInput`, `TicketInput`) та єдиним JSON-контрактом відповіді `{"status": "ok/error", "data/error": ...}`: `check_order_status`, `check_payment`, `process_refund`, `create_support_ticket`.
- **`core/safety.py`** — захисні механізми `SafetyGuard` (`max_steps=10`, `timeout_sec=120.0`, детекція повторних викликів інструментів).
- **`core/logger.py`** — `TrajectoryLogger` для запису траєкторії виконання у JSON-файл (`trajectory.json`).
- **`knowledge.py`** — Agentic RAG на базі `ChromaDB` (`ecommerce_support_kb`, 9 документів, інструмент `search_knowledge`).
- **`react_agent.py`** — ReAct-граф у LangGraph з циклом `llm -> tools -> llm`, нормалізацією тексту відповідей Gemini та логуванням кроків.
- **`plan_execute.py`** — Plan-and-Execute граф (`planner -> executor -> replanner -> refund_node`) з `Plan` і `ReplanDecision`, вкладеним ReAct-executor, `SqliteSaver` (`agent_state.db`) та `interrupt_before=["refund_node"]`.
- **`tests/test_agent.py`** — набір тестів `pytest` (валідація схем, JSON-контракт tools, `SafetyGuard`, мок-цикл ReAct).

## 2. Запуск та перевірка

cd prac1_agent_system
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
export GOOGLE_API_KEY="ваш_ключ_Gemini"
export GEMINI_MODEL="gemini-3.5-flash-lite"
PYTHONPATH=..:. pytest -v | tee pytest_output.txt

# Реальний ReAct-запит і траєкторія
python react_agent.py --query "Перевір замовлення ORD-12345"
python react_agent.py --query "Які правила повернення товару належної якості?"

# Plan-and-Execute з HITL pause/approve/reject
python plan_execute.py --query "Поверни кошти за ORD-12345 через затримку доставки" --order-id ORD-12345 --amount 1500 --reason "Затримка доставки понад 2 робочі дні"
python plan_execute.py --query "Поверни кошти за ORD-12345" --approve-hitl --order-id ORD-12345 --amount 1500 --reason "Затримка доставки понад 2 робочі дні"
python plan_execute.py --query "Поверни кошти за ORD-12345" --reject-hitl --order-id ORD-12345 --amount 1500 --reason "Затримка доставки понад 2 робочі дні"

# Checkpointer: два запити з одним thread_id
PYTHONPATH=..:. python - <<'PY'
from plan_execute import run_checkpointer_demo
import json
out = run_checkpointer_demo(thread_id="prac1-second-request")
print(json.dumps({
    "thread_id": out["thread_id"],
    "snapshot_next": out["snapshot"]["next"],
    "message_count": len(out["snapshot"]["values"].get("messages", [])),
}, ensure_ascii=False, indent=2))
PY

## 3. Результати тестування та траєкторія

- **Тести (`pytest_output.txt`):** пройдено **9 із 9 тестів** (`9 passed`), включно з валідацією Pydantic-схем, контрактом інструментів, детекцією циклів і мок-циклом ReAct.
- **Траєкторії реальних запусків:** `trajectory_order.json` — конкретне замовлення через `check_order_status`; `trajectory_rag.json` — довідковий запит через `search_knowledge`; `trajectory_refund_approve.json` і `trajectory_refund_reject.json` — реальні HITL approve/reject сценарії. Поточний `trajectory.json` містить останній live-запуск.
## 4. Приклади запитів і відповідей

- Довідковий запит: «Які правила повернення товару належної якості?» → викликається `search_knowledge`, і агент повертає правило 14 календарних днів за умови збереження товарного вигляду, пломб і чеку.
- Конкретне замовлення: «Перевір статус ORD-12345» → викликається `check_order_status`; пошук у ChromaDB не потрібен. Відповідь: `shipped`, затримка в сортувальному вузлі, ETA 2 дні.
- Plan-and-Execute: запит про повернення коштів формує план. Ліміт виконання перевіряється окремим `SafetyGuard` для кожного кроку, replanner обирає `continue/replan/finish`. `process_refund` викликається тільки в `refund_node` після HITL approve. Reject завершує сценарій без виклику refund.
- HITL approve: `ORD-12345`, `1500 UAH`, reason `Затримка доставки понад 2 робочі дні` → `refund_id: REF-ORD-12345`, status `processed_draft`.
- HITL reject: той самий сценарій завершується `HITL: refund відхилено` і не викликає `process_refund`.
- Checkpointer: два запити виконуються з одним `thread_id`; `get_state()` повертає останній snapshot із `next=[]` і історією обох запитів. Planner завжди бере останній HumanMessage, а не `messages[0]`.
