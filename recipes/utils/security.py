from datetime import timedelta

import jwt
from django.conf import settings
from django.contrib.auth.hashers import PBKDF2PasswordHasher
from django.utils import timezone
from rest_framework import exceptions
from rest_framework.authentication import BaseAuthentication

from recipes.models.user import User
from recipes.utils.exception import Banned


def generate_token(user: User, issue_for_days: int | None = None):
    if issue_for_days is None:
        issue_for_days = settings.APP_TOKEN_LIFETIME_DAYS
    token = jwt.encode(
        {'id': user.pk, 'di': user.details_iteration, 'exp': timezone.now() + timedelta(days=issue_for_days)},
        settings.SECRET_KEY,
        algorithm='HS256',
    )
    return token


def check_password(user: User, password: str):
    if not user.password_hash:
        return False  # an account without a password (none set yet) can't be logged into
    return PBKDF2PasswordHasher().verify(password, user.password_hash)


def set_password(user: User, password: str):
    salt = PBKDF2PasswordHasher().salt()
    user.password_hash = PBKDF2PasswordHasher().encode(password, salt)


class AnonymousUser:
    """request.user for unauthenticated requests (django.contrib.auth is not installed)."""

    pk = id = None
    is_authenticated = False
    is_anonymous = True
    moderator = False
    is_verified = False

    def __str__(self):
        return 'anonymous'


class JWTAuthentication(BaseAuthentication):
    """
    Authorization: Bearer <jwt>. No header means anonymous; a header with an invalid, expired or revoked
    token is rejected with 401 (tokens are revoked by bumping details_iteration on credential changes).
    """

    keyword = 'Bearer'

    def authenticate(self, request):
        header = request.META.get('HTTP_AUTHORIZATION', '')
        if not header.startswith(f'{self.keyword} '):
            return None
        try:
            payload = jwt.decode(header[len(self.keyword) + 1 :], settings.SECRET_KEY, algorithms=['HS256'])
            user = User.objects.get(pk=payload['id'])
        except (jwt.InvalidTokenError, KeyError, User.DoesNotExist):
            raise exceptions.AuthenticationFailed('Invalid or expired token.') from None
        if user.banned:
            raise Banned()
        if payload.get('di') != user.details_iteration:
            raise exceptions.AuthenticationFailed('Token has been revoked.')
        return user, payload

    def authenticate_header(self, request):
        # Without this DRF turns 401 responses into 403.
        return self.keyword
