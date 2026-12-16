## Users - /users/

Errors use DRF's shape: `{"detail": "..."}` or `{"field": ["..."]}`. Lists are paginated:
`{"count": 42, "next": "<url>|null", "previous": "<url>|null", "results": [...]}`. Optional text fields (`about`,
`content`) are `""` when empty. `photo` fields are absolute URLs; with local storage they are served under `/media/`.

| Method & path | Roles | Body | Response |
| --- | --- | --- | --- |
| `GET /users/` | All | | 200, paginated user rows |
| `POST /users/` | All | multipart: `email`, `name`, `password`, `about`?, `photo`? | 201 `{"id", "token"}`; sends the verification email |
| `GET /users/{id}/` | All | | 200, user row; 404 if missing or banned |
| `GET /users/me/` | User | | 200, own row (+ `email`, `moderator`, `verified`) |
| `PATCH /users/me/` | User | `name`?, `about`?, `photo`? | 200, own row |
| `DELETE /users/me/` | User | | 204; deletes the account and its content |
| `POST /users/{id}/report/` | User | | 201; 400 for yourself or a repeat; 429 over the report quota |
| `POST /users/{id}/ban/` | Moderator, Admin | | 204; deletes the account and content, keeps the email blocked |
| `DELETE /users/{id}/reports/` | Moderator, Admin | | 204; dismisses the user's reports |
| `PUT /users/{id}/moderator/` | Admin | | 204; grants moderator |
| `DELETE /users/{id}/moderator/` | Admin | | 204; revokes moderator |

Moderators cannot ban or dismiss reports of other moderators: those return 404.

**User row**: `id`, `photo` (absolute URL or null), `name`, `about`, `created_at`, `recipe_count` (published recipes),
`rating_count` and `avg_rating` (ratings their recipes received; `avg_rating` is null without any). Moderators and
admins also get `email`, `moderator` and `report_count`.

**List query parameters**:

- `search` - words matched against the name.
- `ordering` - comma-separated, `-` for descending: `name`, `created_at`, `recipe_count`, `rating_count`,
  `avg_rating`, and `report_count` for moderators and admins. Default: by id.
- `window` - days; the counts and average used for ordering only consider that many recent days.
- `moderator` - `true`/`false`; admins only, ignored otherwise.
- `page`, `page_size` (default 20, at most 100).


## Authentication - /auth/

| Method & path | Roles | Body | Response |
| --- | --- | --- | --- |
| `POST /auth/login/` | All | `email`, `password` | 200 `{"token"}`; 429 over 20/min per IP or 5/min per email |
| `POST /auth/token/` | User | | 200 `{"token"}`, a fresh token |
| `PATCH /auth/credentials/` | User | `password`, `email`?, `new_password`? | 200 `{"token"}`; older tokens stop working; a new email has to be verified again |
| `POST /auth/email-verification/` | User | | 204; resends the code; 400 if already verified; 429 over the email quota |
| `PUT /auth/email-verification/` | User | `code` | 204; marks the email verified |
| `POST /auth/password-reset/` | All | `email` | 204 whether or not the email exists; 429 over the email quota |
| `POST /auth/password-reset/validate/` | All | `user`, `code` | 204 if the reset link is valid, else 400 |
| `PUT /auth/password-reset/` | All | `user`, `code`, `password` | 200 `{"token"}`; older tokens stop working; also verifies the email |

Emailed links point to `APP_FRONTEND_URL`: `/verify-email?code=...` and `/reset-password?user=...&code=...`.
Tokens go in `Authorization: Bearer <token>`.


## Categories - /categories/

| Method & path | Roles | Body | Response |
| --- | --- | --- | --- |
| `GET /categories/` | All | | 200, paginated category rows |
| `POST /categories/` | Moderator, Admin | multipart: `photo`, `name`, `about`? | 201, the new category row |
| `GET /categories/{id}/` | All | | 200, category row |
| `PATCH /categories/{id}/` | Moderator, Admin | any of `photo`, `name`, `about` | 200, category row |
| `DELETE /categories/{id}/` | Moderator, Admin | | 204; 403 for moderators when published recipes use it (admins only) |
| `PUT /categories/{id}/favourite/` | Verified | | 204; adds to favourites |
| `DELETE /categories/{id}/favourite/` | Verified | | 204; removes from favourites |

