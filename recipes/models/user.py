import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.validators import MinLengthValidator
from django.db import models
from django.utils import timezone

from recipes.models.timestamp import Timestamped


class UserAuthentication(models.Model):
    password_hash = models.CharField(max_length=150, blank=True, default='')
    details_iteration = models.IntegerField(default=1)
    banned = models.BooleanField(default=False)
    moderator = models.BooleanField(default=False)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    # One-time codes sent by email, stored only as SHA-256 hashes ('' = no code issued).
    verification_code_hash = models.CharField(max_length=64, blank=True)
    verification_code_expires_at = models.DateTimeField(null=True, blank=True)
    reset_code_hash = models.CharField(max_length=64, blank=True)
    reset_code_expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True

    # Read by DRF (IsAuthenticated, throttles); the anonymous counterpart is security.AnonymousUser.
    is_authenticated = True
    is_anonymous = False

    @property
    def is_verified(self) -> bool:
        return self.email_verified_at is not None

    def issue_code(self, kind: str) -> str:
        """Generates a code of the given kind ('verification' or 'reset'), stores its hash, returns the code."""
        code = secrets.token_urlsafe(24)
        setattr(self, f'{kind}_code_hash', hash_code(code))
        setattr(
            self, f'{kind}_code_expires_at', timezone.now() + timedelta(hours=settings.APP_EMAIL_CODE_LIFETIME_HOURS)
        )
        return code

    def check_code(self, kind: str, code: str) -> bool:
        stored = getattr(self, f'{kind}_code_hash')
        expires_at = getattr(self, f'{kind}_code_expires_at')
        if not stored or expires_at is None or expires_at <= timezone.now():
            return False
        return secrets.compare_digest(stored, hash_code(code))

    def clear_code(self, kind: str):
        setattr(self, f'{kind}_code_hash', '')
        setattr(self, f'{kind}_code_expires_at', None)


def hash_code(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


class User(UserAuthentication, Timestamped):
    photo = models.ImageField(upload_to='user/', null=True, blank=True)
    email = models.EmailField(unique=True)
    name = models.CharField(max_length=75, validators=[MinLengthValidator(3)])
    about = models.CharField(max_length=500, blank=True, default='')

    def __str__(self):
        return self.email


class UserReport(Timestamped):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='report')
    reported = models.ForeignKey(User, on_delete=models.CASCADE, related_name='reported')

    class Meta:
        unique_together = ('user', 'reported')

    def __str__(self):
        return f'{self.user_id} reported {self.reported_id}'


class EmailRecord(Timestamped):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='emailrecord')

    def __str__(self):
        return f'Email to {self.user_id} at {self.created_at:%Y-%m-%d %H:%M}'
