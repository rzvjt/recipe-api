import logging

from django.db import transaction
from django.db.models import Prefetch
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

import recipes.queries as queries
import recipes.serializers.rating as serializers
from recipes.filters import RatingFilterSet
from recipes.models.recipe import Rating, RecipePhoto, SubmitStatuses
from recipes.models.user import User
from recipes.permissions import IsUser, IsVerified
from recipes.throttling import RatingQuota
from recipes.views.base import ActionConfigMixin

log = logging.getLogger(__name__)


class RatingViewSet(
    ActionConfigMixin,
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """
    Ratings of published recipes.

    GET  /ratings/            ?recipe=, ?user=, ?liked=, ?has_content= (default true), ?search=, ?ordering=
    POST /ratings/            recipe, stars, content?, photo? (verified users, daily quota)
    GET|PATCH|DELETE /ratings/{id}/   (PATCH and DELETE: the author only)
    PUT|DELETE /ratings/{id}/like/
    """

    lookup_value_regex = r'\d+'
    permission_classes = [AllowAny]
    permission_classes_by_action = {
        'create': [IsVerified],
        'partial_update': [IsVerified],
        'destroy': [IsVerified],
        'like': [IsUser],
    }
    throttle_classes = []
    throttle_classes_by_action = {'create': [RatingQuota]}
    filterset_class = RatingFilterSet
    search_fields = ['content']
    ordering_fields = ['like_count', 'created_at', 'stars']

    def get_ordering_fields(self, request):
        return self.ordering_fields

    def get_user(self):
        user = self.request.user
        return user if isinstance(user, User) else None

    def get_queryset(self):
        if self.action in ('partial_update', 'destroy'):
            # Authors can still edit or remove a rating after the recipe was unpublished.
            return Rating.objects.filter(user=self.request.user)
        ratings = Rating.objects.filter(recipe__submit_status=SubmitStatuses.ACCEPTED)
        if self.action == 'like':
            return ratings
        return self.readable(ratings)

    def readable(self, ratings):
        return (
            ratings.select_related('user', 'recipe__user')
            .prefetch_related(Prefetch('recipe__recipephoto', queryset=RecipePhoto.objects.order_by('number')))
            .annotate(**queries.rating_stats(self.get_user()))
        )

    def filter_queryset(self, queryset):
        # The list filters (has_content defaults to true, ...) are for listing only.
        return super().filter_queryset(queryset) if self.action == 'list' else queryset

    def get_serializer_class(self):
        return serializers.RatingEditSerializer if self.action == 'partial_update' else serializers.RatingSerializer

    def read(self, rating: Rating):
        rating = self.readable(Rating.objects.all()).get(pk=rating.pk)
        return serializers.RatingSerializer(rating, context=self.get_serializer_context()).data

    @transaction.atomic
    def create(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        rating = serializer.save(user=request.user)
        log.info('Rating created - rating %s, user %s', rating.pk, request.user.pk)
        return Response(self.read(rating), status=status.HTTP_201_CREATED)

    @transaction.atomic
    def partial_update(self, request, pk=None):
        serializer = self.get_serializer(self.get_object(), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        rating = serializer.save()
        log.info('Rating updated - rating %s, user %s', rating.pk, request.user.pk)
        return Response(self.read(rating))

    def perform_destroy(self, instance):
        rating_id = instance.pk
        instance.delete()
        log.info('Rating deleted - rating %s, user %s', rating_id, self.request.user.pk)

    @action(detail=True, methods=['put', 'delete'])
    def like(self, request, pk=None):
        if request.method == 'PUT':
            self.get_object().liked_by.add(request.user)
        else:
            # Also works for a rating whose recipe was unpublished after the like.
            get_object_or_404(Rating, pk=pk).liked_by.remove(request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)
