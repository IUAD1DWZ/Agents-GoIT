# Домашнє завдання №2: Plan-and-Execute з memory, Agentic RAG та HITL

Агент клієнтської підтримки для домену **E-commerce** (перевірка замовлень `ORD-12345`, оплат `PAY-12345`, пошук правил у базі знань та оформлення чернеток повернень `process_refund`), побудований на **LangGraph**, **LangChain**, **Google Gemini API**, **ChromaDB** та **SqliteSaver**. Проєкт перевикористовує напрацювання з ДЗ №1 (`core/tools.py`) та спільне віртуальне середовище `.venv312` (Python 3.12).

## 1. Архітектура

Граф реалізує цикл **Plan-and-Execute** з трьома вузлами та умовним переходом після перепланування:

`START` → `planner` → `executor` → `replanner` → (`executor` або `END`)

- **`planner`**: формує структурований план виконання (`Plan`: `goal`, `steps`) через `with_structured_output`.
- **`executor`**: виконує один поточний крок плану з викликом інструментів (`check_order_status`, `check_payment`, `search_knowledge`, `process_refund`). Перед ризиковим інструментом `process_refund` викликає `interrupt()` і чекає на `Command(resume=...)`.
- **`replanner`**: аналізує проміжні результати та повертає `ReplanDecision` (`continue`, `replan`, `finish`, опціонально `updated_steps`).

### Persistence та незалежні сесії
- Чекпоінтер `SqliteSaver` підключений до файлу **`agent_state.db`** (`sqlite3.connect(..., check_same_thread=False)`), що забезпечує збереження стану між запусками та паузами на `interrupt()`.
- Різні `thread_id` (`session-a`, `session-b`, `hitl-approve`, `hitl-reject`, `hitl-edit`) ведуть незалежну історію станів.

## 2. База знань (Agentic RAG)

- Колекція **`ecommerce_support_kb`** у персистентному сховищі **`./chroma_db`** (`chromadb.PersistentClient`).
- Містить **9 змістовних документів** про строки доставки, право на повернення при затримці >2 робочих днів, 14-денне повернення, зарахування коштів, статуси `processing`/`shipped`, оплату, HITL-вимоги для ризикових повернень, пошкоджений товар і гарантію.
- Інструмент **`search_knowledge(query)`** повертає топ-3 релевантні документи. Агент самостійно обирає його для довідкових запитів і політик, а `check_order_status` / `check_payment` — для перевірки конкретних ідентифікаторів.

## 3. Ризиковий tool та HITL flow

- Ризикова дія: **`process_refund`** (оформлення чернетки повернення `REF-ORD-12345`).
- Перед виконанням граф зупиняється через `interrupt()` і передає назву інструменту, параметри та підказку щодо варіантів відновлення:
  - **approve** (`{"approved": True}`) — інструмент виконується з переданими аргументами.
  - **reject** (`{"approved": False, "reason": "..."}`) — інструмент не виконується, у результатах фіксується відмова оператора.
  - **edit** (`{"approved": True, "edited_args": {...}}`) — аргументи (наприклад, `reason`) оновлюються перед викликом інструменту.

## 4. Структура проєкту

- `core/__init__.py`, `core/tools.py` — перевикористані інструменти та Pydantic-схеми з ДЗ №1
- `knowledge.py` — ініціалізація ChromaDB (`ecommerce_support_kb`, 9 документів) та `search_knowledge`
- `plan_execute.py` — `Plan`, `ReplanDecision`, `PlanExecuteState`, вузли графа, HITL-перехоплення та `build_app()`
- `hitl.py` — сценарії persistence, незалежних `thread_id` та HITL (`approve`, `reject`, `edit`) з CLI-прапорцями
- `requirements.txt` — залежності проєкту
- `agent_state.db` — SQLite-файл чекпоінтера `SqliteSaver`
- `chroma_db/` — локальне персистентне сховище векторної бази (генерується при запуску)

## 5. Інструкція запуску

```bash
cd ~/Documents/Agents-GoIT/hw2_plan_execute
source /Users/valeriya/Desktop/GoIT/hw1_react_agent/.venv312/bin/activate


## 6. Результати та аналіз

| Сценарій / Thread ID | Поведінка / Результат |
| :--- | :--- |
| `session-a` / `session-b` | Незалежні сесії в `agent_state.db`; `session-a` звертається до `search_knowledge`, `session-b` перевіряє `PAY-12345` і `ORD-12345`. |
| `hitl-approve` | Зупинка на `interrupt()` перед `process_refund`, після resume виконано повернення `REF-ORD-12345` (`status: "processed_draft"`). |
| `hitl-reject` | Зупинка на `interrupt()`, `process_refund` не викликано, зафіксовано `ВІДХИЛЕНО оператором`. |
| `hitl-edit` | Зупинка на `interrupt()`, підмінено `reason` через `edited_args`, виконано `process_refund` з оновленою причиною. |

### Обмеження та висновки

- Безкоштовний тариф Gemini API (`429 RESOURCE_EXHAUSTED`, 15 запитів/хв) обмежує одночасний запуск усіх сценаріїв — тому в `hitl.py` додано `--only`, `--sleep` і `--wait-429`.
- У `executor_node` додано нормалізацію текстових блоків відповіді Gemini, щоб у `results` не потрапляли службові метадані (`extras.signature`).
- Для фінального тестування `persistence` доцільно запускати на чистому `thread_id` з чіткими ідентифікаторами `ORD-12345` / `PAY-12345`, щоб уникнути зайвих запитів уточнення формату.