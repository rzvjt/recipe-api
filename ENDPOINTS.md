## Users - /users/

Errors use DRF's shape: `{"detail": "..."}` or `{"field": ["..."]}`. Lists are paginated:
`{"count": 42, "next": "<url>|null", "previous": "<url>|null", "results": [...]}`.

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


## Category - /category/:

- **Create Category**: `POST /category`
    
    _Roles_: Admin, Moderator

    _Request Body_:
    ```json
    {
      "photo": <@file.jpg>,
      "name": "Category Name",
      "about": "A category." // Optional
    }
    ```

- **Update Category**: `PUT /category/<category_id>`
    
    _Roles_: Admin, Moderator

    _Request Body_:
    ```json
    {
      "photo": <@file.jpg>,
      "name": "New Category Name",
      "about": "A new category."
    }
    ```

- **Delete Category**: `DELETE /category/<category_id>`

    _Roles_: Admin, Moderator (if the category isn't listed in any recipe)

- **Toggle Category Favoured Status**: `POST /category/change-favourite/<category_id>`

    - Adds the category to user's favourites and vice versa

    _Roles_: Verified

- **Filter and Search for Categories**: `GET /category/filter/paged`

    - Filters and orders categories by criteria
    - Receive paginated response

    _Roles_: All

    _Ordering Parameters_:
    ```json
    [
      "name",
      "recipe_count",
      "self_recipe_count"
    ]
    ```
    _Query Parameters_:
    ```json
    {
      "favoured": false, // False -> All
      "search_string": "Spanish",
      "order_by": ["name", "-recipe_count"],
      "order_time_window": 7, // In days
      "page": 1,
      "page_size": 50
    }
    ```
    _Response_:
    ```json
    {
      "count": 20, // From all pages
      "page": 1,
      "page_size": 50,
      "results": [
        {
          "id": 1,
          "photo": "URL/to/photo",
          "name": "Category Name",
          "about": "This is a category.",
          "recipe_count": 20,
          "self_recipe_count": 3,
          "favoured": true
        },
        ...
      ]
    }
    ```

## Ingredient - /ingredient/:

- **Create Ingredient**: `POST /ingredient`
    
    _Roles_: Admin, Moderator

    _Request Body_:
    ```json
    {
      "photo": <@file.jpg>,
      "name": "Ingredient Name",
      "unit": "g",
      "about": "An ingredient." // Optional
    }
    ```

- **Update Ingredient**: `PUT /ingredient/<ingredient_id>`
    
    _Roles_: Admin, Moderator

    _Request Body_:
    ```json
    {
      "photo": <@file.jpg>,
      "name": "Ingredient New Name",
      "unit": "kg",
      "about": "A new ingredient."
    }
    ```

- **Delete Ingredient**: `DELETE /ingredient/<ingredient_id>`
    
    - _Roles_: Admin, Moderator (if the ingredient isn't used in any recipe)

- **Add Ingredient to Inventory**: `POST /ingredient/inventory/<ingredient_id>`

    - Adds, adds amount, subtracts amount or removes ingredient from user's inventory
    - Inventory is for searching recipes user has sufficient ingredients for

    _Roles_: Verified

    _Request Body_:
    ```json
    {
      "amount": 10.50
    }
    ```

- **Remove Ingredient from Inventory**: `DELETE /ingredient/inventory/<ingredient_id>`
    
    - Remove ingredient completely from user's inventory

    _Roles_: Verified

- **Filter and Search for Ingredients**: `GET /ingredient/filter/paged`

    - Filters and orders ingredients by criteria
    - Receive paginated response

    _Roles_: All

    _Ordering Parameters_:
    ```json
    [
      "name", 
      "recipe_count", 
      "self_recipe_count"
    ]
    ```
    _Query Parameters_:
    ```json
    {
      "owned": false, // False -> All
      "used": true, // False -> All
      "search_string": "Red Tomato",
      "order_by": ["-self_recipe_count", "name"],
      "order_time_window": 7, // In days
      "page": 1,
      "page_size": 50
    }
    ```
    _Response_:
    ```json
    {
      "count": 43, // From all pages
      "page": 1,
      "page_size": 50,
      "results": [
        {
          "id": 1,
          "photo": "URL/to/photo",
          "name": "Ingredient Name",
          "unit": "kg",
          "about": "An ingredient.",
          "self_recipe_count": 5,
          "recipe_count": 20,
          "self_amount": 1.50
        },
        ...
      ]
    }
    ```

## Recipe - /recipe/:

- **Create Recipe**: `POST /recipe`

    _Roles_: Verified

    _Request Body_:
    ```json
    {
      "categories": [1, 2], // List of IDs
      "name": "Recipe Name",
      "title": "Recipe Title",
      "prep_time": 30,
      "calories": 1350
    }
    ```

- **Update Recipe**: `PUT /recipe/<recipe_id>`
    
    _Roles_: Verified (creator of the recipe)

    _Request Body_:
    ```json
    {
      "categories": [2, 3], // List of IDs
      "name": "Recipe New Name",
      "title": "Recipe New Title",
      "prep_time": 25,
      "calories": 1500
    }
    ```

- **Delete Recipe**: `DELETE /recipe/<recipe_id>`

    _Roles_: Verified (creator of the recipe)

- **Add Recipe Photo**: `POST /recipe/photo/<recipe_id>`

    _Roles_: Verified (creator of the recipe)

    _Request Body_:
    ```json
    {
      "photo": <@file.jpg>,
      "number": 1
    }
    ```

- **Update Recipe Photo**: `PUT /recipe/photo/<photo_id>`
    
    _Roles_: Verified (creator of the recipe)

    _Request Body_:
    ```json
    {
      "photo": <@file.jpg>,
      "number": 2
    }
    ```

- **Remove Recipe Photo**: `DELETE /recipe/photo/<photo_id>`

    _Roles_: Verified (creator of the recipe)

- **Add Recipe Instruction**: `POST /recipe/instruction/<recipe_id>`

    _Roles_: Verified (creator of the recipe)

    _Request Body_:
    ```json
    {
      "photo": <@file.jpg>,
      "number": 1,
      "title": "Instruction Title", 
      "content": "Instruction Content"
    }
    ```

- **Update Recipe Instruction**: `PUT /recipe/instruction/<instruction_id>`

    _Roles_: Verified (creator of the recipe)

    _Request Body_:
    ```json
    {
      "photo": <@file.jpg>,
      "number": 2,
      "title": "New Instruction Title", 
      "content": "New Instruction Content"
    }
    ```

- **Remove Recipe Instruction**: `DELETE /recipe/instruction/<instruction_id>`

    _Roles_: Verified (creator of the recipe)

- **Add Ingredient to Recipe**: `POST /recipe/ingredient/<recipe_id>/<ingredient_id>`

    - Adds, adds amount, subtracts amount or removes ingredient from recipe

    _Roles_: Verified (creator of the recipe)

    _Request Body_:
    ```json
    {
      "amount": 10.50
    }
    ```

- **Remove Ingredient from Recipe**: `DELETE /recipe/ingredient/<recipe_id>/<ingredient_id>`

    - Remove ingredient completely from recipe

    _Roles_: Verified (creator of the recipe)

- **Submit Recipe**: `PUT /recipe/submit/<recipe_id>`

    - Checks if needed instruction etc. are present and recipe is unsubmitted
    - Submits recipe to be accepted or denied by moderators
    - If submitted by moderator then gets automatically accepted

    _Roles_: Verified (creator of the recipe)

- **Accept Recipe Submission**: `PUT /recipe/accept/<recipe_id>`

    - Makes recipe publicly visible 

    _Roles_: Admin, Moderator

- **Deny Recipe Submission**: `PUT /recipe/deny/<recipe_id>`

    - Removes recipe from submitted to be edited

    _Roles_: Admin, Moderator

- **"Cook" Recipe**: `POST /recipe/cook/<recipe_id>`
    
    - Removes amount of ingredients needed to cook the recipe from the user's ingredient inventory

    _Roles_: Verified

    _Request Body_:
    ```json
    {
      "servings": 3 // Optional
    }
    ```

- **Toggle Recipe Favoured Status**: `POST /recipe/change-favourite/<recipe_id>`
    
    - Adds the recipe to user's favourites and vice versa

    _Roles_: Verified

- **Get Recipe Detail**: `GET /recipe/detail/<recipe_id>`

    - Receive detail of visible recipe

    _Roles_: All

    _Response_:
    ```json
    {
      "id": 2,
      "submit_status": "ACCEPTED",
      "deny_message": null,
      "user": {
        "id": 1,
        "photo": "URL/to/photo",
        "name": "Jane",
        "created_at": "2023-03-11T00:00:00Z"
      },
      "name": "Recipe Name",
      "title": "Recipe Title",
      "prep_time": 25,
      "calories": 1240,
      "created_at": "2023-07-11T00:00:00Z",
      "rating_count": 1355,
      "avg_rating": 3.24,
      "favoured": false,
      "photo": "URL/to/photo",
      "cookable_portions": 3,
      "favoured_count": 124,
      "categories": [
        {
          "id": 1,
          "photo": "URL/to/photo",
          "name": "Italian"
        },
        ...
      ],
      "ingredients": [
        {
          "ingredient": {
            "id": 2,
            "photo": "URL/to/photo",
            "unit": "kg",
            "name": "Tomatoes"
          },
          "amount": 10.50
        },
        ...
      ],
      "photos": [
        {
          "id": 1,
          "photo": "URL/to/photo"
        },
        ...
      ],
      "instructions": [
        {
          "id": 1,
          "photo": "URL/to/photo",
          "title": "Title of instruction",
          "content": "Content of instruction"
        },
        ...
      ]
    }
    ```

- **Filter and Search for Recipes**: `GET /recipe/filter/paged`

    - Filters and orders visible recipes by criteria
    - Receive paginated response

    _Roles_: All

    _Ordering Parameters_:
    ```json
    [
      "name", 
      "rating_count", 
      "avg_rating", 
      "prep_time", 
      "calories", 
      "created_at"
    ]
    ```
    _Query Parameters_:
    ```json
    {
      "categories": [1, 4, 65, 221], // List IDs, has to have all
      "user": 234,
      "submit_status": "ACCEPTED", // Optional, role-gated
      "calories_limit": 112,
      "servings": 12, // For calories_limit and sufficient_ingredients
      "prep_time_limit": 30,
      "favourite_category": false, // False -> All
      "sufficient_ingredients": false, // False -> All, inventory items
      "favoured": true, // False -> All
      "search_string": "Italian Pizza",
      "order_by": ["name", "-created_at"],
      "order_time_window": 7, // In days
      "page": 1,
      "page_size": 25
    }
    ```
    _Response_:
    ```json
    {
      "count": 50, // From all pages
      "page": 1,
      "page_size": 25,
      "results": [
        {
          "id": 2,
          "submit_status": "ACCEPTED",
          "deny_message": null,
          "user": {
            "id": 1,
            "photo": "URL/to/photo",
            "name": "Jane",
            "created_at": "2023-03-11T00:00:00Z"
          },
          "name": "Recipe Name",
          "title": "Recipe Title",
          "prep_time": 25,
          "calories": 1240,
          "created_at": "2023-07-11T00:00:00Z",
          "rating_count": 1355,
          "avg_rating": 3.24,
          "favoured": false,
          "photo": "URL/to/photo"
        },
        ...
      ]
    }
    ```

## Rating - /rating/:

- **Create Rating**: `POST /rating/<recipe_id>`
    
    _Roles_: Verified

    _Request Body_:
    ```json
    {
      "photo": <@file.jpg>, // Optional
      "stars": 5,
      "content": "I really liked this." // Optional
    }
    ```

- **Update Rating**: `PUT /rating/<rating_id>`
    
    _Roles_: Verified (creator of the rating)

    _Request Body_:
    ```json
    {
      "photo": <@file.jpg>,
      "stars": 1,
      "content": "I really disliked this."
    }
    ```

- **Delete Rating**: `DELETE /rating/<rating_id>`
    
    _Roles_: Verified (creator of the rating)

- **Toggle Rating Liked Status**: `POST /rating/change-liked/<rating_id>`
    
    - Likes or unlikes rating

    _Roles_: User, Verified, Moderator

- **Filter and Search for Ratings**: `GET /rating/filter/paged`

    - Filters and orders visible ratings by criteria
    - Receive paginated response

    _Roles_: All

    _Ordering Parameters_:
    ```json
    [
      "like_count",
      "created_at",
      "stars"
    ]
    ```
    _Query Parameters_:
    ```json
    {
      "user": 1,
      "recipe": 44, // Accepted only
      "liked": false, // False -> All
      "has_content": true, // False -> All
      "search_string": "Disliked pizza",
      "order_by": ["-like_count", "created_at"],
      "page": 1,
      "page_size": 25
    }
    ```
    _Response_:
    ```json
    {
      "count": 13, // From all pages
      "page": 1,
      "page_size": 25,
      "results": [
        {
          "id": 131,
          "photo": "URL/to/photo",
          "stars": 2,
          "content": "Content",
          "created_at": "2011-10-05T14:48:00.000Z", 
          "edited_at": "2017-10-05T14:48:00.000Z", 
          "like_count": 131, 
          "liked": false,
          // If user is not specified:
          "user": {
            "id": 2,
            "photo": "URL/to/photo",
            "name": "John",
            "created_at": "2022-05-12T04:00:00Z"
          },
          // If recipe is not specified:
          "recipe": {
            "id": 2,
            "photo": "URL/to/photo",
            "user": {
              "id": 1,
              "photo": "URL/to/photo",
              "name": "Jane",
              "created_at": "2023-03-11T00:00:00Z"
            },
            "name": "Recipe Name",
            "title": "Recipe Title",
            "prep_time": 25,
            "calories": 1240,
            "created_at": "2023-07-11T00:00:00Z"
          }
        },
        ...
      ]
    }
    ```
