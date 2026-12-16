from datetime import timedelta
from urllib.parse import urlencode

import django.core.mail as mail
import django.utils.crypto as django_crypto
from django.conf import settings
from django.utils import timezone

from recipes.models.user import EmailRecord, User


# Links point at pages of a separate frontend, configured by APP_FRONTEND_URL. Each page reads the
# query parameters and calls the matching API endpoint (see ENDPOINTS.md); this project serves no pages.
def frontend_url(path: str, **params) -> str:
    return f'{settings.APP_FRONTEND_URL.rstrip("/")}/{path}?{urlencode(params)}'


class VerificationStrings:
    title = 'Recipe App - Email Verification'
    message = 'Please verify your email address by opening the following link:\n{}'


class ResetStrings:
    title = 'Recipe App - Password reset'
    message = 'Reset your password by opening the following link:\n{}'


class Email:
    def send(user: User):
        user.vcode = django_crypto.get_random_string(length=25)
        user.vcode_expiry = timezone.now() + timedelta(hours=settings.APP_EMAIL_CODE_LIFETIME_HOURS)
        user.save()
        EmailRecord(user=user).save()
        message = VerificationStrings.message.format(frontend_url('verify-email', code=user.vcode))
        mail.send_mail(VerificationStrings.title, message, None, [user.email])

    def verify(user: User, code: str):
        if user.vcode != code or user.vcode_expiry <= timezone.now():
            return False
        return True


class PasswordReset:
    def send(user: User):
        user.pcode = django_crypto.get_random_string(length=25)
        user.pcode_expiry = timezone.now() + timedelta(hours=settings.APP_EMAIL_CODE_LIFETIME_HOURS)
        user.save()
        EmailRecord(user=user).save()
        message = ResetStrings.message.format(frontend_url('reset-password', user=user.pk, code=user.pcode))
        mail.send_mail(ResetStrings.title, message, None, [user.email])

    def verify(user: User, code: str):
        if user.pcode != code or user.pcode_expiry <= timezone.now():
            return False
        return True
