from django.conf import settings
from django.urls import include, path
from rest_framework.routers import SimpleRouter

import recipes.views.auth as AuthViews
import recipes.views.categorical as CategoricalViews
import recipes.views.media as MediaViews
import recipes.views.rating as RatingViews
import recipes.views.recipe as RecipeViews
import recipes.views.user as UserViews

router = SimpleRouter()
router.register('users', UserViews.UserViewSet, basename='user')
router.register('auth', AuthViews.AuthViewSet, basename='auth')
router.register('categories', CategoricalViews.CategoryViewSet, basename='category')
router.register('ingredients', CategoricalViews.IngredientViewSet, basename='ingredient')
router.register('inventory', CategoricalViews.InventoryViewSet, basename='inventory')
router.register('recipes', RecipeViews.RecipeViewSet, basename='recipe')
router.register('ratings', RatingViews.RatingViewSet, basename='rating')

urlpatterns = [
    path('', include(router.urls)),
]

if not settings.APP_USE_S3:
    urlpatterns += [path(f'{settings.MEDIA_URL.strip("/")}/<path:path>', MediaViews.serve)]
