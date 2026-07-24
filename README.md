# Users API

Backend API для управления пользователями: регистрация, авторизация по JWT и
защищённый постраничный список пользователей. Проект целиком поднимается одной
командой в Docker — локально установленный Python не нужен.

## Содержание

- [Стек](#стек)
- [Архитектура](#архитектура)
- [Структура каталогов](#структура-каталогов)
- [Запуск](#запуск)
- [Переменные окружения](#переменные-окружения)
- [Миграции](#миграции)
- [Тесты](#тесты)
- [Ruff и mypy](#ruff-и-mypy)
- [Примеры запросов](#примеры-запросов)
- [Как это устроено внутри](#как-это-устроено-внутри)
- [Компромиссы](#компромиссы)
- [Что можно улучшить](#что-можно-улучшить)

## Стек

| Компонент | Выбор |
|---|---|
| Язык | Python 3.12 |
| Web | FastAPI + Uvicorn |
| БД | PostgreSQL 16, SQLAlchemy 2.x (async) + asyncpg |
| Миграции | Alembic |
| Кэш/счётчики | Redis 7, redis-py (async) |
| Валидация | Pydantic v2, pydantic-settings |
| Аутентификация | PyJWT (HS256), pwdlib + Argon2 |
| Тесты | pytest, pytest-asyncio, httpx |
| Качество | Ruff, mypy (strict) |
| Инфраструктура | Docker, Docker Compose |

## Архитектура

Четыре слоя, каждый со своей зоной ответственности:

```
HTTP        app/api/routes      маршруты, коды ответов, схемы запроса/ответа
DI          app/api/dependencies сессия БД, Redis, client IP, Bearer-токен
Бизнес      app/services         регистрация, логин, пагинация, rate limit
Данные      app/repositories     SQL-запросы и обработка ошибок PostgreSQL
```

Решения, которые стоит отметить:

* **Никакого изменяемого состояния приложения в модулях.** Engine SQLAlchemy и
  клиент Redis создаются в `lifespan` и живут в `app.state`; там же они
  корректно закрываются (`engine.dispose()`, `redis.aclose()`). Всё остальное
  получает их через зависимости FastAPI, поэтому в тестах любую из них можно
  переопределить. На уровне модулей остаются только неизменяемые вещи:
  сконфигурированный `PasswordHash` и два `lru_cache` (настройки и фиктивный
  хеш для логина).
* **Репозиторий владеет транзакцией и нормализацией.** Сервис не знает про
  `IntegrityError` и `rollback` — это деталь PostgreSQL, и она остаётся в слое
  данных. Там же приводится к нижнему регистру email: `uq_users_email`
  сравнивает строки точно, поэтому инвариант «в базе лежит нормализованный
  email» должен держать слой, мимо которого пройти нельзя.
* **Нет абстракций «на будущее».** Один репозиторий, два сервиса, никакого Unit
  of Work и интерфейсов с единственной реализацией.

## Структура каталогов

```text
.
├── app
│   ├── api
│   │   ├── dependencies.py      сессия, Redis, client IP, Bearer, rate limit
│   │   └── routes
│   │       ├── auth.py          POST /register, POST /login
│   │       ├── health.py        GET /health, GET /ready
│   │       └── users.py         GET /users
│   ├── core
│   │   ├── config.py            pydantic-settings, всё из переменных окружения
│   │   ├── exceptions.py        доменные ошибки -> HTTP-статусы и заголовки
│   │   ├── logging.py           структурированный JSON-лог
│   │   └── security.py          Argon2 и JWT
│   ├── db
│   │   ├── base.py              DeclarativeBase + naming convention
│   │   └── session.py           async engine и session factory
│   ├── models/user.py
│   ├── repositories/users.py    SQL и разбор нарушений целостности
│   ├── schemas                  Pydantic-схемы запросов и ответов
│   ├── services                 auth, users, rate_limit
│   └── main.py                  create_app, lifespan, обработчики ошибок
├── migrations                   Alembic (async env.py)
├── tests
│   ├── conftest.py              защита тестового окружения
│   ├── integration              PostgreSQL и Redis, без моков
│   └── unit                     нормализация, Argon2/JWT, разбор IntegrityError,
│                                проверка секретов, определение client IP
├── .dockerignore
├── .env.example
├── alembic.ini
├── docker-compose.yml
├── Dockerfile
├── Makefile
└── pyproject.toml
```

## Запуск

```bash
docker compose up --build
```

Поднимаются `postgres`, `redis`, одноразовый сервис `migrate` (применяет
Alembic-миграции) и `app`. Приложение стартует только после того, как обе
зависимости прошли healthcheck, а миграции завершились успешно.

* API: <http://localhost:8000>
* Swagger UI: <http://localhost:8000/docs> — кнопка **Authorize** принимает JWT

То же самое через Makefile:

```bash
make up      # поднять dev-контур
make logs    # логи dev-контура
make down    # остановить dev-контур
```

Остановка с удалением данных dev-базы:

```bash
docker compose down -v
```

### Если в системе нет `make`

Makefile — это обёртка, ничего своего он не делает. На Windows без GNU make
используйте те же команды напрямую:

| Цель | Команда |
|---|---|
| `make up` | `docker compose up -d --build app` |
| `make down` | `docker compose down` |
| `make build` | `docker compose build` |
| `make migrate` | `docker compose run --rm migrate` |
| `make logs` | `docker compose logs -f --tail=100` |
| `make test` | `docker compose -p senior-users-test --profile test up --build --abort-on-container-exit --exit-code-from tests tests`, затем `docker compose -p senior-users-test --profile test down -v --remove-orphans` |
| `make lint` | `docker compose -p senior-users-test --profile test run --rm --no-deps --build tests ruff check app tests migrations` |
| `make typecheck` | `docker compose -p senior-users-test --profile test run --rm --no-deps --build tests mypy app tests` |
| `make clean-test` | `docker compose -p senior-users-test --profile test down -v --remove-orphans` |

> **Windows + путь с кириллицей.** Docker Desktop с BuildKit падает на сборке с
> ошибкой `x-docker-expose-session-sharedkey contains value with non-printable
> ASCII characters`, если путь к проекту содержит не-ASCII символы. Это
> ограничение Docker Desktop, а не проекта: положите репозиторий в каталог с
> латинским именем либо выключите BuildKit — префикс
> `DOCKER_BUILDKIT=0 COMPOSE_DOCKER_CLI_BUILD=0` нужен **любой** команде,
> которая собирает образ, включая `make test`, `make lint` и `make typecheck`:
>
> ```bash
> DOCKER_BUILDKIT=0 COMPOSE_DOCKER_CLI_BUILD=0 make test
> ```

Порты PostgreSQL и Redis наружу намеренно не публикуются — на хосте занят
только `8000`. Если нужен прямой доступ к базе, используйте
`docker compose exec postgres psql -U users_app -d users_db`.

## Переменные окружения

Все параметры читаются из окружения (`app/core/config.py`). Значения по
умолчанию заданы прямо в `docker-compose.yml`, поэтому проект запускается без
подготовки `.env`. Для локальных правок:

```bash
cp .env.example .env
```

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `APP_ENV` | `development` | Имя окружения: включает защиту тестовой БД и проверку секретов |
| `APP_HOST` / `APP_PORT` | `0.0.0.0` / `8000` | Адрес и порт uvicorn; Compose публикует `APP_PORT` на хост под тем же номером |
| `POSTGRES_DB` / `POSTGRES_USER` | `users_db` / `users_app` | Доступ к PostgreSQL |
| `POSTGRES_PASSWORD` | **обязательна** | Пароль PostgreSQL |
| `POSTGRES_HOST` / `POSTGRES_PORT` | `postgres` / `5432` | Адрес PostgreSQL |
| `REDIS_HOST` / `REDIS_PORT` / `REDIS_DB` | `redis` / `6379` / `0` | Адрес Redis |
| `JWT_SECRET_KEY` | **обязательна** | Секрет подписи JWT |
| `JWT_ALGORITHM` | `HS256` | Алгоритм подписи, задаётся явно |
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | Срок жизни access token |
| `REGISTER_RATE_LIMIT_REQUESTS` | `5` | Лимит регистраций на IP |
| `REGISTER_RATE_LIMIT_WINDOW_SECONDS` | `60` | Окно лимита |
| `TRUSTED_PROXY_IPS` | `[]` | JSON-список прокси, которым можно верить |
| `PASSWORD_HASHING_CONCURRENCY` | `4` | Предел одновременных Argon2-хеширований |
| `REDIS_TIMEOUT_SECONDS` | `2.0` | Таймаут сетевых операций с Redis |
| `READINESS_TIMEOUT_SECONDS` | `2.0` | Таймаут проверок в `/ready` |
| `ALLOW_TEST_DATABASE_RESET` | `false` | Разрешает очистку таблиц из pytest |

Все переменные из таблицы перечислены в `docker-compose.yml` и берут значение из
окружения (`${ИМЯ:-умолчание}`), поэтому правка `.env` действительно доходит до
контейнера. Единственное исключение — `ALLOW_TEST_DATABASE_RESET`: для
dev-контура она жёстко выставлена в `false` и из `.env` не читается, чтобы
разрушающую очистку нельзя было включить для `users_db` даже случайно.

### Секреты

`JWT_SECRET_KEY` и `POSTGRES_PASSWORD` **не имеют значений по умолчанию в коде**.
Дефолт-фоллбэк в исходниках означал бы, что забытая переменная окружения тихо
включает секрет, опубликованный в репозитории, — а для JWT это подделка токена с
любым `sub`, то есть вход под любым пользователем.

Дефолты для локальной разработки живут только в `docker-compose.yml`, поэтому
`docker compose up --build` по-прежнему работает без подготовки `.env`. При этом
`app/core/config.py` при старте проверяет: если `APP_ENV` не `development` и не
`test`, а секрет совпадает с одной из заглушек репозитория или короче 32
символов — приложение **отказывается стартовать**:

```text
InsecureConfigurationError: APP_ENV='production': JWT_SECRET_KEY равен
значению-заглушке из репозитория; POSTGRES_PASSWORD равен значению-заглушке
из репозитория
```

Оба поля объявлены как `SecretStr`, а проверка вынесена из `model_validator`
намеренно: pydantic кладёт в `ValidationError` сырой словарь настроек, и секрет
утёк бы в traceback. В сообщении остаются только имена переменных.

Проверка вызывается из `create_app()`, то есть на импорте модуля: с заглушкой
в проде процесс не поднимется сразу, а не после инициализации lifespan.

Там же по `APP_ENV` решается, публиковать ли схему API. В `development` и `test`
доступны `/docs`, `/redoc` и `/openapi.json`; в любом другом окружении все три
отключены — подробная схема эндпоинтов наружу не нужна.

`.env` в репозиторий не коммитится, в `.env.example` лежат только заглушки.
Тестовый контур использует свои значения, зафиксированные прямо в
`docker-compose.yml` (`users_test_db`, `test-only-secret-key`, лимит 3 запроса
за 2 секунды).

## Миграции

Миграции применяет отдельный сервис `migrate` при каждом `docker compose up`.
Вручную:

```bash
make migrate                                    # docker compose run --rm migrate
docker compose exec app alembic current         # текущая ревизия
docker compose exec app alembic history         # список ревизий
```

Первая ревизия `0001` создаёт таблицу `users` с первичным ключом `pk_users` и
уникальным ограничением `uq_users_email`.

## Тесты

```bash
make test
```

Команда разворачивает **отдельный** Compose project `senior-users-test` с
профилем `test`, дожидается healthcheck `postgres_test` и `redis_test`,
применяет миграции к `users_test_db`, запускает pytest и после этого удаляет
только свои контейнеры и volumes.

Exit code pytest сохраняется в переменную до очистки и возвращается из рецепта,
поэтому падение тестов никогда не теряется за успешным `down -v`. Учтите, что
сам GNU make при неуспешном рецепте всегда завершается с кодом `2`, а не с
кодом pytest — важно то, что `make test` возвращает `0` при успехе и ненулевой
код при любом падении.

### Изоляция тестового окружения

Тесты физически не могут попасть в dev-базу:

* тестовые сервисы живут в profile `test` и в другом Compose project, у них
  свои volumes;
* `postgres_test` содержит базу `users_test_db` с отдельным пользователем;
* `redis_test` — отдельный контейнер, а не другая логическая БД внутри dev
  Redis;
* тестовые порты на хост не публикуются;
* перед первой разрушающей операцией `tests/conftest.py` проверяет четыре
  условия: `APP_ENV == test`, имя базы оканчивается на `_test` или равно
  `users_test_db`, хост базы — `postgres_test`, и явно выставлено
  `ALLOW_TEST_DATABASE_RESET=true`. Если хоть одно не выполнено, прогон падает
  с понятной ошибкой до `TRUNCATE`.

Между тестами таблица `users` очищается `TRUNCATE ... RESTART IDENTITY`, а в
Redis удаляются только ключи namespace `rate-limit:register:*`. `FLUSHALL` не
используется нигде. Изоляция сделана именно через TRUNCATE, а не через внешнюю
транзакцию с rollback: тест конкурентной регистрации работает на нескольких
соединениях, которые не увидели бы незакоммиченные данные.

### Что покрыто

* регистрация: успех, нормализация email, повтор → 409, валидация, отсутствие
  пароля и хеша в ответе, проверка Argon2-хеша;
* конкурентная регистрация: 5 одновременных запросов, ровно один 201, ровно
  одна запись в PostgreSQL, приложение продолжает работать после конфликтов;
* авторизация: успех, неверный пароль и несуществующий email дают одинаковый
  ответ, содержимое JWT, просроченный/повреждённый токен, `alg=HS512`,
  `alg=none`, заголовок `WWW-Authenticate`;
* `GET /users`: 401 без токена и с плохим токеном, границы `limit`, порядок,
  отсутствие дублей между страницами, `has_more`/`next_cursor`, пустой
  результат, полный обход таблицы на 10 001 записи;
* rate limiting: разрешённые запросы, 429 с `Retry-After`, TTL ключа,
  независимость IP, восстановление после окна, атомарность при burst,
  503 при недоступном Redis;
* health: `/health` отвечает 200 даже когда обе зависимости лежат, `/ready`
  отдаёт 503 при недоступном PostgreSQL и при недоступном Redis;
* конфигурация: заглушки секретов и слишком короткий `JWT_SECRET_KEY`
  отвергаются вне `development`/`test`, а сами значения не попадают ни в
  сообщение об ошибке, ни в traceback, ни в `repr` настроек; схема API
  публикуется только в локальных окружениях;
* хранение email: репозиторий нормализует email и на запись, и на поиск,
  поэтому `MiXeD@Example.COM` мимо HTTP-слоя всё равно ложится в базу
  нормализованным и упирается в `uq_users_email`;
* устойчивость: необработанное исключение даёт 500 с `{"detail": "Internal
  server error"}` без connection string и traceback; нарушение NOT NULL в
  настоящем PostgreSQL не опознаётся как конфликт email; повреждённый
  `password_hash` даёт 401, а не 500;
* Argon2: параметры зафиксированы явно и проверяются по PHC-строке;
* client IP: мусор в `X-Forwarded-For` от доверенного прокси игнорируется,
  IPv6 принимается;
* логирование: одна JSON-строка на запись, `extra` поднимается наверх,
  внутренние поля `LogRecord` наружу не попадают.

Ни один тест не ждёт дольше трёх секунд: в тестовом окружении окно лимита равно
2 секундам. Тесты лимитера стартуют строго с начала окна — ожидание границы
занимает максимум те же 2 секунды и делает результат детерминированным
независимо от загрузки машины. Весь прогон (104 теста) занимает около 21 секунды.

## Ruff и mypy

```bash
make lint        # ruff check app tests
make typecheck   # mypy app tests
make check       # lint + typecheck + test
```

Обе проверки запускаются внутри Docker-образа, собранного из target `test`,
поэтому локальный virtualenv не нужен. В production-образе (`runtime`) ни
pytest, ни Ruff, ни mypy не установлены.

## Примеры запросов

### Регистрация

```bash
curl -i -X POST http://localhost:8000/register \
  -H "Content-Type: application/json" \
  -d '{"email":"user@example.com","password":"StrongPassword123!"}'
```

```http
HTTP/1.1 201 Created
{"id":1,"email":"user@example.com","created_at":"2026-07-23T12:00:00.123456Z"}
```

Повторный запрос с тем же email:

```http
HTTP/1.1 409 Conflict
{"detail":"User with this email already exists"}
```

### Авторизация

```bash
curl -i -X POST http://localhost:8000/login \
  -H "Content-Type: application/json" \
  -d '{"email":"user@example.com","password":"StrongPassword123!"}'
```

```http
HTTP/1.1 200 OK
{"access_token":"eyJhbGciOiJIUzI1NiIs...","token_type":"bearer"}
```

Неверный пароль и несуществующий email дают один и тот же ответ:

```http
HTTP/1.1 401 Unauthorized
WWW-Authenticate: Bearer
{"detail":"Invalid email or password"}
```

### Использование JWT

```bash
TOKEN=$(curl -s -X POST http://localhost:8000/login \
  -H "Content-Type: application/json" \
  -d '{"email":"user@example.com","password":"StrongPassword123!"}' \
  | python -c "import json,sys; print(json.load(sys.stdin)['access_token'])")

curl -i http://localhost:8000/users -H "Authorization: Bearer $TOKEN"
```

В Swagger UI тот же токен вставляется через кнопку **Authorize**.

### Список пользователей

```bash
curl -s "http://localhost:8000/users?limit=50" -H "Authorization: Bearer $TOKEN"
curl -s "http://localhost:8000/users?limit=50&after_id=50" -H "Authorization: Bearer $TOKEN"
```

```json
{
  "items": [{"id": 1, "email": "user@example.com", "created_at": "2026-07-23T12:00:00.123456Z"}],
  "next_cursor": 1,
  "has_more": false
}
```

### Health и readiness

```bash
curl -i http://localhost:8000/health
curl -i http://localhost:8000/ready
```

## Как это устроено внутри

### Конкурентная регистрация

Предварительный `SELECT` в сервисе нужен только ради понятного обычного
сценария. Он ничего не гарантирует: два запроса могут одновременно не найти
пользователя. Настоящая защита — уникальное ограничение `uq_users_email` в
PostgreSQL:

1. `INSERT` выполняется в транзакции;
2. проигравший запрос получает `IntegrityError`;
3. репозиторий делает `rollback`, иначе сессия останется в состоянии failed
   transaction и следующий запрос по ней упадёт;
4. ошибка разбирается: 409 отдаётся, только если SQLSTATE равен `23505`
   **и** имя ограничения — `uq_users_email`. Любое другое нарушение
   целостности пробрасывается дальше и превращается в 500, а не маскируется
   под «email занят»;
5. в базе всегда лежит уже нормализованный email, поэтому ограничение работает
   и для `USER@Example.com`. Нормализация живёт в репозитории, а не только в
   Pydantic-схеме: `uq_users_email` сравнивает строки точно, и путь мимо
   HTTP-слоя (скрипт, bulk-import, будущий эндпоинт) иначе завёл бы рядом
   второго пользователя с тем же адресом в другом регистре.

Redis в этой схеме не участвует: единственный источник истины — PostgreSQL.

### Cursor pagination

`GET /users` использует keyset-пагинацию по первичному ключу:

```sql
SELECT id, email, created_at
FROM users
WHERE id > :after_id
ORDER BY id ASC
LIMIT :limit_plus_one;
```

Запрашивается `limit + 1` запись: лишняя не попадает в ответ, но говорит, что
следующая страница есть (`has_more`). `next_cursor` — это `id` последнего
возвращённого пользователя.

**Почему не offset.** `OFFSET n` заставляет PostgreSQL прочитать и отбросить
`n` строк — стоимость запроса растёт линейно с номером страницы, и на
10 000-й записи последняя страница обходится в тысячи лишних чтений. Keyset
всегда делает одно и то же: спускается по индексу первичного ключа к `after_id`
и читает оттуда `limit + 1` строк, то есть время ответа не зависит от глубины
страницы. Второе, менее очевидное отличие — устойчивость: если между запросами
кто-то зарегистрировался или удалился, `OFFSET` сдвигает окно и страницы
начинают дублировать или терять записи, а курсор по `id` этого не допускает.

`EXPLAIN ANALYZE` на таблице в 20 000 строк, страница №381 (по 51 строке),
медиана трёх прогонов:

| Запрос | План | Прочитано строк | Время |
|---|---|---|---|
| `WHERE id > 19000 ORDER BY id LIMIT 51` | Index Scan using `pk_users` | 51 | 0.149 мс |
| `ORDER BY id LIMIT 51 OFFSET 19000` | Index Scan using `pk_users` | 19 051 | 2.146 мс |

Разница в 14 раз — на 20 тысячах строк. Она растёт линейно с номером страницы,
тогда как keyset остаётся константой. Замер воспроизводится на одноразовом
тестовом PostgreSQL:

```bash
docker compose -p senior-users-test --profile test up -d postgres_test
docker compose -p senior-users-test --profile test run --rm --no-deps tests alembic upgrade head
docker compose -p senior-users-test --profile test exec -T postgres_test \
  psql -U users_test -d users_test_db \
  -c "INSERT INTO users (email, password_hash)
      SELECT 'user' || g || '@example.com', 'x' FROM generate_series(1, 20000) g;" \
  -c "ANALYZE users;" \
  -c "EXPLAIN ANALYZE SELECT id, email, created_at FROM users
      WHERE id > 19000 ORDER BY id ASC LIMIT 51;" \
  -c "EXPLAIN ANALYZE SELECT id, email, created_at FROM users
      ORDER BY id ASC LIMIT 51 OFFSET 19000;"
docker compose -p senior-users-test --profile test down -v
```

Максимальный `limit` ограничен сотней, минимальный — единицей; выход за границы
даёт 422. Все пользователи одновременно в память не загружаются.

### Rate limiting

`POST /register` ограничен пятью запросами в минуту с одного IP (в тестах — три
за две секунды). Счётчик хранится в Redis по ключу вида

```text
rate-limit:register:<client-ip>:<номер-окна>
```

Лимит считается по всем попыткам обращения к `/register`, а не только по
успешным регистрациям. FastAPI выполняет зависимость лимитера до вызова
обработчика, поэтому запрос с невалидным телом тоже увеличивает счётчик: пока
лимит не исчерпан, клиент получит 422, а после исчерпания — 429. Это намеренный
выбор: некорректный ввод не позволяет обходить ограничение потоком запросов.

Ключ обновляется одним Lua-скриптом:

```lua
local current = redis.call('INCR', KEYS[1])
if current == 1 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return {current, redis.call('TTL', KEYS[1])}
```

Это одна атомарная операция: инкремент, установка TTL при создании ключа и
чтение остатка TTL. Схема `GET → SET → EXPIRE` не годится — между командами
вклинивается конкурентный запрос, а при неудачном порядке ключ может остаться
вообще без TTL. При превышении возвращается 429 и заголовок `Retry-After` с
фактическим остатком окна. Ключи живут ровно одно окно и удаляются сами.

**Если Redis недоступен — fail-closed.** Регистрация отвечает 503 и не
выполняется. Тихо отключать защиту нельзя: это открывает окно для массовой
регистрации ровно в тот момент, когда инфраструктура нестабильна. Наружу
уходит только `{"detail": "Rate limiting is temporarily unavailable"}`, детали
ошибки остаются в логах.

### Определение client IP и reverse proxy

IP клиента определяет отдельная зависимость `get_client_ip`. Сам rate limiter
объект `Request` не видит и работает с готовой строкой.

По умолчанию берётся адрес соединения (`request.client.host`).
`X-Forwarded-For` игнорируется: этот заголовок подделывает любой клиент, и
доверие к нему превратило бы лимит на IP в лимит «на желание клиента».

Если приложение стоит за обратным прокси, его адрес нужно явно перечислить в
`TRUSTED_PROXY_IPS`. Тогда для запросов, пришедших с этого адреса, берётся
**правая** запись `X-Forwarded-For` — именно её добавил наш прокси, тогда как
левые записи мог прислать клиент. Схема рассчитана на один доверенный hop; для
цепочки прокси её нужно расширять.

Взятое из заголовка значение дополнительно проверяется как настоящий IP-адрес
(`ipaddress.ip_address`), и при несоответствии берётся адрес соединения. Строка
из заголовка уходит в ключ Redis, а прокси, который прокидывает клиентский
`X-Forwarded-For` как есть, иначе позволил бы клиенту задавать и количество
ключей, и их длину.

Зависимость переопределяется через `app.dependency_overrides`, а в тестах
разные IP задаются ещё проще — через `ASGITransport(client=("203.0.113.1", …))`,
что заполняет настоящий ASGI scope. Rate limiter при этом не подменяется: в
интеграционных тестах работает реальный Redis.

### `/health` и `/ready`

| | `/health` | `/ready` |
|---|---|---|
| Назначение | liveness | readiness |
| PostgreSQL | не трогает | `SELECT 1` |
| Redis | не трогает | `PING` |
| Таймаут | — | `READINESS_TIMEOUT_SECONDS` (2 с) |
| Когда 503 | никогда | любая зависимость недоступна |

Разделение принципиальное: если бы liveness ходил в базу, кратковременная
недоступность PostgreSQL приводила бы к перезапуску полностью исправного
контейнера — и восстановление затягивалось бы вместо того, чтобы просто вывести
инстанс из балансировки. Ни один из ответов не содержит connection strings,
секретов или stack trace.

### Формат ошибок

Все ошибки приложения отдаются как `{"detail": "..."}`. Ошибки валидации — 422
в стандартном формате FastAPI. Необработанные исключения превращаются в
`{"detail": "Internal server error"}`, а traceback остаётся в логах.

| Статус | Когда |
|---|---|
| 200 | login, список пользователей, успешные health/readiness |
| 201 | пользователь создан |
| 401 | неверные учётные данные или токен (+ `WWW-Authenticate: Bearer`) |
| 409 | email уже зарегистрирован |
| 422 | ошибка валидации |
| 429 | превышен лимит регистраций (+ `Retry-After`) |
| 503 | обязательная зависимость недоступна |

### Docker targets

| Target | Что внутри | Кто использует |
|---|---|---|
| `base` | Python 3.12-slim, общие переменные | — |
| `deps` | `build-essential` + venv с runtime-зависимостями, без исходников | только сборка |
| `builder` | `deps` + установленный пакет | только сборка |
| `runtime` | venv из `builder`, `alembic.ini`, `migrations`, непривилегированный пользователь | `app`, `migrate` |
| `test` | venv из `deps` + pytest, Ruff, mypy, исходники и тесты | `tests`, `make lint`, `make typecheck` |

Компиляторы остаются в `deps`/`builder` и ни в один финальный образ не попадают;
dev-инструментов в production-образе нет.

Три момента сделаны намеренно:

* **Зависимости ставятся отдельно от кода.** В `deps` копируется только
  `pyproject.toml`, пакет устанавливается с пустой заглушкой вместо `app/` и тут
  же удаляется — остаются его зависимости. Исходники копируются в `builder`
  следующим слоем и ставятся через `pip install --no-deps .`. Без этого правка
  одной строки в `app/` заставляла бы заново скачивать fastapi, sqlalchemy и
  остальное: BuildKit на этом проекте местами недоступен (см. заметку про
  кириллицу в пути), поэтому полагаться на cache mounts нельзя.
* **`test` наследуется от `deps`, а не от `runtime`.** Это не косметика: в
  `runtime` внутри venv лежит установленный пакет, поэтому правка одной строки
  в `app/` инвалидирует venv — а вместе с ним и слой, где стоят pytest, Ruff и
  mypy. Тестовый образ пересобирается чаще всех (`make test`, `make lint`,
  `make typecheck`), и при выключенном pip-кэше это означало бы повторную
  загрузку dev-инструментов на каждую правку. Наследование от `deps` делает
  этот слой независимым от исходников, а venv копируется в чистый `base`,
  так что компиляторы в тестовый образ не переезжают.
* **В `test` пакет ставится editable.** В образе ровно один экземпляр исходников,
  поэтому pytest, Ruff и mypy работают с теми же файлами, что и приложение, а не
  со второй копией в `site-packages`, которая могла бы с ними разойтись.

## Компромиссы

* **Пароль проверяется в отдельном потоке, но не в любом количестве.** Argon2
  намеренно медленный и блокирует event loop, поэтому хеширование и проверка
  уходят в `anyio.to_thread.run_sync`. Дефолтный пул anyio — 40 потоков, а одно
  хеширование занимает ~64 MiB (`memory_cost=65536`, `parallelism=4`), то есть
  всплеск запросов упёрся бы в ~2.5 GiB памяти. Конкурентность ограничена общим
  `CapacityLimiter` на `PASSWORD_HASHING_CONCURRENCY` (по умолчанию 4): лишние
  запросы ждут очереди вместо того, чтобы валить контейнер по OOM. Лимитер
  создаётся в `lifespan` и раздаётся через зависимость, глобального состояния нет.
  Чего лимитер **не** делает — не ограничивает саму очередь: при всплеске
  запросы ждут слот сколько потребуется, вместо того чтобы получить быстрый 503.
* **Параметры Argon2 заданы явно** (`time_cost=3`, `memory_cost=65536`,
  `parallelism=4`), а не унаследованы из умолчаний pwdlib: на них завязан расчёт
  памяти выше, и молчаливое изменение при обновлении библиотеки сломало бы его.
  Обратная сторона — смена параметров потребует миграции паролей: `needs_rehash`
  при логине не вызывается.
* **`/ready` берёт соединение из основного пула.** Отдельный engine ради
  readiness — лишняя сущность, поэтому проверка живёт на общем пуле
  (10 + 10 overflow) под таймаутом `READINESS_TIMEOUT_SECONDS`. Плата за
  простоту: при полностью исчерпанном пуле `/ready` отдаст 503 по таймауту
  ожидания слота, а не потому, что PostgreSQL действительно недоступен. Для
  балансировщика результат один и тот же — инстанс выводится из ротации.
* **Fixed window, а не sliding window.** На границе двух окон теоретически
  проходит до `2 × limit` запросов. Для защиты формы регистрации это приемлемо,
  а реализация остаётся одним коротким Lua-скриптом без сортированных множеств.
* **Токен не отзывается.** Access token живёт 30 минут и проверяется только по
  подписи и сроку; refresh-токенов и чёрного списка нет — задание их не
  требует.
* **`GET /users` не проверяет, что пользователь из токена всё ещё существует.**
  Это осознанный выбор в пользу stateless-проверки без лишнего запроса к базе.
* **`GET /users` отдаёт email всех пользователей любому аутентифицированному.**
  Так описано в задании, но стоит назвать вещи своими именами: цена полного
  списка адресов — одна регистрация. В реальном сервисе это либо эндпоинт под
  ролью администратора, либо выдача без email (только `id` и `created_at`),
  либо доступ пользователя только к собственной записи.
* **Одинаковое время ответа на login** обеспечивается проверкой пароля против
  фиктивного хеша, когда пользователь не найден. Это не полная защита от
  тайминг-атак, но устраняет самую заметную разницу.
* **Ключи rate limiter не переживают перезапуск Redis** — persistence отключена
  намеренно, счётчики живут секунды и восстанавливать их незачем.

## Что можно улучшить

* **Rate limit на `POST /login`.** Задание требует ограничения только для
  `/register`, поэтому `/login` его не имеет — но это единственный оставшийся
  эндпоинт, где неаутентифицированный клиент может заставить сервер считать
  Argon2. Расход памяти уже ограничен `PASSWORD_HASHING_CONCURRENCY`, так что
  сервис не упадёт, но перебор паролей и лишняя нагрузка на CPU ничем не
  сдерживаются. Тот же `FixedWindowRateLimiter` с отдельным namespace и лимитом
  по паре «IP + email» закрыл бы это без новой инфраструктуры.
* **Ограничение очереди на хеширование.** `CapacityLimiter` держит память, но
  очередь ожидающих ничем не ограничена: под нагрузкой сервер продолжает считать
  Argon2 для клиентов, которые уже отвалились по таймауту. Ограничение длины
  очереди с быстрым 503 закрыло бы это.
* **`CITEXT` или уникальный индекс по `lower(email)`.** Сейчас нормализацию
  гарантирует репозиторий; перенос гарантии в саму БД сделал бы её независимой
  от кода вовсе. Не сделано намеренно: `lower()` в PostgreSQL зависит от
  локали инстанса и на не-ASCII адресах может разойтись с `str.lower()` —
  это требует отдельной проверки конфигурации кластера.
* Refresh-токены и отзыв access-токенов через `jti` в Redis.
* Sliding window или token bucket, если понадобится более ровное ограничение.
* Индекс и лимит на `created_at`, если появится сортировка не по `id`.
* Метрики Prometheus и request-id в логах для трассировки.
* Отдельный healthcheck-эндпоинт с версией сборки для деплой-пайплайна.
