import json as _json
import sys
import urllib.parse
from os import environ
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

# NON-CONFIGURABLE

BASE_DIR = Path(__file__).resolve().parent.parent
WSGI_APPLICATION = 'config.wsgi.application'
ROOT_URLCONF = 'config.urls'

DEBUG = environ.get('APP_DEBUG', 'False').lower() == 'true'
_RUNNING_TESTS = sys.argv[1:2] == ['test']

# The secret key signs JWTs. Without one, only local development and the test suite may run.
SECRET_KEY = environ.get('APP_SECRET_KEY')
if not SECRET_KEY:
    if not (DEBUG or _RUNNING_TESTS):
        raise ImproperlyConfigured('APP_SECRET_KEY must be set unless APP_DEBUG=true.')
    SECRET_KEY = 'insecure-development-only-secret-key-do-not-deploy'

# Requests carrying this code in the ADMINCODE header act as admin. Unset or empty disables admin access.
APP_ADMIN_CODE = environ.get('APP_ADMIN_CODE') or None

USE_I18N = False
USE_TZ = True
TIME_ZONE = 'UTC'

INSTALLED_APPS = [
    'recipes',
    'rest_framework',
    'django_filters',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
]

REST_FRAMEWORK = {
    'DEFAULT_PARSER_CLASSES': [
        'rest_framework.parsers.JSONParser',
        'rest_framework.parsers.MultiPartParser',
    ],
    'DEFAULT_AUTHENTICATION_CLASSES': ['recipes.utils.security.JWTAuthentication'],
    'UNAUTHENTICATED_USER': 'recipes.utils.security.AnonymousUser',
    'DEFAULT_RENDERER_CLASSES': [
        'rest_framework.renderers.JSONRenderer',
    ],
    'EXCEPTION_HANDLER': 'recipes.utils.exception.handler',
    # Used by the generic views and viewsets; content quotas are declared per view (recipes.throttling).
    'DEFAULT_PAGINATION_CLASS': 'recipes.pagination.PageNumberPagination',
    'DEFAULT_FILTER_BACKENDS': [
        'django_filters.rest_framework.DjangoFilterBackend',
        'recipes.filters.NormalizedSearchFilter',
        'recipes.filters.WindowedOrderingFilter',
    ],
}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]


# CONFIGURABLE
ALLOWED_HOSTS = environ.get('APP_ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',')

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Database: Postgres in production via DATABASE_URL, SQLite fallback for local dev and tests.
if environ.get('DATABASE_URL'):
    _url = urllib.parse.urlparse(environ['DATABASE_URL'])
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': _url.path[1:],
            'USER': _url.username,
            'PASSWORD': _url.password,
            'HOST': _url.hostname,
            'PORT': _url.port or 5432,
        }
    }
else:
    _SQLITE_PATH = BASE_DIR / 'database' / 'db.sqlite3'
    _SQLITE_PATH.parent.mkdir(exist_ok=True)  # SQLite creates the file, not its folder
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': _SQLITE_PATH,
        }
    }

# File storage: local filesystem by default, S3-compatible backend when APP_USE_S3 is enabled.
APP_USE_S3 = environ.get('APP_USE_S3', 'False').lower() == 'true'
MEDIA_ROOT = BASE_DIR / 'media/'
MEDIA_URL = '/media/'  # where recipes.views.media serves local files; S3 storage builds its own URLs
if APP_USE_S3:
    _default_storage = {
        'BACKEND': 'storages.backends.s3.S3Storage',
        'OPTIONS': {
            'access_key': environ.get('AWS_ACCESS_KEY_ID'),
            'secret_key': environ.get('AWS_SECRET_ACCESS_KEY'),
            'bucket_name': environ.get('AWS_STORAGE_BUCKET_NAME'),
            'endpoint_url': environ.get('AWS_S3_ENDPOINT_URL') or None,
            'region_name': environ.get('AWS_S3_REGION_NAME', 'us-east-1'),
            'file_overwrite': False,
        },
    }
else:
    _default_storage = {'BACKEND': 'django.core.files.storage.FileSystemStorage'}
STORAGES = {
    'default': _default_storage,
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}

# Cache: used by the request-rate throttles (login). A database table, so limits are shared across
# worker processes without extra infrastructure; create it with `manage.py createcachetable`.
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.db.DatabaseCache',
        'LOCATION': 'cache',
    }
}

# Base URL of the separate frontend that emailed links point to (verify-email, reset-password pages).
APP_FRONTEND_URL = environ.get('APP_FRONTEND_URL', 'https://example.com')

# Application limits.
APP_TOKEN_LIFETIME_DAYS = 7
APP_EMAIL_CODE_LIFETIME_HOURS = 3

APP_MAX_RECIPE_CATEGORIES = 10
APP_MAX_RECIPE_PHOTOS = 10
APP_MAX_RECIPE_INSTRUCTIONS = 15
APP_MAX_RECIPE_INGREDIENTS = 20
APP_MAX_INVENTORY_ITEMS = 50

# Content rate limits: (how many, per how many hours), counted per user.
APP_LIMIT_EMAIL_CODES = (7, 1)
APP_LIMIT_RECIPES = (5, 24)
APP_LIMIT_RECIPES_MODERATOR = (20, 24)
APP_LIMIT_RATINGS = (15, 24)
APP_LIMIT_REPORTS = (15, 24)

# Request rates for login attempts (DRF rate syntax), per client IP and per email address tried.
APP_RATE_LOGIN_PER_IP = '20/min'
APP_RATE_LOGIN_PER_EMAIL = '5/min'

# Logging handler is pluggable: APP_LOG_HANDLER is the dotted path to any logging.Handler
# subclass, APP_LOG_HANDLER_OPTIONS is a JSON dict of constructor kwargs.

_handler_config = {
    'class': environ.get('APP_LOG_HANDLER', 'logging.StreamHandler'),
    **_json.loads(environ.get('APP_LOG_HANDLER_OPTIONS', '{}')),
}

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'loggers': {
        # Replaces Django's default 'django' config, whose console handler would print every record a second time.
        'django': {
            'handlers': ['app'],
            'propagate': False,
        },
        # Pillow emits a lot of debug noise on image loads; keep it at ERROR.
        'PIL': {
            'handlers': ['app'],
            'level': 'ERROR',
            'propagate': False,
        },
    },
    'handlers': {
        'app': _handler_config,
    },
    'root': {
        'handlers': ['app'],
        'level': environ.get('APP_LOG_LEVEL', 'INFO'),
    },
}

# Email: SMTP for real delivery, console backend (writes to stdout) for local dev.
if environ.get('APP_EMAIL_BACKEND', 'console').lower() == 'smtp':
    EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
    EMAIL_USE_TLS = True
    EMAIL_HOST = environ.get('APP_EMAIL_HOST')
    EMAIL_PORT = environ.get('APP_EMAIL_PORT')
    EMAIL_HOST_USER = environ.get('APP_EMAIL_HOST_USER')
    EMAIL_HOST_PASSWORD = environ.get('APP_EMAIL_HOST_PASSWORD')
else:
    EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'
