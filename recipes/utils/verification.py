from urllib.parse import urlencode

import django.core.mail as mail
from django.conf import settings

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
        code = user.issue_code('verification')
        user.save()
        EmailRecord(user=user).save()
        message = VerificationStrings.message.format(frontend_url('verify-email', code=code))
        mail.send_mail(VerificationStrings.title, message, None, [user.email])


class PasswordReset:
    def send(user: User):
        code = user.issue_code('reset')
        user.save()
        EmailRecord(user=user).save()
        message = ResetStrings.message.format(frontend_url('reset-password', user=user.pk, code=code))
        mail.send_mail(ResetStrings.title, message, None, [user.email])
