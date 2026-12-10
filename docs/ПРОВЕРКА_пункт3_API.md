# Инструкция: проверка п.3 (API-запрос)

Домашнее задание, п.3: **заменить заглушку на реальный `GET`-запрос к открытому
API и обеспечить корректную обработку ответа.**

Реализация — инструмент агента `get_random_cat_fact` в `rag_agent.py`. Он делает
`GET` к `https://catfact.ninja/fact`, читает JSON-поле `fact`, повторяет запрос
при сбоях (`API_MAX_RETRIES`) и возвращает человекочитаемую ошибку, если все
попытки неудачны.

Проверка не требует ключа ProxyAPI или сервера Qdrant: это открытое API,
обращающееся в интернет напрямую.

---

## Способ 1. Через флаг `--api` (без LLM)

```powershell
# из корня проекта
.\venv\Scripts\python.exe rag_agent.py --api
```

Ожидаемый результат (пример):

```text
=== Тест API-запроса (случайный факт о кошках) ===
The first commercially cloned pet was a cat named "Little Nicky." ...
```

> Команда всё равно создаст `RAGAgent()` и напечатает блок «Тестовая проверка
> подключения». Если Qdrant-сервер из `.env` недоступен, временно очистите
> `QDRANT_URL` (см. ниже) или запустите сервер.

## Способ 2. Прямой вызов инструмента из Python

```powershell
Rename-Item .env .env.bak
$env:PROXYAPI_API_KEY='sk-dummy'
$env:QDRANT_LOCAL_PATH="$env:TEMP\rag_api"

.\venv\Scripts\python.exe -c "from rag_agent import RAGAgent; a=RAGAgent(verbose_tools=True); print('факт:', a.fetch_cat_fact())"

Remove-Item -Recurse -Force "$env:TEMP\rag_api"
Rename-Item .env.bak .env
```

Ожидаемый результат:

```text
[tool] GET https://catfact.ninja/fact
факт: <случайный факт о кошках на английском>
```

## Способ 3. Через самого агента (интеграция с LLM)

Проверяет, что агент **сам** решает вызвать API-инструмент по вопросу.
Нужен рабочий `PROXYAPI_API_KEY` (LLM) и хранилище Qdrant.

```powershell
.\venv\Scripts\python.exe -c "from rag_agent import RAGAgent; a=RAGAgent(verbose_tools=True); print(a.ask('Расскажи случайный факт о кошках'))"
```

В выводе появится `[tool] GET https://catfact.ninja/fact`, а затем ответ модели,
построенный на полученном факте.

---

## Таблица проверки п.3

| # | Что проверяем | Команда | Успех |
| - | ------------- | ------- | ----- |
| 1 | Реальный GET-запрос к API | Способ 1 или 2 | получен непустой факт |
| 2 | Корректный разбор JSON | Способ 1 или 2 | вернулся текст `fact`, а не сырой JSON |
| 3 | Обработка ошибок | отключите интернет и повторите Способ 2 | дружелюбное сообщение «Не удалось получить факт…» после N попыток |
| 4 | Вызов инструмента агентом | Способ 3 | в логе есть `[tool] GET ...`, ответ по факту |

## Настройки (`.env`, опционально)

```ini
API_TIMEOUT=15      # таймаут одного запроса, секунды
API_MAX_RETRIES=3   # число попыток при сбое
```

## Частые проблемы

* **`Не удалось получить факт о кошках: ...`** — нет доступа в интернет или
  `catfact.ninja` временно недоступен. Проверьте сеть и повторите.
* **`Connection refused ... 6333`** перед блоком `--api` — сервер Qdrant из
  `.env` недоступен. Очистите `QDRANT_URL` (переключение на локальный режим):
  ```powershell
  ((Get-Content .env) -replace '^QDRANT_URL=.*', 'QDRANT_URL=') | Set-Content .env
  ```
* **`ImportError: sys.meta_path is None ...`** в самом конце — безобидное
  сообщение Qdrant при завершении интерпретатора, на результат не влияет.
* **401 от ProxyAPI** в Способе 3 — неверный/пустой `PROXYAPI_API_KEY`.
