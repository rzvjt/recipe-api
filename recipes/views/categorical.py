import logging

from django.db import transaction
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

import recipes.queries as queries
import recipes.serializers.categorical as serializers
from recipes.filters import CategoryFilterSet, IngredientFilterSet, NormalizedSearchFilter
from recipes.models.categorical import Category, Ingredient, UserIngredient
from recipes.models.recipe import Recipe, SubmitStatuses
from recipes.models.user import User
from recipes.permissions import IsAdminOrModerator, IsVerified, is_admin
from recipes.views.base import ActionConfigMixin, actor

log = logging.getLogger(__name__)


class CatalogViewSet(
    ActionConfigMixin,
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """
    Shared by categories and ingredients: anyone can browse; moderators and admins create, edit (PATCH only:
    the photo is required, so a full PUT would mean re-uploading it) and delete. Deleting an entry that
    published recipes use is reserved to admins.
    """

    lookup_value_regex = r'\d+'
    permission_classes = [AllowAny]
    permission_classes_by_action = {
        'create': [IsAdminOrModerator],
        'partial_update': [IsAdminOrModerator],
        'destroy': [IsAdminOrModerator],
    }
    search_fields = ['name']
    ordering_fields = ['name', 'recipe_count', 'self_recipe_count']
    model: type
    stats = None  # staticmethod(user) -> annotations
    kind: str

    def get_ordering_fields(self, request):
        return self.ordering_fields

    def get_user(self):
        user = self.request.user
        return user if isinstance(user, User) else None

    def get_queryset(self):
        return self.model.objects.annotate(**self.stats(self.get_user()))

    def annotated(self, instance):
        """The saved instance re-read with its stats, for the response."""
        return self.get_serializer(self.get_queryset().get(pk=instance.pk)).data

    @transaction.atomic
    def create(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        instance = serializer.save()
        log.info('%s created - %s %s, moderator %s', self.kind.capitalize(), self.kind, instance.pk, actor(request))
        return Response(self.annotated(instance), status=status.HTTP_201_CREATED)

    @transaction.atomic
    def partial_update(self, request, pk=None):
        serializer = self.get_serializer(self.get_object(), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        instance = serializer.save()
        log.info('%s updated - %s %s, moderator %s', self.kind.capitalize(), self.kind, instance.pk, actor(request))
        return Response(self.annotated(instance))

    def used_by_published_recipes(self, instance) -> bool:
        raise NotImplementedError

    @transaction.atomic
    def perform_destroy(self, instance):
        if not is_admin(self.request) and self.used_by_published_recipes(instance):
            raise PermissionDenied(f'only an admin can delete a {self.kind} used by published recipes.')
        instance_id = instance.pk
        instance.delete()
        log.info(
            '%s deleted - %s %s, moderator %s', self.kind.capitalize(), self.kind, instance_id, actor(self.request)
        )


class CategoryViewSet(CatalogViewSet):
    """
    GET  /categories/                 ?search=, ?favoured=, ?ordering=, ?window=, ?page=
    POST /categories/                 multipart: photo, name, about?
    GET|PATCH|DELETE /categories/{id}/
    PUT|DELETE /categories/{id}/favourite/
    """

    model = Category
    stats = staticmethod(queries.category_stats)
    kind = 'category'
    serializer_class = serializers.CategorySerializer
    filterset_class = CategoryFilterSet
    windowed_ordering = {'recipe_count': queries.category_recipe_count}
    permission_classes_by_action = {**CatalogViewSet.permission_classes_by_action, 'favourite': [IsVerified]}

    def used_by_published_recipes(self, instance):
        return Recipe.objects.filter(categories=instance, submit_status=SubmitStatuses.ACCEPTED).exists()

    @action(detail=True, methods=['put', 'delete'])
    def favourite(self, request, pk=None):
        category = get_object_or_404(Category, pk=pk)
        if request.method == 'PUT':
            category.favoured_by.add(request.user)
        else:
            category.favoured_by.remove(request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class IngredientViewSet(CatalogViewSet):
    """
    GET  /ingredients/                ?search=, ?owned=, ?used=, ?ordering=, ?window=, ?page=
    POST /ingredients/                multipart: photo, unit, name, about?
    GET|PATCH|DELETE /ingredients/{id}/
    """

    model = Ingredient
    stats = staticmethod(queries.ingredient_stats)
    kind = 'ingredient'
    serializer_class = serializers.IngredientSerializer
    filterset_class = IngredientFilterSet
    windowed_ordering = {'recipe_count': queries.ingredient_recipe_count}

    def used_by_published_recipes(self, instance):
        return Recipe.objects.filter(
            recipeingredient__ingredient=instance, submit_status=SubmitStatuses.ACCEPTED
        ).exists()


class InventoryViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet
):
    """
    The requesting user's ingredients at home, keyed by ingredient id.

    GET    /inventory/                  ?search= (ingredient name), ?page=
    GET    /inventory/{ingredient_id}/
    PUT    /inventory/{ingredient_id}/  {"amount": "1.50"}: sets the amount (201 when newly added)
    DELETE /inventory/{ingredient_id}/
    """

    permission_classes = [IsVerified]
    serializer_class = serializers.InventorySerializer
    lookup_field = 'ingredient'
    lookup_value_regex = r'\d+'
    filter_backends = [NormalizedSearchFilter]
    search_fields = ['ingredient__name']

    def get_queryset(self):
        entries = UserIngredient.objects.filter(user=self.request.user).select_related('ingredient')
        return entries.order_by('ingredient__name', 'pk')

    @transaction.atomic
    def update(self, request, ingredient=None):
        ingredient = get_object_or_404(Ingredient, pk=ingredient)
        entry = self.get_queryset().select_for_update().filter(ingredient=ingredient).first()
        serializer = self.get_serializer(entry, data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(user=request.user, ingredient=ingredient)
        log.info('User inventory updated - user %s', request.user.pk)
        return Response(serializer.data, status=status.HTTP_200_OK if entry else status.HTTP_201_CREATED)

    def perform_destroy(self, instance):
        instance.delete()
        log.info('User inventory updated - user %s', self.request.user.pk)
