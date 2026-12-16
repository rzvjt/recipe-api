from datetime import timedelta
from urllib.parse import urlencode

import django.core.mail as mail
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


def record_email(user: User):
    """Counts the email towards the sender quota and drops records that have aged out of every window."""
    EmailRecord.objects.filter(
        created_at__lte=timezone.now() - timedelta(hours=settings.APP_LIMIT_EMAIL_CODES[1])
    ).delete()
    EmailRecord(user=user).save()


class Email:
    def send(user: User):
        code = user.issue_code('verification')
        user.save()
        record_email(user)
        message = VerificationStrings.message.format(frontend_url('verify-email', code=code))
        mail.send_mail(VerificationStrings.title, message, None, [user.email])


class PasswordReset:
    def send(user: User):
        code = user.issue_code('reset')
        user.save()
        record_email(user)
        message = ResetStrings.message.format(frontend_url('reset-password', user=user.pk, code=code))
        mail.send_mail(ResetStrings.title, message, None, [user.email])
