"""
Request-rate throttles (login) and content quotas.

Content quotas as DRF throttles: "at most N <things> per user in the last H hours".

They count rows in the database instead of requests in a cache, so a rejected request does not use up
quota and the count is exact across worker processes without a shared cache. A blocked request gets
DRF's standard 429 response with a Retry-After header saying when the oldest counted row ages out.
"""

from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from rest_framework.throttling import BaseThrottle, SimpleRateThrottle

from recipes.models.recipe import Rating, Recipe
from recipes.models.user import EmailRecord, User, UserReport


class ContentQuotaThrottle(BaseThrottle):
    model = None
    limit_setting = None  # name of a (count, hours) setting
    methods = ('POST',)

    def get_limit(self, request) -> tuple[int, int]:
        return getattr(settings, self.limit_setting)

    def get_user(self, request) -> User | None:
        return request.user if request.user.is_authenticated else None

    def allow_request(self, request, view):
        self.retry_after = None
        if request.method not in self.methods:
            return True
        user = self.get_user(request)
        if user is None:
            return True  # nothing to count against; permissions decide whether the request is allowed
        count, hours = self.get_limit(request)
        now = timezone.now()
        window = timedelta(hours=hours)
        created = self.model.objects.filter(user=user, created_at__gte=now - window).order_by('created_at')
        used = created.count()
        if used < count:
            return True
        # A slot frees up when enough of the oldest rows have aged out of the window.
        if count > 0:
            frees_at = created.values_list('created_at', flat=True)[used - count] + window
            self.retry_after = max((frees_at - now).total_seconds(), 1)
        return False

    def wait(self):
        return self.retry_after


class RecipeQuota(ContentQuotaThrottle):
    model = Recipe

    def get_limit(self, request):
        return settings.APP_LIMIT_RECIPES_MODERATOR if request.user.moderator else settings.APP_LIMIT_RECIPES


class RatingQuota(ContentQuotaThrottle):
    model = Rating
    limit_setting = 'APP_LIMIT_RATINGS'


class ReportQuota(ContentQuotaThrottle):
    model = UserReport
    limit_setting = 'APP_LIMIT_REPORTS'


class EmailCodeQuota(ContentQuotaThrottle):
    """Emails with one-time codes, counted per recipient; works for anonymous password reset requests too."""

    model = EmailRecord
    limit_setting = 'APP_LIMIT_EMAIL_CODES'

    def get_user(self, request):
        if request.user.is_authenticated:
            return request.user
        email = request.data.get('email') if hasattr(request.data, 'get') else None
        return User.objects.filter(email=email, banned=False).first() if isinstance(email, str) else None


class _LoginRateThrottle(SimpleRateThrottle):
    """Cache-based request rate for login attempts. Reads its rate at call time so tests can override it."""

    rate_setting = None

    def get_rate(self):
        return getattr(settings, self.rate_setting)


class LoginPerIPThrottle(_LoginRateThrottle):
    scope = 'login_ip'
    rate_setting = 'APP_RATE_LOGIN_PER_IP'

    def get_cache_key(self, request, view):
        return self.cache_format % {'scope': self.scope, 'ident': self.get_ident(request)}


class LoginPerEmailThrottle(_LoginRateThrottle):
    """Slows down guessing one account's password from many addresses."""

    scope = 'login_email'
    rate_setting = 'APP_RATE_LOGIN_PER_EMAIL'

    def get_cache_key(self, request, view):
        email = request.data.get('email') if hasattr(request.data, 'get') else None
        if not isinstance(email, str) or not email:
            return None
        return self.cache_format % {'scope': self.scope, 'ident': email.strip().lower()}
