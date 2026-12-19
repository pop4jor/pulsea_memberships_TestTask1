# Pulsea — API абонементов фитнес-клуба

Backend-сервис для регистрации клиентов, продажи абонементов и учёта посещений фитнес-клуба.

## Стек

- Python 3.10+
- FastAPI
- Pydantic
- SQLAlchemy + SQLite
- pytest + httpx

## Запуск проекта

1. Клонируйте репозиторий и перейдите в папку проекта:

```bash
git clone [https://github.com/](https://github.com/)pop4jor/pulsea_memberships_TestTask1.git
cd pulsea-memberships
```

2. Создайте и активируйте виртуальное окружение:

```bash
# macOS / Linux
python3 -m venv .venv
source .venv/bin/activate

# Windows (PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

3. Установите зависимости:

```bash
pip install -r requirements.txt
```

4. Запустите сервер:

```bash
uvicorn app.main:app --reload
```

Swagger UI будет доступен по адресу: `http://127.0.0.1:8000/docs`.

При первом запуске автоматически создаётся база `pulsea.db` и заполняются 3 тарифа:
- `1` — Разовое (1 занятие, 7 дней, 1 000 р.)
- `2` — 8 занятий (8 занятий, 30 дней, 6 000 р.)
- `3` — Безлимит (без ограничений, 30 дней, 9 000 р.)

Путь к БД можно переопределить через переменную окружения `DATABASE_URL` (по умолчанию `sqlite:///./pulsea.db`).

## Запуск тестов

```bash
python -m pytest -v
```

Тесты работают с изолированной временной SQLite БД и не затрагивают `pulsea.db`.

## Эндпоинты

| Метод и путь | Описание | Коды ответов |
| --- | --- | --- |
| `GET /plans` | Список доступных тарифов | `200` |
| `POST /clients` | Регистрация клиента (`name`, `phone`) | `201`, `409`, `422` |
| `GET /clients?phone=...` | Список клиентов / поиск клиента по телефону (бонус) | `200`, `422` |
| `GET /clients/{id}` | Карточка клиента и его активный абонемент (`null`, если нет) | `200`, `404` |
| `POST /clients/{id}/memberships` | Продажа абонемента (`plan_id`) | `201`, `404`, `409`, `422` |
| `POST /clients/{id}/visits` | Отметка посещения со списанием занятия | `201`, `400`, `404` |
| `GET /clients/{id}/visits` | История посещений клиента (новые сверху) | `200`, `404` |

## Примеры запросов

Получить список тарифов:

```bash
curl [http://127.0.0.1:8000/plans](http://127.0.0.1:8000/plans)
```

Зарегистрировать клиента:

```bash
curl -X POST [http://127.0.0.1:8000/clients](http://127.0.0.1:8000/clients) \
  -H "Content-Type: application/json" \
  -d '{"name": "Иван Петров", "phone": "+7 (999) 123-45-67"}'
```

Продать абонемент «8 занятий»:

```bash
curl -X POST [http://127.0.0.1:8000/clients/1/memberships](http://127.0.0.1:8000/clients/1/memberships) \
  -H "Content-Type: application/json" \
  -d '{"plan_id": 2}'
```

Отметить посещение:

```bash
curl -X POST [http://127.0.0.1:8000/clients/1/visits](http://127.0.0.1:8000/clients/1/visits)
```

Найти клиента по телефону:

```bash
curl "[http://127.0.0.1:8000/clients?phone=%2B79991234567](http://127.0.0.1:8000/clients?phone=%2B79991234567)"
```

## Дополнительные уточнения

- Абонемент действует со дня покупки и ещё `duration_days` дней включительно (`start_date <= today <= end_date`).
- Телефон нормализуется перед сохранением и поиском: форматы `+7 (999) 123-45-67`, `89991234567` и `79991234567` приводятся к `+79991234567`.
- Списание занятия на лимитном абонементе выполняется атомарным SQL `UPDATE ... WHERE remaining_visits > 0 AND end_date >= today`.