**Category row**: `id`, `photo`, `name`, `about`, `recipe_count` (published recipes in it), `self_recipe_count` (your
own recipes in it, any status; 0 when anonymous), `favoured` (null when anonymous).

**List query parameters**: `search` (name); `favoured` (`true`/`false`, ignored when anonymous); `ordering` from
`name`, `recipe_count`, `self_recipe_count`; `window` (days, applies to `recipe_count`); `page`, `page_size`.


## Ingredients - /ingredients/

| Method & path | Roles | Body | Response |
| --- | --- | --- | --- |
| `GET /ingredients/` | All | | 200, paginated ingredient rows |
| `POST /ingredients/` | Moderator, Admin | multipart: `photo`, `unit`, `name`, `about`? | 201, the new ingredient row |
| `GET /ingredients/{id}/` | All | | 200, ingredient row |
| `PATCH /ingredients/{id}/` | Moderator, Admin | any of `photo`, `unit`, `name`, `about` | 200, ingredient row |
| `DELETE /ingredients/{id}/` | Moderator, Admin | | 204; 403 for moderators when published recipes use it (admins only) |

`unit` is one of `g`, `kg`, `ml`, `l`, `tsp`, `tbsp`, `cup`, `pcs`, `pinch`.

**Ingredient row**: `id`, `photo`, `unit`, `name`, `about`, `recipe_count` (published recipes using it),
`self_recipe_count` (your own recipes using it, any status), `self_amount` (how much is in your inventory, as a
string like `"1.50"`; null if none or anonymous).

**List query parameters**: `search` (name); `owned` and `used` (`true`/`false`: in your inventory / in your own
recipes; ignored when anonymous); `ordering` from `name`, `recipe_count`, `self_recipe_count`; `window` (days,
applies to `recipe_count`); `page`, `page_size`.


## Inventory - /inventory/

Your ingredients at home, keyed by ingredient id. Recipes use it for `cookable_portions`. Roles: Verified.

| Method & path | Body | Response |
| --- | --- | --- |
| `GET /inventory/` | | 200, paginated `{"ingredient": {id, photo, unit, name}, "amount": "1.50"}`, by name; `?search=` |
| `GET /inventory/{ingredient_id}/` | | 200, one entry; 404 if not in your inventory |
| `PUT /inventory/{ingredient_id}/` | `amount` (at least 0.01) | 201 when added, 200 when changed; sets the amount, does not add to it. 400 over the 50-item limit |
| `DELETE /inventory/{ingredient_id}/` | | 204 |


## Recipes - /recipes/

A recipe starts as an unsubmitted draft. The owner adds categories, photos, instructions and ingredients, then
submits it; a moderator accepts (publishes) or denies it. Moderators' own submissions are published directly.
**Any edit to a recipe or its parts turns it back into an unsubmitted draft**, published or not.

Who sees what: published recipes are public; owners see all of their own; moderators and admins also see submitted
ones. Anything else is a 404.

| Method & path | Roles | Body | Response |
| --- | --- | --- | --- |
| `GET /recipes/` | All | | 200, paginated recipe rows |
| `POST /recipes/` | Verified | `name`, `title`, `prep_time`, `calories`, `categories` (ids, at most 10) | 201, recipe detail; 429 over the daily quota (5, moderators 20) |
| `GET /recipes/{id}/` | All | | 200, recipe detail |
| `PATCH /recipes/{id}/` | Owner | any of the create fields | 200, recipe detail |
| `DELETE /recipes/{id}/` | Owner | | 204 |
| `POST /recipes/{id}/photos/` | Owner | multipart: `photo`, `number`? | 201 `{id, number, photo}`; at most 10 |
| `PATCH /recipes/{id}/photos/{photo_id}/` | Owner | `photo`?, `number`? | 200 `{id, number, photo}` |
| `DELETE /recipes/{id}/photos/{photo_id}/` | Owner | | 204 |
| `POST /recipes/{id}/instructions/` | Owner | multipart: `title`, `content`, `photo`?, `number`? | 201 `{id, number, photo, title, content}`; at most 15 |
| `PATCH /recipes/{id}/instructions/{instruction_id}/` | Owner | any of the above | 200, the instruction |
| `DELETE /recipes/{id}/instructions/{instruction_id}/` | Owner | | 204 |
| `PUT /recipes/{id}/ingredients/{ingredient_id}/` | Owner | `amount` (per serving, at least 0.01) | 201 when added, 200 when changed `{ingredient, amount}`; sets, does not add; at most 20 |
| `DELETE /recipes/{id}/ingredients/{ingredient_id}/` | Owner | | 204 |
| `POST /recipes/{id}/submit/` | Owner | | 200 `{"submit_status"}`; 400 if categories, photos, instructions or ingredients are missing; 409 unless unsubmitted |
| `POST /recipes/{id}/accept/` | Moderator, Admin | | 200 `{"submit_status": "ACCEPTED"}`; 409 unless submitted |
| `POST /recipes/{id}/deny/` | Moderator, Admin | `deny_message`? | 200 `{"submit_status": "DENIED"}`; 409 unless submitted |
| `POST /recipes/{id}/cook/` | Verified | `servings`? (default 1) | 204; takes the ingredients out of your inventory; 400 if you don't have enough |
| `PUT /recipes/{id}/favourite/` | Verified | | 204; published recipes only |
| `DELETE /recipes/{id}/favourite/` | Verified | | 204 |

