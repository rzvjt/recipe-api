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


VERIFICATION_SUBJECT = 'Recipe App - Email Verification'
VERIFICATION_MESSAGE = 'Please verify your email address by opening the following link:\n{}'
RESET_SUBJECT = 'Recipe App - Password reset'
RESET_MESSAGE = 'Reset your password by opening the following link:\n{}'


def record_email(user: User):
    """Counts the email towards the sender quota and drops records that have aged out of every window."""
    EmailRecord.objects.filter(
        created_at__lte=timezone.now() - timedelta(hours=settings.APP_LIMIT_EMAIL_CODES[1])
    ).delete()
    EmailRecord(user=user).save()


def _send_code(user: User, kind: str, subject: str, message: str, path: str, params: dict):
    """Issues a fresh one-time code of `kind`, saves its hash and mails the user a frontend link carrying it."""
    code = user.issue_code(kind)
    user.save(update_fields=[f'{kind}_code_hash', f'{kind}_code_expires_at'])
    record_email(user)
    mail.send_mail(subject, message.format(frontend_url(path, **params, code=code)), None, [user.email])


def send_verification_email(user: User):
    _send_code(user, 'verification', VERIFICATION_SUBJECT, VERIFICATION_MESSAGE, 'verify-email', {})


def send_password_reset_email(user: User):
    _send_code(user, 'reset', RESET_SUBJECT, RESET_MESSAGE, 'reset-password', {'user': user.pk})
