import logging

from django.db import transaction
from django.db.models import Count, Q
from rest_framework import status
from rest_framework.generics import get_object_or_404 as get
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

import recipes.serializers.rating as serializers
import recipes.utils.filtering as filtering
import recipes.utils.permission as permission
import recipes.utils.validation as validation
from recipes.models.recipe import Rating
from recipes.models.recipe import SubmitStatuses as Statuses
from recipes.models.user import User
from recipes.throttling import RatingQuota

log = logging.getLogger(__name__)


class RatingView(APIView):
    throttle_classes = [RatingQuota]

    @transaction.atomic
    def post(self, request: Request, id: int):
        user: User = permission.verified(request)
        request.data['recipe'] = id
        serializer = serializers.RatingCreateSerializer(user=user, data=request.data)
        rating: Rating = validation.serializer(serializer).save()
        log.info(f'Rating created - rating {rating.pk}, user {user.pk}')
        return Response({'id': rating.pk}, status=status.HTTP_201_CREATED)

    @transaction.atomic
    def put(self, request: Request, id: int):
        user: User = permission.verified(request)
        rating: Rating = get(Rating, pk=id, user=user)
        serializer = serializers.RatingUpdateSerializer(instance=rating, data=request.data, partial=True)
        validation.serializer(serializer).save()
        log.info(f'Rating updated - rating {rating.pk}, user {user.pk}')
        return Response({}, status=status.HTTP_200_OK)

    @transaction.atomic
    def delete(self, request: Request, id: int):
        user: User = permission.verified(request)
        rating: Rating = get(Rating, pk=id, user=user)
        rating.delete()
        log.info(f'Rating deleted - rating {id}, user {user.pk}')
        return Response({}, status=status.HTTP_204_NO_CONTENT)


class RatingLikeView(APIView):
    @transaction.atomic
    def post(self, request: Request, rating_id: int):
        user: User = permission.user(request)
        rating: Rating = get(Rating, pk=rating_id, recipe__submit_status=Statuses.ACCEPTED)
        liked = rating.liked_by.filter(pk=user.pk).exists()
        if liked:
            rating.liked_by.remove(user)
        else:
            rating.liked_by.add(user)
        return Response({}, status=status.HTTP_200_OK)


class RatingFilterView(APIView):
    def get(self, request: Request):
        user = request.user
        serializer = serializers.RatingFilter(data=request.query_params)
        vdata = validation.serializer(serializer).validated_data
        qryset = Rating.objects.filter(recipe__submit_status=Statuses.ACCEPTED)
        if 'recipe' in vdata:
            serializer = serializers.RatingRecipeData
            qryset = qryset.filter(recipe=vdata['recipe'])
        elif 'user' in vdata:
            serializer = serializers.RatingUserData
            qryset = qryset.filter(user=vdata['user'])
        else:
            serializer = serializers.RatingData
        if isinstance(user, User) and vdata['liked']:
            qryset = qryset.filter(liked_by=user)
        if vdata['has_content']:
            qryset = qryset.filter(Q(content__isnull=False) | (Q(photo__isnull=False) & ~Q(photo='')))
        if 'search_string' in vdata:
            qryset = filtering.search(qryset, ['content'], vdata['search_string'])
        qryset = qryset.annotate(like_count=Count('liked_by', distinct=True))
        qryset = filtering.order_by(qryset, vdata)
        result = filtering.paginate(qryset, vdata, lambda qs: serializer(qs, user=user, many=True).data)
        return Response(result, status=status.HTTP_200_OK)
