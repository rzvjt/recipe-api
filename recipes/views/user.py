import logging

from django.db import transaction
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

import recipes.queries as queries
import recipes.serializers.user as serializers
import recipes.utils.security as security
from recipes.filters import UserFilterSet
from recipes.models.user import User, UserReport
from recipes.permissions import IsAdmin, IsAdminOrModerator, IsUser, is_admin, is_moderator
from recipes.throttling import ReportQuota
from recipes.views.base import ActionConfigMixin

log = logging.getLogger(__name__)


class UserViewSet(ActionConfigMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """
    GET  /users/                list: ?search=, ?ordering=, ?window=, ?moderator= (admin), ?page=
    POST /users/                register (multipart for the photo); returns the new id and a token
    GET  /users/{id}/           profile
    GET|PATCH|DELETE /users/me/ own profile
    POST /users/{id}/report/    report a user
    POST /users/{id}/ban/       ban (admin, or moderator for non-moderators)
    DELETE /users/{id}/reports/ dismiss reports (same rule as ban)
    PUT|DELETE /users/{id}/moderator/ grant / revoke moderator (admin)
    """

    lookup_value_regex = r'\d+'
    permission_classes = [AllowAny]
    permission_classes_by_action = {
        'me': [IsUser],
        'report': [IsUser],
        'ban': [IsAdminOrModerator],
        'dismiss_reports': [IsAdminOrModerator],
        'moderator': [IsAdmin],
    }
    throttle_classes = []
    throttle_classes_by_action = {'report': [ReportQuota]}
    filterset_class = UserFilterSet
    search_fields = ['name']
    windowed_ordering = {
        'recipe_count': queries.user_recipe_count,
        'rating_count': queries.user_rating_count,
        'avg_rating': queries.user_avg_rating,
        'report_count': queries.user_report_count,
    }

    def is_staff(self):
        return is_admin(self.request) or is_moderator(self.request)

    def get_ordering_fields(self, request):
        fields = ['name', 'created_at', 'recipe_count', 'rating_count', 'avg_rating']
        return fields + ['report_count'] if self.is_staff() else fields

    def get_queryset(self):
        return User.objects.filter(banned=False).annotate(**queries.user_stats(staff=self.is_staff()))

    def get_serializer_class(self):
        if self.action == 'create':
            return serializers.RegisterSerializer
        return serializers.UserStaffSerializer if self.is_staff() else serializers.UserSerializer

    @transaction.atomic
    def create(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        log.info('User created - user %s', user.pk)
        return Response({'id': user.pk, 'token': security.generate_token(user)}, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['get', 'patch', 'delete'])
    def me(self, request):
        user: User = request.user
        if request.method == 'DELETE':
            user_id = user.pk
            user.delete()
            log.info('User deleted - user %s', user_id)
            return Response(status=status.HTTP_204_NO_CONTENT)
        if request.method == 'PATCH':
            serializer = serializers.ProfileSerializer(user, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            serializer.save()
            log.info('User updated - user %s', user.pk)
        me = User.objects.annotate(**queries.user_stats()).get(pk=user.pk)
        return Response(serializers.UserMeSerializer(me, context=self.get_serializer_context()).data)

    def get_target(self, moderated: bool = False) -> User:
        """The user in the URL. Moderators may not act on other moderators: those look like they don't exist."""
        users = User.objects.filter(banned=False)
        if moderated and not is_admin(self.request):
            users = users.filter(moderator=False)
        return get_object_or_404(users, pk=self.kwargs['pk'])

    @action(detail=True, methods=['post'])
    def report(self, request, pk=None):
        serializer = serializers.ReportSerializer(data={}, context={'request': request, 'reported': self.get_target()})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def ban(self, request, pk=None):
        user = self.get_target(moderated=True)
        banned_id = user.pk
        # Deletes the account and all its content, then keeps a banned placeholder holding the email, so the
        # address cannot register again.
        user.delete()
        user.pk = user.photo = None
        user.banned, user.moderator = True, False
        user.save()
        log.info('User banned - moderator %s, banned %s', _actor(request), banned_id)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['delete'], url_path='reports')
    def dismiss_reports(self, request, pk=None):
        user = self.get_target(moderated=True)
        UserReport.objects.filter(reported=user).delete()
        log.info('User reports dismissed - moderator %s, reported %s', _actor(request), user.pk)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['put', 'delete'])
    def moderator(self, request, pk=None):
        user = self.get_target()
        user.moderator = request.method == 'PUT'
        user.save(update_fields=['moderator'])
        log.info('User %s moderator - user %s', 'named' if user.moderator else 'revoked', user.pk)
        return Response(status=status.HTTP_204_NO_CONTENT)


def _actor(request):
    return 'admin' if is_admin(request) else request.user.pk
