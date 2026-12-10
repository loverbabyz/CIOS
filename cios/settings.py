import os
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
STATE_DIR = Path(os.environ.get("CIOS_STATE_DIR", BASE_DIR / ".local"))
STATE_DIR.mkdir(mode=0o700, exist_ok=True)
CIOS_TRUST_DOMAIN = os.environ.get("CIOS_TRUST_DOMAIN", "local")
if CIOS_TRUST_DOMAIN not in {"local", "enterprise"}:
    raise ImproperlyConfigured("Unknown CIOS trust domain")
ENTERPRISE = CIOS_TRUST_DOMAIN == "enterprise"
if ENTERPRISE:
    STATE_DIR = STATE_DIR / "enterprise"
    STATE_DIR.mkdir(mode=0o700, exist_ok=True)
SECRET_KEY = os.environ["CIOS_ENTERPRISE_SECRET_KEY" if ENTERPRISE else "CIOS_SECRET_KEY"]
if ENTERPRISE and SECRET_KEY == os.environ.get("CIOS_SECRET_KEY"):
    raise ImproperlyConfigured("Use a separate enterprise signing key")
CIOS_DKRA_WHEEL = os.environ.get("CIOS_DKRA_WHEEL") if ENTERPRISE else None
CIOS_NATIVE_CHAT = os.environ.get("CIOS_DESKTOP_CHAT") == "1"
DEBUG = False
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "[::1]"]
ROOT_URLCONF = "cios.service_urls" if os.environ.get("CIOS_API_ONLY") == "1" else "cios.urls"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [BASE_DIR / "desktop/browser-compat"]}]
INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "cios",
]
MIDDLEWARE = [
    "cios.api.PrivateResponseMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
]
DATABASES = {"default": {
    "ENGINE": "django.db.backends.sqlite3",
    "NAME": STATE_DIR / "cios.sqlite3",
    "OPTIONS": {"timeout": 10, "transaction_mode": "IMMEDIATE"},
}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"
CSRF_FAILURE_VIEW = "cios.api.csrf_denied"
DATA_UPLOAD_MAX_MEMORY_SIZE = 16384
SESSION_COOKIE_NAME = "cios_enterprise_session" if ENTERPRISE else "cios_session"
CSRF_COOKIE_NAME = "cios_enterprise_csrf" if ENTERPRISE else "cios_csrf"
SESSION_COOKIE_SAMESITE = "Strict"
CSRF_COOKIE_SAMESITE = "Strict"
SESSION_COOKIE_AGE = 3600
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
     "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]