Photos and instructions are numbered from 1 in display order. Adding or moving one to a `number` shifts the others;
numbers past the end are clamped, and leaving `number` out appends.

**Recipe row**: `id`, `photo` (the first photo or null), `user` `{id, photo, name, created_at}`, `name`, `title`,
`prep_time`, `calories` (per serving), `created_at`, `submit_status`, `deny_message` (owner only; null when there is none),
`rating_count`, `avg_rating` (null without ratings), `favoured` (null when anonymous).

**Recipe detail**: the row plus `cookable_portions` (how many servings your inventory covers; null when anonymous or
the recipe has no ingredients), `favoured_count`, `categories` `[{id, photo, name}]`, `ingredients`
`[{ingredient: {id, photo, unit, name}, amount}]`, `photos` and `instructions` (in order).

**List query parameters**:

- `search` - words matched against name and title.
- `user` - author id. `submit_status` - defaults to `ACCEPTED`; any status for your own recipes (with `user` set to
  your id), `SUBMITTED` for moderators and admins; otherwise 400.
- `categories` - comma-separated ids, any of them. `favourite_category`, `favoured` (`true`, signed in).
- `prep_time_limit` (minutes), `calories_limit` (for all servings), `servings` (default 1),
  `sufficient_ingredients` (`true`: recipes your inventory covers for `servings`).
- `ordering` from `name`, `rating_count`, `avg_rating`, `prep_time`, `calories`, `created_at`; `window` (days,
  applies to `rating_count` and `avg_rating`); `page`, `page_size`.


## Ratings - /ratings/

Ratings of published recipes; one per user and recipe.

| Method & path | Roles | Body | Response |
| --- | --- | --- | --- |
| `GET /ratings/` | All | | 200, paginated rating rows |
| `POST /ratings/` | Verified | `recipe` (id of a published recipe), `stars` (0-5), `content`? (10-500 characters), `photo`? (multipart) | 201, the rating row; 400 if already rated; 429 over the daily quota (15) |
| `GET /ratings/{id}/` | All | | 200, rating row; 404 while the recipe is unpublished |
| `PATCH /ratings/{id}/` | Author | any of `stars`, `content`, `photo` | 200, rating row; sets `edited_at` |
| `DELETE /ratings/{id}/` | Author | | 204 |
| `PUT /ratings/{id}/like/` | User | | 204 |
| `DELETE /ratings/{id}/like/` | User | | 204 |

Authors can still edit or delete their rating while the recipe is unpublished, and a like can always be taken back.

**Rating row**: `id`, `photo`, `stars`, `content`, `created_at`, `edited_at` (null until edited), `like_count`,
`liked` (null when anonymous), `user` `{id, photo, name, created_at}`, `recipe` `{id, photo, user, name, title,
prep_time, calories, created_at}`.

**List query parameters**: `recipe`, `user` (ids); `liked` (`true`/`false`, ignored when anonymous); `has_content`
(default `true`: only ratings with text or a photo; `false` includes star-only ones); `search` (content);
`ordering` from `like_count`, `created_at`, `stars`; `page`, `page_size`.
