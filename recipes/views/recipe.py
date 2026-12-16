import logging
from decimal import Decimal

from django.db import transaction
from django.db.models import DecimalField, F, OuterRef, Prefetch, Q, Subquery, Value
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, NotFound
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

import recipes.queries as queries
import recipes.serializers.recipe as serializers
from recipes.filters import RecipeFilterSet
from recipes.models.categorical import Ingredient, UserIngredient
from recipes.models.recipe import Recipe, RecipeIngredient, RecipeInstruction, RecipePhoto, SubmitStatuses
from recipes.models.user import User
from recipes.permissions import IsAdminOrModerator, IsVerified, is_admin, is_moderator
from recipes.throttling import RecipeQuota
from recipes.views.base import ActionConfigMixin, actor

log = logging.getLogger(__name__)


class Conflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = 'the recipe is not in a state that allows this.'
    default_code = 'conflict'


# Actions that change the recipe or its parts: only on the requester's own recipes.
OWNER_ACTIONS = {
    'partial_update',
    'destroy',
    'add_photo',
    'photo',
    'add_instruction',
    'instruction',
    'ingredient',
    'submit',
}


class RecipeViewSet(
    ActionConfigMixin,
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """
    GET  /recipes/                 published recipes; filters in RecipeFilterSet, ?search=, ?ordering=, ?window=
    POST /recipes/                 new draft (verified users, daily quota)
    GET|PATCH|DELETE /recipes/{id}/
    POST /recipes/{id}/photos/                 PATCH|DELETE /recipes/{id}/photos/{photo_id}/
    POST /recipes/{id}/instructions/           PATCH|DELETE /recipes/{id}/instructions/{instruction_id}/
    PUT|DELETE /recipes/{id}/ingredients/{ingredient_id}/
    POST /recipes/{id}/submit/ | accept/ | deny/ | cook/
    PUT|DELETE /recipes/{id}/favourite/

    Any edit turns the recipe back into an unsubmitted draft.
    """

    lookup_value_regex = r'\d+'
    permission_classes = [AllowAny]
    permission_classes_by_action = {
        **{name: [IsVerified] for name in OWNER_ACTIONS},
        'create': [IsVerified],
        'cook': [IsVerified],
        'favourite': [IsVerified],
        'accept': [IsAdminOrModerator],
        'deny': [IsAdminOrModerator],
    }
    throttle_classes = []
    throttle_classes_by_action = {'create': [RecipeQuota]}
    filterset_class = RecipeFilterSet
    search_fields = ['name', 'title']
    ordering_fields = ['name', 'rating_count', 'avg_rating', 'prep_time', 'calories', 'created_at']
    windowed_ordering = {'rating_count': queries.recipe_rating_count, 'avg_rating': queries.recipe_avg_rating}

    def get_ordering_fields(self, request):
        return self.ordering_fields

    def get_user(self):
        user = self.request.user
        return user if isinstance(user, User) else None

    def visible(self):
        """What the requester may read: published recipes, their own, and submitted ones for staff."""
        user = self.get_user()
        condition = Q(submit_status=SubmitStatuses.ACCEPTED)
        if user is not None:
            condition |= Q(user=user)
        if is_admin(self.request) or is_moderator(self.request):
            condition |= Q(submit_status=SubmitStatuses.SUBMITTED)
        return Recipe.objects.filter(condition)

    def get_queryset(self):
        if self.action in OWNER_ACTIONS:
            return Recipe.objects.filter(user=self.request.user)
        if self.action in ('cook', 'favourite'):
            return Recipe.objects.filter(submit_status=SubmitStatuses.ACCEPTED)
        return self.readable(detail=self.action != 'list')

    def readable(self, detail: bool):
        recipes = self.visible().select_related('user').annotate(**queries.recipe_stats(self.get_user()))
        if not detail:
            return recipes
        return recipes.annotate(**queries.recipe_detail_stats()).prefetch_related(
            'categories',
            Prefetch('recipephoto', queryset=RecipePhoto.objects.order_by('number')),
            Prefetch('recipeinstruction', queryset=RecipeInstruction.objects.order_by('number')),
            Prefetch('recipeingredient', queryset=RecipeIngredient.objects.select_related('ingredient').order_by('pk')),
        )

    def filter_queryset(self, queryset):
        # The list filters (status defaults to published, ...) are for listing only: detail actions look up by id.
        return super().filter_queryset(queryset) if self.action == 'list' else queryset

    def get_serializer_class(self):
        if self.action == 'list':
            return serializers.RecipeListSerializer
        if self.action in ('create', 'partial_update'):
            return serializers.RecipeWriteSerializer
        return serializers.RecipeDetailSerializer

    def detail_data(self, recipe: Recipe):
        """The recipe as GET /recipes/{id}/ shows it."""
        recipe = self.readable(detail=True).get(pk=recipe.pk)
        return serializers.RecipeDetailSerializer(recipe, context=self.get_serializer_context()).data

    @transaction.atomic
    def create(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        recipe = serializer.save(user=request.user)
        log.info('Recipe created - recipe %s, user %s', recipe.pk, request.user.pk)
        return Response(self.detail_data(recipe), status=status.HTTP_201_CREATED)

    @transaction.atomic
    def partial_update(self, request, pk=None):
        serializer = self.get_serializer(self.get_object(), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        recipe = serializer.save()
        log.info('Recipe updated - recipe %s, user %s', recipe.pk, request.user.pk)
        return Response(self.detail_data(recipe))

    def perform_destroy(self, instance):
        recipe_id = instance.pk
        instance.delete()
        log.info('Recipe deleted - recipe %s, user %s', recipe_id, self.request.user.pk)

    # Photos and instructions

    def add_part(self, serializer_class):
        recipe = self.get_object()
        serializer = serializer_class(
            data=self.request.data, context={**self.get_serializer_context(), 'recipe': recipe}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        log.info('Recipe updated - recipe %s, user %s', recipe.pk, self.request.user.pk)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    def change_part(self, serializer_class, part_id):
        recipe = self.get_object()
        part = get_object_or_404(serializer_class.Meta.model, pk=part_id, recipe=recipe)
        if self.request.method == 'DELETE':
            serializer_class.delete(part)
            response = Response(status=status.HTTP_204_NO_CONTENT)
        else:
            context = {**self.get_serializer_context(), 'recipe': recipe}
            serializer = serializer_class(part, data=self.request.data, partial=True, context=context)
            serializer.is_valid(raise_exception=True)
            serializer.save()
            response = Response(serializer.data)
        log.info('Recipe updated - recipe %s, user %s', recipe.pk, self.request.user.pk)
        return response

    @action(detail=True, methods=['post'], url_path='photos')
    @transaction.atomic
    def add_photo(self, request, pk=None):
        return self.add_part(serializers.RecipePhotoSerializer)

    @action(detail=True, methods=['patch', 'delete'], url_path=r'photos/(?P<photo_id>\d+)')
    @transaction.atomic
    def photo(self, request, pk=None, photo_id=None):
        return self.change_part(serializers.RecipePhotoSerializer, photo_id)

    @action(detail=True, methods=['post'], url_path='instructions')
    @transaction.atomic
    def add_instruction(self, request, pk=None):
        return self.add_part(serializers.RecipeInstructionSerializer)

    @action(detail=True, methods=['patch', 'delete'], url_path=r'instructions/(?P<instruction_id>\d+)')
    @transaction.atomic
    def instruction(self, request, pk=None, instruction_id=None):
        return self.change_part(serializers.RecipeInstructionSerializer, instruction_id)

    # Ingredients

    @action(detail=True, methods=['put', 'delete'], url_path=r'ingredients/(?P<ingredient_id>\d+)')
    @transaction.atomic
    def ingredient(self, request, pk=None, ingredient_id=None):
        recipe = self.get_object()
        ingredient = get_object_or_404(Ingredient, pk=ingredient_id)
        entry = RecipeIngredient.objects.filter(recipe=recipe, ingredient=ingredient).first()
        if request.method == 'DELETE':
            if entry is None:
                raise NotFound('the recipe does not use this ingredient.')
            entry.delete()
            response = Response(status=status.HTTP_204_NO_CONTENT)
        else:
            context = {**self.get_serializer_context(), 'recipe': recipe}
            serializer = serializers.RecipeIngredientSerializer(entry, data=request.data, context=context)
            serializer.is_valid(raise_exception=True)
            serializer.save(recipe=recipe, ingredient=ingredient)
            response = Response(serializer.data, status=status.HTTP_200_OK if entry else status.HTTP_201_CREATED)
        recipe.mark_edited()
        log.info('Recipe updated - recipe %s, user %s', recipe.pk, request.user.pk)
        return response

    # Review workflow

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def submit(self, request, pk=None):
        recipe = self.get_object()
        if recipe.submit_status != SubmitStatuses.UNSUBMITTED:
            raise Conflict('only an unsubmitted recipe can be submitted.')
        serializers.RecipeSubmitSerializer(data={}, context={'recipe': recipe}).is_valid(raise_exception=True)
        # Moderators publish their own recipes directly.
        recipe.submit_status = SubmitStatuses.ACCEPTED if request.user.moderator else SubmitStatuses.SUBMITTED
        recipe.save(update_fields=['submit_status'])
        log.info('Recipe submitted - recipe %s, user %s', recipe.pk, request.user.pk)
        return Response({'submit_status': recipe.submit_status})

    def get_submitted(self) -> Recipe:
        recipe = get_object_or_404(self.visible().select_for_update(), pk=self.kwargs['pk'])
        if recipe.submit_status != SubmitStatuses.SUBMITTED:
            raise Conflict('only a submitted recipe can be reviewed.')
        return recipe

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def accept(self, request, pk=None):
        recipe = self.get_submitted()
        recipe.submit_status = SubmitStatuses.ACCEPTED
        recipe.save(update_fields=['submit_status'])
        log.info('Recipe accepted - recipe %s, moderator %s', recipe.pk, actor(request))
        return Response({'submit_status': recipe.submit_status})

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def deny(self, request, pk=None):
        recipe = self.get_submitted()
        serializer = serializers.RecipeDenySerializer(recipe, data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(submit_status=SubmitStatuses.DENIED)
        log.info('Recipe denied - recipe %s, moderator %s', recipe.pk, actor(request))
        return Response({'submit_status': SubmitStatuses.DENIED})

    # Users of published recipes

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def cook(self, request, pk=None):
        """Takes the ingredients for `servings` portions out of the user's inventory."""
        recipe = self.get_object()
        serializer = serializers.RecipeCookSerializer(data=request.data, context={'request': request, 'recipe': recipe})
        serializer.is_valid(raise_exception=True)
        servings = Value(serializer.validated_data['servings'], output_field=DecimalField())
        needed = RecipeIngredient.objects.filter(recipe=recipe, ingredient=OuterRef('ingredient')).values('amount')
        inventory = UserIngredient.objects.filter(user=request.user, ingredient__recipeingredient__recipe=recipe)
        inventory.update(amount=F('amount') - Subquery(needed, output_field=DecimalField()) * servings)
        UserIngredient.objects.filter(user=request.user, amount=Decimal(0)).delete()
        log.info('User inventory updated - user %s', request.user.pk)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['put', 'delete'])
    def favourite(self, request, pk=None):
        if request.method == 'PUT':
            self.get_object().favoured_by.add(request.user)
        else:
            # Also works for a recipe that was unpublished after being favoured.
            get_object_or_404(Recipe, pk=pk).favoured_by.remove(request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)
