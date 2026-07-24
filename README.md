# Users API

Небольшой backend-сервис для управления пользователями. В проекте есть регистрация, авторизация по JWT и защищённый список пользователей с курсорной пагинацией.

Всё приложение запускается через Docker Compose. Локально устанавливать Python, PostgreSQL или Redis не нужно.

## Что реализовано

- `POST /register` — регистрация пользователя;
- `POST /login` — получение JWT-токена;
- `GET /users` — список пользователей с пагинацией;
- `GET /health` — проверка процесса приложения;
- `GET /ready` — проверка доступности PostgreSQL и Redis;
- ограничение частоты регистраций по IP;
- Alembic-миграции;
- unit- и integration-тесты.

## Стек

- Python 3.12;
- FastAPI и Uvicorn;
- PostgreSQL 16;
- SQLAlchemy 2.x и asyncpg;
- Redis 7;
- Alembic;
- Pydantic v2;
- JWT и Argon2;
- pytest, Ruff, mypy;
- Docker и Docker Compose.

## Быстрый запуск

```bash
docker compose up --build
```

Docker Compose поднимет PostgreSQL, Redis, применит миграции и запустит приложение.

После запуска доступны:

- API: <http://localhost:8000>
- Swagger UI: <http://localhost:8000/docs>

Остановить проект:

```bash
docker compose down
```

Остановить проект и удалить данные локальной базы:

```bash
docker compose down -v
```

Те же команды через Makefile:

```bash
make up
make logs
make down
```

## Проверка проекта

Запуск тестов:

```bash
make test
```

Проверка Ruff:

```bash
make lint
```

Проверка mypy:

```bash
make typecheck
```

Запустить всё сразу:

```bash
make check
```

Тесты выполняются в отдельном Docker Compose project со своей PostgreSQL-базой и отдельным Redis. После прогона тестовые контейнеры и volumes удаляются. Dev-база при этом не затрагивается.

В тестах проверяются основные сценарии:

- регистрация и конфликт одинаковых email;
- конкурентная регистрация;
- авторизация и проверка JWT;
- пагинация списка пользователей;
- rate limit;
- поведение `/health` и `/ready`;
- работа с реальными PostgreSQL и Redis.

## Примеры запросов

### Регистрация

```bash
curl -i -X POST http://localhost:8000/register \
  -H "Content-Type: application/json" \
  -d '{"email":"user@example.com","password":"StrongPassword123!"}'
```

Успешный ответ:

```http
HTTP/1.1 201 Created
```

```json
{
  "id": 1,
  "email": "user@example.com",
  "created_at": "2026-07-23T12:00:00.123456Z"
}
```

Повторная регистрация с тем же email вернёт `409 Conflict`.

### Авторизация

```bash
curl -i -X POST http://localhost:8000/login \
  -H "Content-Type: application/json" \
  -d '{"email":"user@example.com","password":"StrongPassword123!"}'
```

Ответ:

```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIs...",
  "token_type": "bearer"
}
```

Неверный пароль и неизвестный email возвращают одинаковый ответ `401 Unauthorized`.

### Получение списка пользователей

Сначала получим токен:

```bash
TOKEN=$(curl -s -X POST http://localhost:8000/login \
  -H "Content-Type: application/json" \
  -d '{"email":"user@example.com","password":"StrongPassword123!"}' \
  | python -c "import json,sys; print(json.load(sys.stdin)['access_token'])")
```

Первая страница:

```bash
curl -s "http://localhost:8000/users?limit=50" \
  -H "Authorization: Bearer $TOKEN"
```

Следующая страница:

```bash
curl -s "http://localhost:8000/users?limit=50&after_id=50" \
  -H "Authorization: Bearer $TOKEN"
```

Пример ответа:

```json
{
  "items": [
    {
      "id": 1,
      "email": "user@example.com",
      "created_at": "2026-07-23T12:00:00.123456Z"
    }
  ],
  "next_cursor": 1,
  "has_more": false
}
```

### Healthcheck

```bash
curl -i http://localhost:8000/health
curl -i http://localhost:8000/ready
```

`/health` проверяет, что процесс приложения работает. `/ready` дополнительно проверяет соединение с PostgreSQL и Redis.

## Архитектура

Проект разделён на несколько простых слоёв:

```text
app/api/routes        HTTP-маршруты и схемы ответов
app/api/dependencies  зависимости FastAPI: БД, Redis, токен и client IP
app/services          бизнес-логика
app/repositories      запросы к PostgreSQL и работа с транзакциями
```

SQLAlchemy engine и Redis-клиент создаются при старте приложения в `lifespan` и там же закрываются. Настройки передаются через переменные окружения.

### Пагинация

Для `GET /users` используется cursor pagination по первичному ключу `id`.

