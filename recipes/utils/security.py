from datetime import timedelta

import jwt
from django.conf import settings
from django.contrib.auth.hashers import PBKDF2PasswordHasher
from django.http import HttpRequest
from rest_framework.authentication import BaseAuthentication

from recipes.models.timestamp import utc_now
from recipes.models.user import User
from recipes.utils.exception import BannedException


def generate_token(user: User, issue_for_days: int | None = None):
    if issue_for_days is None:
        issue_for_days = settings.APP_TOKEN_LIFETIME_DAYS
    token = jwt.encode(
        {'id': user.pk, 'di': user.details_iteration, 'exp': utc_now() + timedelta(days=issue_for_days)},
        settings.SECRET_KEY,
        algorithm='HS256',
    )
    return token


def check_password(user: User, password: str):
    return PBKDF2PasswordHasher().verify(password, user.password_hash)


def set_password(user: User, password: str):
    salt = PBKDF2PasswordHasher().salt()
    user.password_hash = PBKDF2PasswordHasher().encode(password, salt)


class Authentication(BaseAuthentication):
    def authenticate(self, request: HttpRequest):
        auth_header: str = str(request.META.get('HTTP_AUTHORIZATION', ''))
        if not auth_header.startswith('Bearer '):
            return None, None
        try:
            token = auth_header[7:]
            payload = jwt.decode(token, settings.SECRET_KEY, algorithms='HS256')
        except jwt.InvalidTokenError:
            return None, None
        try:
            user = User.objects.get(pk=payload['id'])
        except User.DoesNotExist:
            return None, None
        if user.banned:
            raise BannedException()
        if payload['di'] != user.details_iteration:
            return None, None
        return user, None
