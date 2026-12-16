"""
Transitional helpers for the APIViews: each runs a permission class from recipes.permissions and raises
DRF's NotAuthenticated (401) or PermissionDenied (403) like a view's permission_classes would. They go away
when the views become viewsets that declare permission_classes.
"""

from rest_framework import exceptions
from rest_framework.permissions import BasePermission
from rest_framework.request import Request

from recipes.permissions import IsAdmin, IsAdminOrModerator, IsUser, IsVerified, is_moderator
from recipes.permissions import is_admin as is_admin


def _require(request: Request, permission: type[BasePermission]):
    checker = permission()
    if not checker.has_permission(request, None):
        if request.authenticators and not request.successful_authenticator:
            raise exceptions.NotAuthenticated()
        raise exceptions.PermissionDenied(checker.message)
    return request.user


def user(request: Request):
    return _require(request, IsUser)


def verified(request: Request):
    return _require(request, IsVerified)


def admin(request: Request):
    return _require(request, IsAdmin)


def admin_or_moderator(request: Request):
    return _require(request, IsAdminOrModerator)


def is_admin_or_moderator(request: Request):
    return is_admin(request) or is_moderator(request)


def user_id(request: Request):
    """Identifies the actor in log lines."""
    if is_admin(request):
        return 'admin'
    return request.user.pk if request.user.is_authenticated else 'anon'