Запрос выглядит примерно так:

```sql
SELECT id, email, created_at
FROM users
WHERE id > :after_id
ORDER BY id ASC
LIMIT :limit_plus_one;
```

Вместо `limit` из базы запрашивается `limit + 1` запись. Дополнительная запись нужна только для определения `has_more` и в ответ не попадает. Значение `next_cursor` берётся из `id` последнего пользователя на текущей странице.

Такой вариант выбран вместо `OFFSET`, потому что его производительность не ухудшается при переходе на глубокие страницы. Кроме того, добавление новых пользователей между запросами не сдвигает уже пройденные страницы.

### Rate limit

Ограничение применяется к `POST /register` и считается отдельно для каждого IP.

Счётчик хранится в Redis по ключу вида:

```text
rate-limit:register:<client-ip>:<window>
```

Используется fixed window: по умолчанию разрешено пять запросов за 60 секунд. Инкремент счётчика и установка TTL выполняются одним Lua-скриптом, поэтому параллельные запросы не могут потерять обновление счётчика или создать ключ без срока жизни.

При превышении лимита API возвращает `429 Too Many Requests` и заголовок `Retry-After`. Если Redis недоступен, регистрация временно возвращает `503`, поскольку без Redis невозможно корректно проверить ограничение.

### Конкурентная регистрация

Проверки существования пользователя через обычный `SELECT` недостаточно: два параллельных запроса могут одновременно не найти email и попытаться создать одинаковые записи.

Поэтому основная защита находится в PostgreSQL — на поле email установлено уникальное ограничение `uq_users_email`.

Сценарий обработки такой:

1. email приводится к нижнему регистру;
2. пользователь добавляется в транзакции;
3. один из конкурентных запросов успешно фиксирует запись;
4. второй получает `IntegrityError` от уникального ограничения;
5. репозиторий выполняет rollback и возвращает конфликт `409`.

В результате в базе остаётся только один пользователь, даже если несколько запросов пришли одновременно.

## Переменные окружения

Основные настройки находятся в `.env.example`. Для локального переопределения значений:

```bash
cp .env.example .env
```

| Переменная | Значение по умолчанию | Назначение |
|---|---|---|
| `APP_ENV` | `development` | Окружение приложения |
| `APP_HOST` | `0.0.0.0` | Адрес Uvicorn |
| `APP_PORT` | `8000` | Порт API |
| `POSTGRES_DB` | `users_db` | Имя базы данных |
| `POSTGRES_USER` | `users_app` | Пользователь PostgreSQL |
| `POSTGRES_PASSWORD` | задаётся в Compose | Пароль PostgreSQL |
| `JWT_SECRET_KEY` | задаётся в Compose | Секрет подписи JWT |
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | Срок жизни access token |
| `REGISTER_RATE_LIMIT_REQUESTS` | `5` | Количество регистраций на IP |
| `REGISTER_RATE_LIMIT_WINDOW_SECONDS` | `60` | Размер окна rate limit в секундах |
| `TRUSTED_PROXY_IPS` | `[]` | Список доверенных reverse proxy |
| `PASSWORD_HASHING_CONCURRENCY` | `4` | Предел параллельных операций Argon2 |
| `REDIS_TIMEOUT_SECONDS` | `2.0` | Таймаут Redis |
| `READINESS_TIMEOUT_SECONDS` | `2.0` | Таймаут `/ready` |

Для локального запуска значения уже заданы в `docker-compose.yml`. В production-окружении приложение проверяет, что секреты не совпадают с тестовыми значениями и имеют допустимую длину.

## Миграции

Миграции применяются автоматически отдельным сервисом `migrate` при запуске Docker Compose.

Запустить их вручную:

```bash
make migrate
```

Проверить текущую ревизию:

```bash
docker compose exec app alembic current
```

## Структура проекта

```text
.
├── app
│   ├── api
│   │   ├── dependencies.py
│   │   └── routes
│   │       ├── auth.py
│   │       ├── health.py
│   │       └── users.py
│   ├── core
│   ├── db
│   ├── models
│   ├── repositories
│   ├── schemas
│   ├── services
│   └── main.py
├── migrations
├── tests
│   ├── integration
│   ├── unit
│   └── conftest.py
├── .env.example
├── docker-compose.yml
├── Dockerfile
├── Makefile
└── pyproject.toml
```

## Ограничения текущей реализации

- применяется fixed window, поэтому на границе двух окон может пройти больше запросов, чем заданный лимит;
- access-токены нельзя отозвать до окончания срока действия;
- `GET /users` доступен любому авторизованному пользователю, как указано в задании;
- счётчики rate limit не сохраняются после перезапуска Redis;
- rate limit для `POST /login` не добавлен, поскольку это не требовалось в задании.
