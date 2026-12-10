# VPg04. Интеграция памяти с API — RAG-агент

Домашнее задание по уроку «Интеграция памяти с API». Реализован базовый
**RAG-агент** (Retrieval-Augmented Generation) с векторной памятью в **Qdrant**
и LLM/эмбеддингами через **ProxyAPI** (OpenAI-совместимый шлюз).

В отличие от текста урока, вместо OpenAI используется ProxyAPI, а вместо
Pinecone — Qdrant. Логика и структура агента сохранены.

## Что реализовано (п. 1 ДЗ)

1. **Подключение к векторному хранилищу Qdrant** и тестовый запрос для проверки
   интеграции (эмбеддинг + поиск).
2. **Обработка URL** (п. 2): парсинг страницы, разбиение на чанки, эмбеддинги
   и сохранение в Qdrant.
3. **API-запрос** (п. 3): заглушка заменена на реальный `GET`-запрос к открытому
   API (случайный факт о кошках, `catfact.ninja`).
4. Агент также умеет искать ответы в векторной памяти и помнить факты о
   пользователе.

Подключение к Telegram-боту **не реализовано** — по условию агент оформлен как
удобный переиспользуемый класс.

## Структура проекта

```
rag_agent.py     # класс RAGAgent: Qdrant + ProxyAPI, инструменты @tool, тест подключения
requirements.txt # зависимости
.env.example     # шаблон переменных окружения
README.md        # этот файл
docs/ПРОВЕРКА_пункт2_URL.md  # пошаговая инструкция проверки п.2 (обработка URL)
docs/ПРОВЕРКА_пункт3_API.md  # пошаговая инструкция проверки п.3 (API-запрос)
```

## Установка

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

Скопируйте `.env.example` в `.env` и заполните значения:

```powershell
Copy-Item .env.example .env
```

### Переменные окружения

| Переменная | Назначение |
| --- | --- |
| `PROXYAPI_BASE_URL` | `https://api.proxyapi.ru/v1` |
| `PROXYAPI_API_KEY` | ключ из личного кабинета ProxyAPI |
| `OPENAI_CHAT_MODEL` | `openai/gpt-4o-mini` (модели ProxyAPI в формате `vendor/name`) |
| `OPENAI_EMBEDDING_MODEL` | `openai/text-embedding-3-small` |
| `OPENAI_EMBEDDING_DIM` | `1536` (размерность коллекции Qdrant) |
| `QDRANT_URL` | адрес сервера Qdrant, напр. `http://localhost:6333` |
| `QDRANT_API_KEY` | ключ для Qdrant Cloud (для локального сервера пусто) |
| `QDRANT_COLLECTION` | имя коллекции (по умолчанию `assistant_memory`) |
| `QDRANT_LOCAL_PATH` | путь к файлам, если `QDRANT_URL` не задан |
| `LANGSMITH_TRACING` | `false` — трейсинг LangSmith отключён |

> **Qdrant.** Есть три режима, выбирается через `.env`:
>
> 1. **Локальные файлы (по умолчанию, ничего запускать не нужно).**
>    Оставьте `QDRANT_URL` пустым — данные сохраняются в `./qdrant_storage`.
>    Это самый простой вариант для сдачи ДЗ: сервер и Docker не требуются.
> 2. **Свой сервер Qdrant в Docker.** `QDRANT_URL=http://localhost:6333` и
>    запущенный контейнер:
>    ```powershell
>    docker run -d --name qdrant -p 6333:6333 -p 6334:6334 ^
>      -v "%cd%/qdrant_docker:/qdrant/storage" qdrant/qdrant
>    ```
>    (нужен запущенный Docker Desktop; остановить — `docker stop qdrant`).
> 3. **Qdrant Cloud.** Укажите `QDRANT_URL` кластера и `QDRANT_API_KEY`.
>
> Проверить выбранный режим можно командой `python rag_agent.py` —
> в поле `qdrant` будет `local:./qdrant_storage` или адрес сервера.

## Запуск тестовой проверки подключения

```powershell
.\venv\Scripts\python.exe rag_agent.py
```

Вывод покажет модель, адрес ProxyAPI, адрес Qdrant, размерность полученного
эмбеддинга, число чанков в коллекции и результат поиска — это подтверждает
корректность интеграции.

Дополнительно можно проверить ответ LLM:

```powershell
.\venv\Scripts\python.exe rag_agent.py --llm
```

## Использование как класса

```python
from rag_agent import RAGAgent

agent = RAGAgent()

# 1) Тест подключения к векторной БД
print(agent.check_connection())

# 2) Добавить страницу в память (парсинг -> чанки -> эмбеддинги -> Qdrant)
chunks = agent.add_url("https://ru.wikipedia.org/wiki/Земля")
print(f"Добавлено чанков: {chunks}")

# 2a) Тот же конвейер, но БЕЗ записи в БД — быстрый просмотр чанков
preview = agent.preview_url("https://example.com")
print(f"Чанков на странице: {len(preview)}")

# 3) Задать вопрос агенту (использует поиск по памяти и инструменты API)
print(agent.ask("Что такое Земля?"))

# 3a) Проверить API-инструмент напрямую (без LLM) — реальный GET к catfact.ninja
print(agent.fetch_cat_fact())

# 4) Сохранить факт о пользователе в память
agent.remember_about_user("Пользователя зовут Алексей, он учится на вайб-кодера.")
```

## Инструменты агента (`@tool`)

* `search_knowledge_base(query)` — поиск релевантных чанков в Qdrant;
* `get_random_cat_fact()` — реальный `GET`-запрос к открытому API
  `https://catfact.ninja/fact` (с повторами, таймаутом и обработкой ошибок;
  настройки `API_TIMEOUT`, `API_MAX_RETRIES`).

Проверить API-инструмент без обращения к LLM:

```powershell
.\venv\Scripts\python.exe rag_agent.py --api
```

Пошаговая инструкция по п.3 — в `docs/ПРОВЕРКА_пункт3_API.md`.

## Возможные проблемы

* **Ошибка импорта/версий пакетов.** Обновите зависимости:
  `.\venv\Scripts\python.exe -m pip install --upgrade -r requirements.txt`.
* **`ImportError: sys.meta_path is None ...`** при закрытии локального Qdrant —
  безобидный шум при завершении интерпретатора, на работу не влияет.
* **401 от ProxyAPI** — проверьте `PROXYAPI_API_KEY` и баланс в личном кабинете.
* Модели ProxyAPI указываются в формате `vendor/name` (например,
  `openai/gpt-4o-mini`), а не как в «чистом» OpenAI.
