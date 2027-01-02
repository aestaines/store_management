"""Django settings for the Store Management System.

All secrets and environment-specific values come from environment variables
(loaded from a .env file in development). See .env.example.
"""
import os
from pathlib import Path

from django.contrib.messages import constants as message_constants
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY is not set. Copy .env.example to .env and set it. Generate one with:\n"
        'python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"'
    )

DEBUG = env_bool("DJANGO_DEBUG", False)

# OTP bypass is explicitly limited to nonproduction debug environments.
from apps.accounts.authentication_policy import validate_test_bypass

APP_ENV = os.environ.get("APP_ENV", "production").strip().lower()
OTP_TEST_BYPASS = validate_test_bypass(
    app_env=APP_ENV, raw_value=os.environ.get("OTP_TEST_BYPASS", "false"), debug=DEBUG,
)

def env_list(name, default=""):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")
if env_bool("DJANGO_TRUST_PROXY_SSL_HEADER"):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

USE_HTTPS = env_bool("USE_HTTPS", False)

APP_NAME = "AESBizNiz ERP"

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # project apps
    "apps.core",
    "apps.accounts",
    "apps.organization",
    "apps.stores",
    "apps.audit_logs",
    "apps.catalog",
    "apps.promotions",
    "apps.inventory",
    "apps.suppliers",
    "apps.customers",
    "apps.commerce",
    "apps.purchases",
    "apps.sales",
    "apps.expenses",
    "apps.treasury",
    "apps.obligations",
    "apps.reports",
    "apps.dashboard",
    'django.contrib.humanize'
    
]

AUTH_USER_MODEL = "accounts.User"

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.otp_assurance_middleware.OTPAssuranceMiddleware",
    "apps.core.module_navigation.ModuleAvailabilityMiddleware",
    "apps.customers.portal_policy.CustomerPortalBoundaryMiddleware",
    "apps.accounts.personnel_middleware.RestrictedPersonnelMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.core.errors.FriendlyNotFoundMiddleware",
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
                "django.template.context_processors.csrf",
                "apps.core.context.app_context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ---------------------------------------------------------------- database
DB_ENGINE = os.environ.get("DB_ENGINE", "mysql").strip().lower()
if DB_ENGINE == "sqlite":
    DATABASES = {
        "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.mysql",
            "NAME": os.environ.get("DB_NAME", "store_management"),
            "USER": os.environ.get("DB_USER", "root"),
            "PASSWORD": os.environ.get("DB_PASSWORD", ""),
            "HOST": os.environ.get("DB_HOST", "127.0.0.1"),
            "PORT": os.environ.get("DB_PORT", "3306"),
            "CONN_MAX_AGE": 60,
            "OPTIONS": {
                "charset": "utf8mb4",
                "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
            },
            "TEST": {"CHARSET": "utf8mb4", "COLLATION": "utf8mb4_unicode_ci"},
        }
    }

# ---------------------------------------------------------------- auth
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "dashboard:index"
LOGOUT_REDIRECT_URL = "home"

SESSION_COOKIE_AGE = int(os.environ.get("SESSION_HOURS", "8")) * 3600
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"

if USE_HTTPS:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_SSL_REDIRECT = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

# ---------------------------------------------------------------- email
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "no-reply@store.local")
EMAIL_HOST = os.environ.get("EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "25"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", False)
EMAIL_TIMEOUT = int(os.environ.get("EMAIL_TIMEOUT", "10"))
BILLING_SITE_URL = os.environ.get("BILLING_SITE_URL", "").rstrip("/")

# ---------------------------------------------------------------- i18n
LANGUAGE_CODE = "en-us"
TIME_ZONE = os.environ.get("DJANGO_TIME_ZONE", "Asia/Manila")
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------- static / media
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# MEDIA_URL = "media/"
# MEDIA_ROOT = BASE_DIR / "media"
# FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
# UPLOAD_MAX_BYTES = 5 * 1024 * 1024

MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

# Private payment proof storage.
# This directory is not served through MEDIA_URL.
PRIVATE_PAYMENT_PROOF_ROOT = BASE_DIR / "private_uploads" / "payment_proofs"
PRIVATE_REGISTRATION_DOCUMENT_ROOT = BASE_DIR / "private_uploads" / "registration_documents"
PRIVATE_CHAT_ROOT = BASE_DIR / "private_uploads" / "chat"
# Optional road-map background; the browser requests visible tiles only on demand.
# Public OSM tiles are a low-volume development default, not a production SLA.
DELIVERY_MAP_TILE_URL = os.environ.get(
    "DELIVERY_MAP_TILE_URL", "https://tile.openstreetmap.org/{z}/{x}/{y}.png" if DEBUG else ""
).strip()
DELIVERY_MAP_ATTRIBUTION = os.environ.get("DELIVERY_MAP_ATTRIBUTION", "© OpenStreetMap contributors")
PRIVATE_CUSTOMER_UPLOAD_ROOT = BASE_DIR / "private_uploads" / "customer_portal"
PRIVATE_PRODUCT_VIDEO_ROOT = BASE_DIR / "private_uploads" / "product_videos"
PRIVATE_MAIL_ROOT = BASE_DIR / "private_uploads" / "mail"

FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
UPLOAD_MAX_BYTES = 5 * 1024 * 1024

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

MESSAGE_TAGS = {
    message_constants.DEBUG: "secondary",
    message_constants.ERROR: "danger",
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
}

# Business selection after authentication; existing operational routes keep their own guards.
ERP_BUSINESS_WORKSPACE_ENABLED = os.environ.get(
    "ERP_BUSINESS_WORKSPACE_ENABLED", "false",
).strip().lower() == "true"

# Opt-in tenant Dashboard PBAC pilot; keep disabled until registry and grants are reviewed.
PAGE_DASHBOARD_PILOT_ENABLED = os.environ.get("PAGE_DASHBOARD_PILOT_ENABLED", "false").strip().lower() == "true"

# Opt-in, read-only operational pilot. Legacy routes remain unchanged.
ERP_UNIFIED_PERMISSIONS_ENABLED = env_bool("ERP_UNIFIED_PERMISSIONS_ENABLED", False)
ERP_CATALOG_CONFIG_ENABLED = env_bool("ERP_CATALOG_CONFIG_ENABLED", False)
ERP_STORE_REPORTS_ENABLED = env_bool("ERP_STORE_REPORTS_ENABLED", False)
ERP_STORE_PROMOTIONS_ENABLED = env_bool("ERP_STORE_PROMOTIONS_ENABLED", False)
ERP_STORE_EXPENSES_ENABLED = env_bool("ERP_STORE_EXPENSES_ENABLED", False)
ERP_TREASURY_ENABLED = env_bool("ERP_TREASURY_ENABLED", False)
ERP_OBLIGATIONS_ENABLED = env_bool("ERP_OBLIGATIONS_ENABLED", False)
ERP_POS_CREDIT_ENABLED = env_bool("ERP_POS_CREDIT_ENABLED", False)
ERP_STORE_CUSTOMERS_ENABLED = env_bool("ERP_STORE_CUSTOMERS_ENABLED", False)
ERP_CUSTOMER_PORTAL_ENABLED = env_bool("ERP_CUSTOMER_PORTAL_ENABLED", False)
ERP_CUSTOMER_DISCOVERY_ENABLED = env_bool("ERP_CUSTOMER_DISCOVERY_ENABLED", False)
ERP_COMMERCE_ENABLED = env_bool("ERP_COMMERCE_ENABLED", False)
ERP_CUSTOMER_CREDIT_POLICY_ENABLED = env_bool("ERP_CUSTOMER_CREDIT_POLICY_ENABLED", False)
ERP_STORE_PURCHASING_ENABLED = env_bool("ERP_STORE_PURCHASING_ENABLED", False)
ERP_STORE_POS_ENABLED = env_bool("ERP_STORE_POS_ENABLED", False)
# Explicit tenant opt-in. Invalid IDs must stop startup rather than silently omit a tenant.
ERP_INVOICE_BUSINESS_IDS = frozenset(
    int(value.strip()) for value in os.environ.get("ERP_INVOICE_BUSINESS_IDS", "").split(",") if value.strip()
)
if any(pk <= 0 for pk in ERP_INVOICE_BUSINESS_IDS):
    raise ValueError("ERP_INVOICE_BUSINESS_IDS must contain positive business IDs.")
ERP_STORE_SALES_READ_ENABLED = env_bool("ERP_STORE_SALES_READ_ENABLED", False)
ERP_STORE_INVENTORY_ENABLED = os.environ.get("ERP_STORE_INVENTORY_ENABLED", "false").strip().lower() == "true"
ERP_INVENTORY_OVERVIEW_PILOT_ENABLED = os.environ.get(
    "ERP_INVENTORY_OVERVIEW_PILOT_ENABLED", "false",
).strip().lower() == "true"

# Opt-in live product catalog. Unreviewed catalog routes are denied in this mode.
ERP_CATALOG_PRODUCTS_PILOT_ENABLED = os.environ.get(
    "ERP_CATALOG_PRODUCTS_PILOT_ENABLED", "false",
).strip().lower() == "true"
