from django.conf import settings
from django.urls import include, path
from rest_framework.routers import SimpleRouter

import recipes.views.auth as AuthViews
import recipes.views.categorical as CategoricalViews
import recipes.views.media as MediaViews
import recipes.views.recipe as RecipeViews
import recipes.views.user as UserViews

router = SimpleRouter()
router.register('users', UserViews.UserViewSet, basename='user')
router.register('auth', AuthViews.AuthViewSet, basename='auth')

urlpatterns = [
    path('', include(router.urls)),
    path('category', CategoricalViews.CategoryView.as_view()),
    path('category/<int:category_id>', CategoricalViews.CategoryView.as_view()),
    path('category/change-favourite/<int:category_id>', CategoricalViews.CategoryFavourView.as_view()),
    path('category/filter/paged', CategoricalViews.CategoryFilterView.as_view()),
    path('ingredient', CategoricalViews.IngredientView.as_view()),
    path('ingredient/<int:ingredient_id>', CategoricalViews.IngredientView.as_view()),
    path('ingredient/inventory/<int:ingredient_id>', CategoricalViews.IngredientInventoryView.as_view()),
    path('ingredient/filter/paged', CategoricalViews.IngredientFilterView.as_view()),
    path('recipe', RecipeViews.RecipeView.as_view()),
    path('recipe/<int:recipe_id>', RecipeViews.RecipeView.as_view()),
    path('recipe/photo/<int:id>', RecipeViews.RecipePhotoView.as_view()),
    path('recipe/instruction/<int:id>', RecipeViews.RecipeInstructionView.as_view()),
    path('recipe/ingredient/<int:recipe_id>/<int:ingredient_id>', RecipeViews.RecipeIngredientView.as_view()),
    path('recipe/submit/<int:recipe_id>', RecipeViews.RecipeSubmitView.as_view()),
    path('recipe/accept/<int:recipe_id>', RecipeViews.RecipeAcceptView.as_view()),
    path('recipe/deny/<int:recipe_id>', RecipeViews.RecipeDenyView.as_view()),
    path('recipe/cook/<int:recipe_id>', RecipeViews.RecipeCookView.as_view()),
    path('recipe/change-favourite/<int:recipe_id>', RecipeViews.RecipeFavourView.as_view()),
    path('recipe/detail/<int:recipe_id>', RecipeViews.RecipeDetailView.as_view()),
    path('recipe/filter/paged', RecipeViews.RecipeFilterView.as_view()),
    path('rating/<int:id>', RecipeViews.RatingView.as_view()),
    path('rating/change-liked/<int:rating_id>', RecipeViews.RatingLikeView.as_view()),
    path('rating/filter/paged', RecipeViews.RatingFilterView.as_view()),
]

if not settings.APP_USE_S3:
    urlpatterns += [path('media/<path:path>', MediaViews.ServeStaticView.as_view())]
