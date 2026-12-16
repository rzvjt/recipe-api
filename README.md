# Recipe API

![Python](https://img.shields.io/badge/python-3.12-blue) ![Django](https://img.shields.io/badge/django-4.2-darkgreen) ![DRF](https://img.shields.io/badge/DRF-3.15-red)

A REST API backend for a food recipe site, built in Django Rest Framework. Supports user accounts with email verification, recipe publishing with a moderation queue, an ingredient inventory system, and a search layer that can filter recipes by how many servings the user can actually cook from their current inventory.


## Highlights

- **Custom JWT authentication** with `details_iteration` token invalidation on credential change (no token blacklist table needed).
- **Recipe moderation workflow** — unsubmitted → submitted → accepted/denied with deny reasons; auto-accept for moderator-authored recipes.
- **Inventory-aware recipe search** — given a user's pantry, find recipes they can cook *enough portions of*, computed in a single annotated query (`Subquery` + `ExpressionWrapper` + `Min` aggregation).
- **Generic AND/OR substring search** across multiple fields with light morphological normalization (strip `'s`, plural `s`).
- **Time-windowed ordering** — sort by "popularity in the last N days" via dynamic queryset annotation rewrites.
- **Role-based permission system** (Anon / User / Verified / Moderator / Admin) with role-gated query parameters (e.g. `submit_status` filter accepts different values per role).
- **Content quotas** — per-user, per-resource, per-time-window limits as DRF throttles that count database rows (exact across workers, rejected requests don't count), answered with 429 and `Retry-After`.
- **222 tests**, runs against in-memory SQLite locally, Postgres in Docker.


## Stack

| Layer | Choice |
| --- | --- |
| Language | Python 3.12 |
| Framework | Django 4.2 (LTS) + Django REST Framework 3.15 |
| Database | Postgres 16 in Docker; SQLite fallback for local dev/tests |
| Auth | Custom JWT (PyJWT) over Django's `PBKDF2PasswordHasher` |
| Image handling | Pillow |
| File storage | Local filesystem; pluggable S3-compatible backend via `django-storages` |
| WSGI server | Gunicorn |
| Container | Docker + Docker Compose |


## Running it

```bash
git clone https://github.com/rezvoj/recipe-api.git
cd recipe-api
cp .env.example .env  # edit secrets before exposing publicly
docker compose up --build
```

API is available at `http://localhost:8000/`. Media files served from `/media/` when using local storage.

### Local dev without Docker

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
export APP_DEBUG=true   # allows running without APP_SECRET_KEY; never in production
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createcachetable   # login rate limits are counted in the database cache
.venv/bin/python manage.py runserver
```

Falls back to SQLite when `DATABASE_URL` is unset.

### Tests

```bash
python manage.py test
```


## Configuration

All runtime configuration is read from environment variables — see [`.env.example`](.env.example) for the full list. Highlights:

- `DATABASE_URL` — Postgres connection string; absent = local SQLite.
- `APP_USE_S3` — toggle S3-compatible storage; pair with `AWS_*` vars (works with AWS, MinIO, etc.).
- `APP_LOG_HANDLER` — dotted path to any `logging.Handler` subclass, with kwargs in `APP_LOG_HANDLER_OPTIONS` (JSON). Default is stdout; production can point at syslog, HTTP, Sentry, etc., without code changes.
- `APP_EMAIL_BACKEND` — `console` (dev) or `smtp` (prod).


## Architecture

```
config/              # Django project (settings, root URLs)
recipes/
├── models/          # User, Recipe, Category, Ingredient, Rating, etc.
├── serializers/     # DRF serializers: validation and writes
├── views/           # DRF viewsets on a router (users, auth, categories, ingredients, inventory, recipes, ratings)
├── permissions.py   # Permission classes: IsUser, IsVerified, IsAdmin, IsAdminOrModerator
├── filters.py       # django-filter sets, normalised search, ordering with a time window
├── queries.py       # Subquery annotations for counts and averages
├── throttling.py    # Content quotas and login rate limits
├── pagination.py    # Page-number pagination
├── utils/
│   ├── security.py     # JWT authentication and password hashing
│   ├── verification.py # Verification and password-reset emails
│   └── exception.py    # Error responses (JSON 500s, banned users)
└── tests/
```


## Roles

| Role | Means |
| --- | --- |
| **Anon** | No JWT or invalid JWT. |
| **User** | Valid JWT in `Authorization: Bearer <token>`. |
| **Verified** | User who completed email verification. Required to publish content. |
| **Moderator** | User flagged as moderator by an admin. Can accept/deny recipes, ban users. |
| **Admin** | Holds the configured `ADMINCODE` in request headers. Out-of-band trust, not a user account. |


## API

Full endpoint reference: [ENDPOINTS.md](ENDPOINTS.md).

### Examples

Fetch a recipe (Authorization optional but enriches the response with `favoured`, `cookable_portions`, etc.):
```bash
curl -X GET http://localhost:8000/recipes/23/ \
    -H "Authorization: Bearer YOUR_JWT_TOKEN"
```

Rate a recipe:
```bash
curl -X POST http://localhost:8000/ratings/ \
    -H "Authorization: Bearer YOUR_JWT_TOKEN" \
    -F "recipe=3" \
    -F "photo=@path/to/file.jpg" \
    -F "stars=5" \
    -F "content=I really liked this."
```

### Date/time convention

Datetimes are ISO 8601 in UTC with a `Z` suffix (e.g. `2023-07-11T14:30:00.123456Z`).


## Error responses

Errors use Django REST Framework's standard format.

| Status | Cause | Body |
| --- | --- | --- |
| 400 | Validation error | `{"field_name": ["message", ...], "non_field_errors": [...]}` |
| 401 | No token where one is required, or an invalid, expired or revoked token | `{"detail": "..."}` |
| 403 | Authenticated but not allowed (e.g. unverified email, not a moderator), or banned | `{"detail": "..."}` |
| 404 | Resource not found or not accessible to caller | `{"detail": "..."}` |
| 429 | Content quota reached (e.g. 5 recipes per 24 hours); `Retry-After` says when a slot frees up | `{"detail": "..."}` |
