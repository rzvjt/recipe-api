# recipe-api

[![CI](https://github.com/rzvjt/recipe-api/actions/workflows/ci.yml/badge.svg)](https://github.com/rzvjt/recipe-api/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![Django 5.2](https://img.shields.io/badge/django-5.2-092E20?logo=django&logoColor=white)
![DRF 3.18](https://img.shields.io/badge/DRF-3.18-A30000)
![PostgreSQL 16](https://img.shields.io/badge/postgresql-16-4169E1?logo=postgresql&logoColor=white)
![Docker Compose](https://img.shields.io/badge/docker-compose-2496ED?logo=docker&logoColor=white)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow)](LICENSE)

A REST API backend for a recipe site, built with Django and Django REST Framework. Users register,
verify their email and publish recipes, which moderators review before they become public. Each user
keeps an inventory of the ingredients they have, and recipes can be filtered and sorted by how many
portions the user could cook from it. Recipes are rated with stars, text and a photo, and users can be
reported to moderators.

The project is the API only. Links in emails (verification, password reset) point to a frontend at
the configurable `APP_FRONTEND_URL`, which is not part of this repository.


## Quick start (Docker)

```bash
git clone https://github.com/rzvjt/recipe-api.git
cd recipe-api
cp .env.example .env
```

Set `APP_SECRET_KEY` in `.env`; the app refuses to start without it. To generate one:

```bash
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

Then start the API and a PostgreSQL 16 database:

```bash
docker compose up --build
```

The API is served at `http://localhost:8000/`. Migrations run on startup. With the defaults from
`.env.example`, uploads are kept in `./media` and emails are printed to the container log; see
[Configuration](#configuration) to use S3 or SMTP instead.


## Development

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
export APP_DEBUG=true   # allows running without APP_SECRET_KEY; never in production
python manage.py migrate
python manage.py createcachetable   # login rate limits are counted in the database cache
python manage.py runserver
```

Without `DATABASE_URL` the app uses SQLite in `database/db.sqlite3`.

Checks, the same ones CI runs:

```bash
ruff check .
ruff format --check .
python manage.py makemigrations --check --dry-run
python manage.py test
```

Tests use SQLite by default. Set `DATABASE_URL` to run them against PostgreSQL; CI runs both.


## Configuration

All configuration comes from environment variables; [.env.example](.env.example) lists them with
comments.

| Variable | Default | Meaning |
| --- | --- | --- |
| `APP_DEBUG` | `False` | Django debug mode. |
| `APP_SECRET_KEY` | none | Signs JWTs. Required unless `APP_DEBUG=true`. |
| `APP_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated host names the API answers to. |
| `APP_ADMIN_CODE` | empty | Value of the `ADMINCODE` header that grants admin access. Empty disables admin access. |
| `APP_FRONTEND_URL` | `https://example.com` | Base URL for links in verification and password-reset emails. |
| `DATABASE_URL` | unset | PostgreSQL connection string, e.g. `postgres://user:pass@host:5432/name`. Unset means SQLite. |
| `APP_USE_S3` | `false` | Store uploads in S3-compatible storage instead of `./media`. |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | empty | S3 credentials. |
| `AWS_STORAGE_BUCKET_NAME` | empty | S3 bucket. |
| `AWS_S3_ENDPOINT_URL` | empty | Empty for AWS; set it for other providers such as MinIO. |
| `AWS_S3_REGION_NAME` | `us-east-1` | S3 region. |
| `APP_LOG_LEVEL` | `INFO` | Log level. |
| `APP_LOG_HANDLER` | `logging.StreamHandler` | Dotted path to a `logging.Handler` class. |
| `APP_LOG_HANDLER_OPTIONS` | `{}` | JSON object of keyword arguments for the handler. |
| `APP_EMAIL_BACKEND` | `console` | `console` prints emails to stdout, `smtp` sends them. |
| `APP_EMAIL_HOST`, `APP_EMAIL_PORT` | empty, `587` | SMTP server. |
| `APP_EMAIL_HOST_USER`, `APP_EMAIL_HOST_PASSWORD` | empty | SMTP login. |

Content limits (photos, ingredients and steps per recipe, inventory size), quotas (recipes, ratings
and reports per 24 hours) and login rate limits are constants at the end of
[config/settings.py](config/settings.py).


## Using the API

The full endpoint reference is in [ENDPOINTS.md](ENDPOINTS.md).

### Authentication and roles

`POST /users/` registers and `POST /auth/login/` logs in; both return a JWT. Send it as
`Authorization: Bearer <token>`. Changing the email or password revokes all earlier tokens.

| Role | Who |
| --- | --- |
| Anon | No token. Can read public content. |
| User | Valid token. |
| Verified | User with a verified email. Needed to publish recipes, ratings and reports. |
| Moderator | User made moderator by an admin. Accepts or denies recipes and bans users. |
| Admin | Request with the `ADMINCODE` header set to `APP_ADMIN_CODE`. Not a user account. |

### Conventions

- Lists are paginated: `{"count": ..., "next": ..., "previous": ..., "results": [...]}`, with
  `?page=` and `?page_size=` (default 20, at most 100).
- `?search=` searches text fields, `?ordering=` takes comma-separated fields (`-` for descending),
  and `?window=N` computes rating-based ordering over the last N days only.
- Requests with files use `multipart/form-data`; the others accept JSON as well.
- Datetimes are ISO 8601 in UTC with a `Z` suffix, e.g. `2026-07-11T14:30:00.123456Z`.
- Photo URLs are absolute; local uploads are served under `/media/`.
- Optional text fields are `""` when empty, never `null`.

### Errors

Errors use DRF's format: `{"detail": "..."}`, or field errors for validation.

| Status | When |
| --- | --- |
| 400 | Validation failed: `{"field": ["message"], "non_field_errors": ["message"]}`. |
| 401 | Missing, invalid, expired or revoked token. |
| 403 | Authenticated but not allowed: unverified email, not a moderator, or banned. |
| 404 | Not found, or not visible to the caller. |
| 405 | Method not supported on the route. |
| 409 | The resource is in the wrong state for the action, e.g. submitting an already submitted recipe. |
| 429 | Quota or login rate limit reached; `Retry-After` gives the wait in seconds. |

### Examples

Register and log in:

```bash
curl -X POST http://localhost:8000/users/ \
    -F "email=cook@example.com" -F "name=cook" -F "password=correct-horse-battery"

curl -X POST http://localhost:8000/auth/login/ \
    -H "Content-Type: application/json" \
    -d '{"email": "cook@example.com", "password": "correct-horse-battery"}'
```

Get a recipe. With a token, the response also says whether you favourited it and how many portions
your inventory covers:

```bash
curl http://localhost:8000/recipes/23/ -H "Authorization: Bearer $TOKEN"
```

Rate a recipe:

```bash
curl -X POST http://localhost:8000/ratings/ \
    -H "Authorization: Bearer $TOKEN" \
    -F "recipe=3" -F "stars=5" -F "content=I really liked this." -F "photo=@dish.jpg"
```


## Project layout

```
config/                 Django project: settings, root URLs, WSGI
recipes/
├── models/             Users, recipes, catalog, inventory, ratings
├── serializers/        Validation and writes
├── views/              Viewsets on one router (users, auth, categories, ingredients,
│                       inventory, recipes, ratings), plus the media view
├── permissions.py      IsUser, IsVerified, IsAdmin, IsAdminOrModerator
├── filters.py          Filter sets, normalised search, ordering within a time window
├── queries.py          Subquery annotations for counts, averages and cookable portions
├── throttling.py       Content quotas and login rate limits
├── pagination.py       Page-number pagination
├── utils/
│   ├── security.py     JWT authentication and password hashing
│   ├── verification.py Verification and password-reset emails
│   └── exception.py    Error responses
├── migrations/
└── tests/
```


## License

[MIT](LICENSE)
