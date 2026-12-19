"""
FlowGuard settings.

Every secret and environment-specific value is read from environment
variables (NFR / section 4.6 of the SDLC report). For local development the
values come from a `.env` file in the project root, loaded by python-dotenv.
Only `.env.example` is meant to be committed.
"""

import os
from datetime import timedelta
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Load .env if it exists. Real environment variables win over the file
# (override=False), so Docker / CI can inject values without editing files.
load_dotenv(BASE_DIR / ".env", override=False)


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    raw = os.environ.get(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


# --------------------------------------------------------------------------
# Core security
# --------------------------------------------------------------------------

# Secure default: DEBUG is OFF unless explicitly switched on.
DEBUG = env_bool("DJANGO_DEBUG", default=False)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
# The key signs every JWT: a known or short key lets anyone mint an admin token.
# With DEBUG off (the Docker image, Week 11) a key under 50 characters is refused,
# which includes .env.example's placeholder; with DEBUG on, an empty key gets a
# dev-only fallback.
if not DEBUG and len(SECRET_KEY) < 50:
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY must be a random string of at least 50 characters when DEBUG is off. "
        "Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(50))\""
    )
SECRET_KEY = SECRET_KEY or "django-insecure-dev-only-change-me"

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")

# HTTPS (Week 11). Switch on only where a proxy or load balancer terminates TLS
# and sets X-Forwarded-Proto. Off by default because `docker compose up` serves
# plain HTTP on localhost, where a redirect to https:// would lock the browser
# out and an HSTS header would stick to "localhost" for every other project.
HTTPS = env_bool("DJANGO_HTTPS")
SECURE_SSL_REDIRECT = SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = HTTPS
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https") if HTTPS else None
# Browsers remember HSTS for this long and cannot be told to forget it early:
# start at an hour, raise to 31536000 (a year) once HTTPS is known to work.
SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", "3600")) if HTTPS else 0
# The admin site's login form is checked against these when served over HTTPS
# from another origin, e.g. https://flowguard.example.com.
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")
# HSTS for subdomains and browser preload lists would bind every other site on
# the domain to HTTPS too: a decision for the domain owner, not this app.
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]


# --------------------------------------------------------------------------
# Applications
# --------------------------------------------------------------------------

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third party
    "rest_framework",
    "rest_framework_simplejwt",
    "django_filters",  # filtering (FR11, Week 10)
    "drf_spectacular",  # OpenAPI schema and Swagger UI (NFR7, Week 10)
    "drf_spectacular_sidecar",  # Swagger UI's files, served from here instead of a CDN
    # Local apps
    "accounts",
    "workflows",
    "audit",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Serves /static/ (Swagger UI, admin) under gunicorn, where DEBUG is off
    # and runserver's static handler does not exist (week10_bugs FIND-01).
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "audit.middleware.audit_actor_middleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# --------------------------------------------------------------------------
# Database: PostgreSQL from Week 10 (SDLC report, section 5.1), for its row
# locks, which the engine and the audit chain rely on. Credentials come from
# the environment only (4.6). DATABASE=sqlite runs on a local file instead,
# for a quick try without a server; the concurrency tests then skip.
# The PostgreSQL database must be UTF-8 (checked by accounts/checks.py).
# --------------------------------------------------------------------------

DATABASE = os.environ.get("DATABASE", "postgresql")
if DATABASE == "postgresql":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("POSTGRES_DB", "flowguard"),
            "USER": os.environ.get("POSTGRES_USER", "flowguard"),
            "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
            "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
            "PORT": os.environ.get("POSTGRES_PORT", "5432"),
            # Reuse connections for a minute instead of one per HTTP request.
            "CONN_MAX_AGE": int(os.environ.get("POSTGRES_CONN_MAX_AGE", "60")),
            "CONN_HEALTH_CHECKS": True,
        }
    }
elif DATABASE == "sqlite":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": os.environ.get("SQLITE_PATH", str(BASE_DIR / "db.sqlite3")),
        }
    }
else:
    raise ImproperlyConfigured(f"DATABASE must be postgresql or sqlite, not {DATABASE!r}.")


# --------------------------------------------------------------------------
# Authentication
# --------------------------------------------------------------------------

# MUST be set before the first `migrate`. Changing it later is painful
# (risk register: "Errors in the custom user model").
AUTH_USER_MODEL = "accounts.User"

# NFR1: Django's default hasher is PBKDF2-SHA256 with a per-password salt.
# Listed explicitly so the choice is visible and reviewable.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# --------------------------------------------------------------------------
# Django REST Framework
# --------------------------------------------------------------------------

REST_FRAMEWORK = {
    # JWT only. Session auth is deliberately left out: it would bring CSRF
    # rules into play and give the API two ways to authenticate.
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    # NFR2: deny by default. Any endpoint that should be public must opt out.
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    # Brute-force brake on the login endpoint (see accounts.views). An empty
    # LOGIN_THROTTLE_RATE= means the default (it broke every login: week07 LATENT-12).
    "DEFAULT_THROTTLE_RATES": {
        "login": os.environ.get("LOGIN_THROTTLE_RATE") or "10/min",
    },
    # FR11: every list is paginated (Week 10): {"count", "next", "previous", "results"}.
    "DEFAULT_PAGINATION_CLASS": "config.pagination.PageNumberPagination",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

# NFR7: OpenAPI 3 schema at /api/schema/, Swagger UI at /api/docs/ (Week 10).
SPECTACULAR_SETTINGS = {
    "TITLE": "FlowGuard API",
    "DESCRIPTION": (
        "Role-based approval workflows with a tamper-evident audit trail. "
        "Log in with POST /api/auth/token/, then press Authorize and paste the access token."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,  # the schema route does not document itself
    "SWAGGER_UI_DIST": "SIDECAR",
    "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
    "SWAGGER_UI_SETTINGS": {"persistAuthorization": False},  # never keep a token in the browser
}


# --------------------------------------------------------------------------
# Simple JWT
# --------------------------------------------------------------------------

SIMPLE_JWT = {
    # NFR1: access tokens expire after 15 minutes.
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=1),
    "ROTATE_REFRESH_TOKENS": False,
    "AUTH_HEADER_TYPES": ("Bearer",),
    "UPDATE_LAST_LOGIN": False,
    # Signed with a separate key when provided, otherwise SECRET_KEY.
    "SIGNING_KEY": os.environ.get("JWT_SIGNING_KEY") or SECRET_KEY,
    "ALGORITHM": "HS256",
}


# --------------------------------------------------------------------------
# Internationalisation and static files
# --------------------------------------------------------------------------

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"  # filled by `collectstatic` when the image is built
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    # Adds gzipped copies (swagger-ui-bundle.js: 1.6 MB, 0.43 MB gzipped). Not the
    # "Manifest" variant: with DEBUG off it refuses to render any page whose
    # files were not collected first, which failed 10 tests (week11_bugs).
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# --------------------------------------------------------------------------
# Logging (Week 11). Django's default prints errors only when DEBUG is on, so
# under gunicorn a 500's traceback went nowhere. Send it to the console, which
# `docker compose logs web` shows.
# --------------------------------------------------------------------------

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"django": {"handlers": ["console"], "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO")}},
}
