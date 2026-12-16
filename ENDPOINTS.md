# API endpoints

Every route the API serves, its request fields and response objects. Setup and configuration are in the
[README](README.md). A test (`recipes/tests/test_endpoints_doc.py`) checks that this file lists exactly the routes
the API has.

- [Conventions](#conventions)
- [Users](#users) - `/users/`
- [Authentication](#authentication) - `/auth/`
- [Categories](#categories) - `/categories/`
- [Ingredients](#ingredients) - `/ingredients/`
- [Inventory](#inventory) - `/inventory/`
- [Recipes](#recipes) - `/recipes/`
- [Ratings](#ratings) - `/ratings/`


## Conventions

### Roles

The Roles column says who may call an endpoint.

| Role | Who |
| --- | --- |
| Anyone | Any caller, with or without a token. |
| User | A valid token in `Authorization: Bearer <token>`. |
| Verified | A user whose email is verified. |
| Staff | A moderator (a user with `moderator` set) or an admin (`ADMINCODE` header equal to `APP_ADMIN_CODE`). |
| Admin | The `ADMINCODE` header only. |
| Owner, Author | The verified user who created the recipe or rating. Other callers get 404. |

### Requests

- Paths end with a slash.
- Bodies are JSON or `multipart/form-data`; a request that uploads a photo has to be multipart.
- In the field tables, *required* means required on create. Updates (`PATCH`) take any subset of the fields.

### Responses

- Lists are paginated:
  `{"count": 42, "next": "<url>" or null, "previous": "<url>" or null, "results": [...]}`.
- Photos are absolute URLs, served under `/media/` with local storage. Optional photos are `null` when missing.
- Optional text fields are `""` when empty. Other missing values are `null`.
- Amounts are decimal strings with two places, e.g. `"1.50"`.
- Datetimes are ISO 8601 in UTC, e.g. `"2026-12-16T21:20:19.250706Z"`.

### List parameters

Every list takes `page` and `page_size` (default 20, at most 100). Most also take:

- `search` - words matched against the text fields named in the section; a trailing `'s` or `s` is ignored.
- `ordering` - comma-separated field names, `-` for descending, e.g. `?ordering=-avg_rating,name`.
- `window` - a number of days. Counts and averages used for ordering only consider that many recent days.

Boolean filters take `true` or `false`.

### Errors

Errors use DRF's format. Validation errors (400) name the fields:

```json
{"name": ["Ensure this field has at least 2 characters."], "title": ["This field is required."]}
```

Problems that are not about one field come under `non_field_errors`. Every other error is `{"detail": "..."}`.

These apply to every endpoint and are not repeated below:

| Status | When |
| --- | --- |
| 400 | A field is missing or invalid. |
| 401 | The endpoint needs a token and there is none, or it is invalid, expired or revoked. |
| 403 | The token is valid but the role is wrong (e.g. unverified email), or the user is banned. |
| 404 | The object doesn't exist or the caller may not see it. |
| 405 | The method isn't supported on the path. |

The sections list the other cases: 409 for a recipe in the wrong state, 429 for quotas and rate limits (with a
`Retry-After` header in seconds), and 400s with a specific cause.


## Users

| Endpoint | Roles | Does |
| --- | --- | --- |
| `GET /users/` | Anyone | List users. |
| `POST /users/` | Anyone | Register. Returns `{"id", "token"}` (201) and emails a verification link. |
| `GET /users/{id}/` | Anyone | Get a user. |
| `GET /users/me/` | User | Get your own user, with `email`, `moderator` and `verified`. |
| `PATCH /users/me/` | User | Change `photo`, `name` or `about`. Returns your user. |
| `DELETE /users/me/` | User | Delete your account and everything you created (204). |
| `POST /users/{id}/report/` | User | Report a user to the moderators (201). |
| `POST /users/{id}/ban/` | Staff | Ban a user: deletes their account and content and keeps their email blocked (204). |
| `DELETE /users/{id}/reports/` | Staff | Dismiss the reports against a user (204). |
| `PUT /users/{id}/moderator/` | Admin | Make a user a moderator (204). |
| `DELETE /users/{id}/moderator/` | Admin | Take moderator away (204). |

### Fields

| Field | Type | Rules |
| --- | --- | --- |
| `email` | email | Required, unique. Registration only; change it with `PATCH /auth/credentials/`. |
| `password` | string | Required, at least 8 characters, not a common password, not only digits. Registration only. |
| `name` | string | Required, 3-75 characters. |
| `about` | string | Optional, at most 500 characters. |
| `photo` | image | Optional. |

### User object

```json
{
  "id": 1,
  "photo": null,
  "name": "Bob",
  "about": "Weekend cook.",
  "created_at": "2026-12-16T21:20:19.250706Z",
  "recipe_count": 1,
  "rating_count": 1,
  "avg_rating": 5.0
}
```

- `recipe_count` counts the user's published recipes.
- `rating_count` and `avg_rating` cover the ratings their recipes received; `avg_rating` is `null` without any.
- Staff also see `email`, `moderator` and `report_count`. `GET /users/me/` adds `email`, `moderator` and
  `verified`.

### List parameters

- `search` - the name.
- `ordering` - `name`, `created_at`, `recipe_count`, `rating_count`, `avg_rating`; for staff also `report_count`.
  Default: by id.
- `window` - applies to `recipe_count`, `rating_count` and `avg_rating`.
- `moderator` - boolean; admins only, ignored for others.

### Errors

- `GET /users/{id}/`: 404 for banned users.
- `POST /users/{id}/report/`: 400 when reporting yourself or the same user twice; 429 over 15 reports in 24 hours.
- `POST /users/{id}/ban/` and `DELETE /users/{id}/reports/`: 404 when a moderator targets another moderator.


## Authentication

| Endpoint | Roles | Does |
| --- | --- | --- |
| `POST /auth/login/` | Anyone | Log in. Returns `{"token"}`. |
| `POST /auth/token/` | User | Get a fresh token. Returns `{"token"}`. |
| `PATCH /auth/credentials/` | User | Change email and/or password. Returns `{"token"}`; earlier tokens stop working. |
| `POST /auth/email-verification/` | User | Send the verification email again (204). |
| `PUT /auth/email-verification/` | User | Verify the email with the code from the link (204). |
| `POST /auth/password-reset/` | Anyone | Email a password-reset link (204, also for unknown emails). |
| `POST /auth/password-reset/validate/` | Anyone | Check a reset link before asking for the new password (204). |
| `PUT /auth/password-reset/` | Anyone | Set a new password. Returns `{"token"}`; earlier tokens stop working. |

Tokens are valid for 7 days. Emailed links point to `APP_FRONTEND_URL`: `/verify-email?code=...` and
`/reset-password?user=...&code=...`; codes expire after 3 hours.

### Request bodies

| Endpoint | Fields |
| --- | --- |
| `POST /auth/login/` | `email`, `password` |
| `PATCH /auth/credentials/` | `password` (the current one), and `email` and/or `new_password`. A new email has to be verified again. |
| `PUT /auth/email-verification/` | `code` |
| `POST /auth/password-reset/` | `email` |
| `POST /auth/password-reset/validate/` | `user` (id), `code` |
| `PUT /auth/password-reset/` | `user` (id), `code`, `password`. Also marks the email verified. |

### Errors

- `POST /auth/login/`: 400 for a wrong email or password (the same message for both); 429 over 20 attempts a minute
  from one IP or 5 a minute for one email.
- `PATCH /auth/credentials/`: 400 when the current password is wrong or nothing would change.
- `POST /auth/email-verification/`: 400 when already verified.
- `POST /auth/email-verification/`, `POST /auth/password-reset/`: 429 over 7 emails an hour.
- `PUT /auth/email-verification/`, `POST /auth/password-reset/validate/`, `PUT /auth/password-reset/`: 400 for a
  wrong or expired code.


## Categories

| Endpoint | Roles | Does |
| --- | --- | --- |
| `GET /categories/` | Anyone | List categories. |
| `POST /categories/` | Staff | Create a category. Returns it (201). |
| `GET /categories/{id}/` | Anyone | Get a category. |
| `PATCH /categories/{id}/` | Staff | Change a category. Returns it. |
| `DELETE /categories/{id}/` | Staff | Delete a category (204). |
| `PUT /categories/{id}/favourite/` | Verified | Add to your favourites (204). |
| `DELETE /categories/{id}/favourite/` | Verified | Remove from your favourites (204). |

### Fields

| Field | Type | Rules |
| --- | --- | --- |
| `photo` | image | Required. |
| `name` | string | Required, 2-75 characters, unique. |
| `about` | string | Optional, at most 200 characters. |

### Category object

```json
{
  "id": 1,
  "photo": "http://localhost:8000/media/category/pasta.png",
  "name": "Pasta",
  "about": "Noodles of every shape.",
  "recipe_count": 1,
  "self_recipe_count": 0,
  "favoured": false
}
```

- `recipe_count` counts published recipes in the category.
- `self_recipe_count` counts your own recipes in it, in any state; 0 when anonymous.
- `favoured` is `null` when anonymous.

### List parameters

- `search` - the name.
- `ordering` - `name`, `recipe_count`, `self_recipe_count`. `window` applies to `recipe_count`.
- `favoured` - boolean; ignored when anonymous.

### Errors

- `DELETE /categories/{id}/`: 403 for moderators when published recipes use the category; only admins can delete
  it then.


## Ingredients

| Endpoint | Roles | Does |
| --- | --- | --- |
| `GET /ingredients/` | Anyone | List ingredients. |
| `POST /ingredients/` | Staff | Create an ingredient. Returns it (201). |
| `GET /ingredients/{id}/` | Anyone | Get an ingredient. |
| `PATCH /ingredients/{id}/` | Staff | Change an ingredient. Returns it. |
| `DELETE /ingredients/{id}/` | Staff | Delete an ingredient (204). |

### Fields

| Field | Type | Rules |
| --- | --- | --- |
| `photo` | image | Required. |
| `unit` | string | Required: `g`, `kg`, `ml`, `l`, `tsp`, `tbsp`, `cup`, `pcs` or `pinch`. |
| `name` | string | Required, 2-75 characters, unique. |
| `about` | string | Optional, at most 200 characters. |

### Ingredient object

```json
{
  "id": 1,
  "photo": "http://localhost:8000/media/ingredient/spaghetti.png",
  "unit": "g",
  "name": "Spaghetti",
  "about": "",
  "recipe_count": 1,
  "self_recipe_count": 0,
  "self_amount": "500.00"
}
```

- `recipe_count` counts published recipes using the ingredient.
- `self_recipe_count` counts your own recipes using it, in any state; 0 when anonymous.
- `self_amount` is how much your inventory has; `null` when none or anonymous.

### List parameters

- `search` - the name.
- `ordering` - `name`, `recipe_count`, `self_recipe_count`. `window` applies to `recipe_count`.
- `owned` - boolean: in your inventory. `used` - boolean: in your own recipes. Both ignored when anonymous.

### Errors

- `DELETE /ingredients/{id}/`: 403 for moderators when published recipes use the ingredient; only admins can
  delete it then.


## Inventory

The ingredients you have at home, keyed by ingredient id. Recipes use it for `cookable_portions`, the
`sufficient_ingredients` filter and `cook`.

| Endpoint | Roles | Does |
| --- | --- | --- |
| `GET /inventory/` | Verified | List your inventory, by ingredient name. |
| `GET /inventory/{ingredient_id}/` | Verified | Get one entry. |
| `PUT /inventory/{ingredient_id}/` | Verified | Set the amount you have: 201 when added, 200 when changed. Returns the entry. |
| `DELETE /inventory/{ingredient_id}/` | Verified | Remove the ingredient (204). |

`PUT` sets the amount; it does not add to it.

### Fields

| Field | Type | Rules |
| --- | --- | --- |
| `amount` | decimal | Required, at least 0.01, two decimal places. In the ingredient's `unit`. |

### Inventory entry

```json
{
  "ingredient": {
    "id": 1,
    "photo": "http://localhost:8000/media/ingredient/spaghetti.png",
    "unit": "g",
    "name": "Spaghetti"
  },
  "amount": "500.00"
}
```

### List parameters

- `search` - the ingredient name.

### Errors

- `GET` and `DELETE /inventory/{ingredient_id}/`: 404 when the ingredient isn't in your inventory.
- `PUT /inventory/{ingredient_id}/`: 400 when adding a 51st ingredient.


## Recipes

A recipe starts as an unsubmitted draft. The owner adds categories, photos, instructions and ingredients, then
submits it, and staff accept (publish) or deny it. Recipes submitted by moderators are published straight away.
**Any change to a recipe or its parts makes it an unsubmitted draft again**, published or not.

Published recipes are public. Owners see all of their own, and staff also see submitted ones.

| Endpoint | Roles | Does |
| --- | --- | --- |
| `GET /recipes/` | Anyone | List recipes. Returns recipe objects. |
| `POST /recipes/` | Verified | Create a draft. Returns the detail (201). |
| `GET /recipes/{id}/` | Anyone | Get a recipe's detail. |
| `PATCH /recipes/{id}/` | Owner | Change the recipe's own fields. Returns the detail. |
| `DELETE /recipes/{id}/` | Owner | Delete the recipe (204). |
| `POST /recipes/{id}/photos/` | Owner | Add a photo. Returns it (201). |
| `PATCH /recipes/{id}/photos/{photo_id}/` | Owner | Replace or move a photo. Returns it. |
| `DELETE /recipes/{id}/photos/{photo_id}/` | Owner | Remove a photo (204). |
| `POST /recipes/{id}/instructions/` | Owner | Add a step. Returns it (201). |
| `PATCH /recipes/{id}/instructions/{instruction_id}/` | Owner | Change or move a step. Returns it. |
| `DELETE /recipes/{id}/instructions/{instruction_id}/` | Owner | Remove a step (204). |
| `PUT /recipes/{id}/ingredients/{ingredient_id}/` | Owner | Set how much of an ingredient one serving needs: 201 when added, 200 when changed. |
| `DELETE /recipes/{id}/ingredients/{ingredient_id}/` | Owner | Remove an ingredient (204). |
| `POST /recipes/{id}/submit/` | Owner | Send for review. Returns `{"submit_status"}`: `SUBMITTED`, or `ACCEPTED` for moderators. |
| `POST /recipes/{id}/accept/` | Staff | Publish a submitted recipe. Returns `{"submit_status": "ACCEPTED"}`. |
| `POST /recipes/{id}/deny/` | Staff | Send it back, optionally with a `deny_message`. Returns `{"submit_status": "DENIED"}`. |
| `POST /recipes/{id}/cook/` | Verified | Take the ingredients for `servings` out of your inventory (204). |
| `PUT /recipes/{id}/favourite/` | Verified | Add a published recipe to your favourites (204). |
| `DELETE /recipes/{id}/favourite/` | Verified | Remove it from your favourites (204). |

Photos and instructions are numbered from 1 in display order. Adding one at a `number`, or moving one there,
shifts the others; numbers past the end are clamped, and leaving `number` out appends.

### Fields

Recipe (`POST /recipes/`, `PATCH /recipes/{id}/`):

| Field | Type | Rules |
| --- | --- | --- |
| `name` | string | Required, 2-75 characters. |
| `title` | string | Required, 10-200 characters. |
| `prep_time` | integer | Required, minutes, at least 0. |
| `calories` | integer | Required, per serving, at least 0. |
| `categories` | list of ids | Required, 1-10 categories. |

Photo, at most 10 per recipe:

| Field | Type | Rules |
| --- | --- | --- |
| `photo` | image | Required. |
| `number` | integer | Optional, at least 1. |

Instruction, at most 15 per recipe:

| Field | Type | Rules |
| --- | --- | --- |
| `title` | string | Required, 5-100 characters. |
| `content` | string | Required, 25-2000 characters. |
| `photo` | image | Optional. |
| `number` | integer | Optional, at least 1. |

Ingredient, at most 20 per recipe: `amount` (decimal, at least 0.01, per serving, in the ingredient's `unit`).

Deny: `deny_message` (string, optional, at most 300 characters). Cook: `servings` (integer, at least 1, default 1).

### Recipe object

What lists return:

```json
{
  "id": 1,
  "photo": "http://localhost:8000/media/recipe/aglio.png",
  "user": {
    "id": 1,
    "photo": null,
    "name": "Bob",
    "created_at": "2026-12-16T21:20:19.250706Z"
  },
  "name": "Aglio e olio",
  "title": "Spaghetti with garlic and olive oil",
  "prep_time": 20,
  "calories": 650,
  "created_at": "2026-12-16T21:20:19.643004Z",
  "submit_status": "ACCEPTED",
  "deny_message": null,
  "rating_count": 1,
  "avg_rating": 5.0,
  "favoured": true
}
```

- `photo` is the first photo, or `null`.
- `submit_status` is `UNSUBMITTED`, `SUBMITTED`, `ACCEPTED` or `DENIED`.
- `deny_message` is shown to the owner only; `null` otherwise and when there is none.
- `avg_rating` is `null` without ratings. `favoured` is `null` when anonymous.

### Recipe detail

The recipe object plus its parts, as `GET /recipes/{id}/` returns it (the recipe object's fields shortened to
`...`):

```json
{
  "id": 1,
  "...": "...",
  "cookable_portions": 3,
  "favoured_count": 1,
  "categories": [
    {"id": 1, "photo": "http://localhost:8000/media/category/pasta.png", "name": "Pasta"}
  ],
  "ingredients": [
    {
      "ingredient": {"id": 1, "photo": "http://localhost:8000/media/ingredient/spaghetti.png", "unit": "g", "name": "Spaghetti"},
      "amount": "120.00"
    }
  ],
  "photos": [
    {"id": 1, "number": 1, "photo": "http://localhost:8000/media/recipe/aglio.png"}
  ],
  "instructions": [
    {"id": 1, "number": 1, "photo": null, "title": "Cook the pasta", "content": "Boil the spaghetti in salted water until al dente."}
  ]
}
```

- `cookable_portions` is how many servings your inventory covers; `null` when anonymous or the recipe has no
  ingredients.
- `photos` and `instructions` are in display order. The photo, instruction and ingredient endpoints return the same
  objects as these lists.

### List parameters

- `search` - name and title.
- `user` - author id.
- `submit_status` - default `ACCEPTED`. Any status for your own recipes (with `user` set to your id); `SUBMITTED`
  for staff. Anything else is a 400.
- `categories` - comma-separated ids; recipes in any of them. `favourite_category` - boolean: in one of your
  favourite categories. `favoured` - boolean: your favourite recipes.
- `prep_time_limit` - minutes. `calories_limit` - for all `servings`.
- `servings` - default 1. `sufficient_ingredients` - `true`: only recipes your inventory covers for `servings`.
- `ordering` - `name`, `rating_count`, `avg_rating`, `prep_time`, `calories`, `created_at`. `window` applies to
  `rating_count` and `avg_rating`.

### Errors

- `POST /recipes/`: 429 over 5 recipes in 24 hours (20 for moderators).
- Adding an 11th photo, 16th instruction or 21st ingredient: 400.
- `DELETE /recipes/{id}/ingredients/{ingredient_id}/`: 404 when the recipe doesn't use the ingredient.
- `POST /recipes/{id}/submit/`: 400 when categories, photos, instructions or ingredients are missing; 409 unless the
  recipe is unsubmitted.
- `POST /recipes/{id}/accept/` and `POST /recipes/{id}/deny/`: 409 unless the recipe is submitted.
- `POST /recipes/{id}/cook/`: 400 when your inventory doesn't have enough.
- `POST /recipes/{id}/cook/` and `PUT /recipes/{id}/favourite/`: 404 for recipes that aren't published.
  `DELETE /recipes/{id}/favourite/` works for any recipe.


## Ratings

Ratings of published recipes, one per user and recipe.

| Endpoint | Roles | Does |
| --- | --- | --- |
| `GET /ratings/` | Anyone | List ratings. |
| `POST /ratings/` | Verified | Rate a published recipe. Returns the rating (201). |
| `GET /ratings/{id}/` | Anyone | Get a rating. |
| `PATCH /ratings/{id}/` | Author | Change `stars`, `content` or `photo`. Returns the rating and sets `edited_at`. |
| `DELETE /ratings/{id}/` | Author | Delete the rating (204). |
| `PUT /ratings/{id}/like/` | User | Like a rating (204). |
| `DELETE /ratings/{id}/like/` | User | Take the like back (204). |

Authors can still change or delete a rating after its recipe is unpublished, and a like can always be taken back.

### Fields

| Field | Type | Rules |
| --- | --- | --- |
| `recipe` | id | Required, a published recipe. Create only. |
| `stars` | integer | Required, 0-5. |
| `content` | string | Optional, 10-500 characters. |
| `photo` | image | Optional. |

### Rating object

```json
{
  "id": 1,
  "photo": "http://localhost:8000/media/rating/mine.png",
  "stars": 5,
  "content": "Simple and very good.",
  "created_at": "2026-12-16T21:20:19.675745Z",
  "edited_at": null,
  "like_count": 1,
  "liked": true,
  "user": {
    "id": 2,
    "photo": "http://localhost:8000/media/user/alice.png",
    "name": "Alice",
    "created_at": "2026-12-16T21:20:19.391078Z"
  },
  "recipe": {
    "id": 1,
    "photo": "http://localhost:8000/media/recipe/aglio.png",
    "user": {"id": 1, "photo": null, "name": "Bob", "created_at": "2026-12-16T21:20:19.250706Z"},
    "name": "Aglio e olio",
    "title": "Spaghetti with garlic and olive oil",
    "prep_time": 20,
    "calories": 650,
    "created_at": "2026-12-16T21:20:19.643004Z"
  }
}
```

- `edited_at` is `null` until the rating is changed. `liked` is `null` when anonymous.

### List parameters

- `search` - the content.
- `recipe`, `user` - ids.
- `liked` - boolean; ignored when anonymous.
- `has_content` - default `true`: only ratings with text or a photo; `false` includes ratings with stars only.
- `ordering` - `like_count`, `created_at`, `stars`.

### Errors

- `POST /ratings/`: 400 when you already rated the recipe; 429 over 15 ratings in 24 hours.
- `GET /ratings/{id}/`: 404 while the recipe is unpublished.
