import os
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
APP_VERSION = (BASE_DIR / "VERSION").read_text().strip()

DEBUG = os.getenv("DEBUG", "True").strip().lower() in {"1", "true", "yes", "on"}
SECRET_KEY = os.getenv("SECRET_KEY")
if not SECRET_KEY:
    if not DEBUG:
        raise RuntimeError("Set SECRET_KEY to a unique, high-entropy value before production deployment.")
    SECRET_KEY = "local-only-development-key-do-not-use-in-production"
if not DEBUG and (SECRET_KEY.startswith("replace-") or len(set(SECRET_KEY)) < 20 or len(SECRET_KEY) < 50):
    raise RuntimeError("Production SECRET_KEY must be a unique random value of at least 50 characters.")
ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if host.strip()
]
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]
for vercel_host in (
    os.getenv("VERCEL_URL", ""),
    os.getenv("VERCEL_PROJECT_PRODUCTION_URL", ""),
):
    vercel_host = vercel_host.strip()
    if vercel_host:
        if vercel_host not in ALLOWED_HOSTS:
            ALLOWED_HOSTS.append(vercel_host)
        vercel_origin = f"https://{vercel_host}"
        if vercel_origin not in CSRF_TRUSTED_ORIGINS:
            CSRF_TRUSTED_ORIGINS.append(vercel_origin)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Old apps (accounts, academics, gradebook, homework, ...) are kept on disk but disabled:
    # the app is now a single-user deputy (معاون) panel.
    "deputy",
    "online_billing",
    "online_classes",
    "parent_portal.apps.ParentPortalConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "deputy.private_headers.PrivatePanelHeaders",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "deputy.context_processors.panel_sidebar",
            ],
        },
    }
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
DB_ENGINE = os.getenv("DB_ENGINE", "sqlite3").strip().lower()
if DATABASE_URL:
    parsed_database_url = urlsplit(DATABASE_URL)
    if parsed_database_url.scheme not in {"postgres", "postgresql"}:
        raise RuntimeError("DATABASE_URL must use the postgres:// or postgresql:// scheme.")
    if not parsed_database_url.hostname or not parsed_database_url.path.strip("/"):
        raise RuntimeError("DATABASE_URL must include a database name and host.")
    database_options = {
        key: values[-1]
        for key, values in parse_qs(parsed_database_url.query).items()
    }
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(parsed_database_url.path.lstrip("/")),
            "USER": unquote(parsed_database_url.username or ""),
            "PASSWORD": unquote(parsed_database_url.password or ""),
            "HOST": parsed_database_url.hostname,
            "PORT": str(parsed_database_url.port or 5432),
            "OPTIONS": database_options,
            "CONN_MAX_AGE": int(
                os.getenv("DB_CONN_MAX_AGE", "0" if os.getenv("VERCEL") else "60")
            ),
        }
    }
    DB_ENGINE = "postgresql"
else:
    if DB_ENGINE not in {"sqlite3", "postgresql"}:
        raise RuntimeError("DB_ENGINE must be either sqlite3 or postgresql.")
    if not DEBUG and DB_ENGINE == "sqlite3":
        raise RuntimeError("Production requires persistent PostgreSQL; SQLite is only supported locally.")
    DB_NAME = os.getenv("DB_NAME", str(BASE_DIR / "db.sqlite3"))
    DATABASES = {
        "default": {
            "ENGINE": (
                "django.db.backends.sqlite3"
                if DB_ENGINE == "sqlite3"
                else "django.db.backends.postgresql"
            ),
            "NAME": DB_NAME,
        }
    }
    if DB_ENGINE == "postgresql":
        DATABASES["default"].update({
            "USER": os.getenv("DB_USER", "postgres"),
            "PASSWORD": os.getenv("DB_PASSWORD", ""),
            "HOST": os.getenv("DB_HOST", "localhost"),
            "PORT": os.getenv("DB_PORT", "5432"),
            "CONN_MAX_AGE": int(os.getenv("DB_CONN_MAX_AGE", "60")),
        })

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Largest request the app reads, apart from uploaded files (which each form limits itself).
DATA_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 1000
DATA_UPLOAD_MAX_NUMBER_FILES = 5

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "login"

