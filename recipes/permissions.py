import secrets

from django.conf import settings
from rest_framework.permissions import BasePermission
from rest_framework.request import Request


def is_admin(request: Request) -> bool:
    """Admin is out-of-band trust: a request carrying the configured APP_ADMIN_CODE in the ADMINCODE header."""
    expected = settings.APP_ADMIN_CODE
    code = request.META.get('HTTP_ADMINCODE')
    if not expected or not code:
        return False
    return secrets.compare_digest(code.encode(), expected.encode())


def is_moderator(request: Request) -> bool:
    return request.user.is_authenticated and request.user.moderator


class IsUser(BasePermission):
    message = 'Authentication required.'

    def has_permission(self, request, view):
        return request.user.is_authenticated


class IsVerified(BasePermission):
    message = 'Email address is not verified.'

    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.is_verified


class IsAdmin(BasePermission):
    message = 'Admin access required.'

    def has_permission(self, request, view):
        return is_admin(request)


class IsAdminOrModerator(BasePermission):
    message = 'Moderator access required.'

    def has_permission(self, request, view):
        return is_admin(request) or is_moderator(request)