# SMS: SMS_PROVIDER=kavenegar|smsir ; without SMS_API_KEY everything runs in simulated mode.
SMS_PROVIDER = os.getenv("SMS_PROVIDER", "mock").strip().lower()
SMS_API_KEY = os.getenv("SMS_API_KEY", "").strip()
SMS_LINE_NUMBER = os.getenv("SMS_LINE_NUMBER", os.getenv("SMS_SENDER", "")).strip()
SMS_TIMEOUT_SECONDS = int(os.getenv("SMS_TIMEOUT_SECONDS", "10"))
# Encrypts stored SMS panel API keys; falls back to SECRET_KEY. Changing it means re-entering those keys.
SMS_ENCRYPTION_KEY = os.getenv("SMS_ENCRYPTION_KEY", "").strip()

# Optional classroom video infrastructure; blank disables live media without affecting other features.
LIVEKIT_URL = os.getenv("LIVEKIT_URL", "").strip()
LIVEKIT_API_URL = os.getenv("LIVEKIT_API_URL", "").strip()
LIVEKIT_API_KEY = os.getenv("LIVEKIT_API_KEY", "").strip()
LIVEKIT_API_SECRET = os.getenv("LIVEKIT_API_SECRET", "").strip()
ONLINE_CLASS_PAYMENTS_ENABLED = os.getenv("ONLINE_CLASS_PAYMENTS_ENABLED", "True").strip().lower() in {"1", "true", "yes", "on"}

SECURE_SSL_REDIRECT = os.getenv("SECURE_SSL_REDIRECT", str(not DEBUG)).strip().lower() in {"1", "true", "yes", "on"}
SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", str(not DEBUG)).strip().lower() in {"1", "true", "yes", "on"}
CSRF_COOKIE_SECURE = os.getenv("CSRF_COOKIE_SECURE", str(not DEBUG)).strip().lower() in {"1", "true", "yes", "on"}
SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "31536000" if not DEBUG else "0"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = os.getenv("SECURE_HSTS_INCLUDE_SUBDOMAINS", "False").strip().lower() in {"1", "true", "yes", "on"}
SECURE_HSTS_PRELOAD = os.getenv("SECURE_HSTS_PRELOAD", "False").strip().lower() in {"1", "true", "yes", "on"}
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SECURE_REFERRER_POLICY = os.getenv("SECURE_REFERRER_POLICY", "same-origin")
if os.getenv("SECURE_PROXY_SSL_HEADER", "").strip().lower() in {"1", "true", "yes", "on"}:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# Behind the bundled Nginx every request arrives from 127.0.0.1, so rate limits read the X-Real-IP
# header Nginx sets. It is only trusted when the peer is loopback.
TRUST_X_REAL_IP = os.getenv("TRUST_X_REAL_IP", "True").strip().lower() in {"1", "true", "yes", "on"}

EMAIL_BACKEND = os.getenv(
    "EMAIL_BACKEND",
    "django.core.mail.backends.console.EmailBackend" if DEBUG else "django.core.mail.backends.smtp.EmailBackend",
)
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "True").strip().lower() in {"1", "true", "yes", "on"}
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "noreply@localhost")

LANGUAGE_CODE = "fa"
LANGUAGES = [
    ("fa", "فارسی"),
]
TIME_ZONE = "Asia/Tehran"
USE_I18N = True
USE_L10N = True
USE_TZ = True
LOCALE_PATHS = [BASE_DIR / "locale"]

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Rate limits and alert caps count in the cache, so every Gunicorn worker must share one.
# Local development keeps Django's in-memory cache unless CACHE_DIR is set.
CACHE_DIR = os.getenv("CACHE_DIR", "").strip()
if not CACHE_DIR and not DEBUG:
    CACHE_DIR = "/tmp/hamyar-cache" if os.getenv("VERCEL") else str(BASE_DIR / "var" / "cache")
if CACHE_DIR:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
            "LOCATION": CACHE_DIR,
            "OPTIONS": {"MAX_ENTRIES": 10000},
        },
    }

# Errors, with the traceback of every server error, go to stderr. Under systemd they land in
# `journalctl -u hamrah`; without this Django drops them when DEBUG is off.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"stderr": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["stderr"], "level": os.getenv("LOG_LEVEL", "WARNING").strip().upper()},
    "loggers": {
        "django": {
            "handlers": ["stderr"],
            "level": os.getenv("DJANGO_LOG_LEVEL", "ERROR").strip().upper(),
            "propagate": False,
        },
    },
}
