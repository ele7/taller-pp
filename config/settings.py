"""Configuración del sistema de órdenes de trabajo del taller."""
import os
from pathlib import Path

import dj_database_url
from dotenv import dotenv_values
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

archivo_env = dotenv_values(BASE_DIR / ".env", encoding="utf-8-sig", interpolate=False)


def env(nombre, defecto="", anterior=None):
    valor = os.environ.get(nombre)
    # Algunas herramientas de Windows definen DEBUG=release para sus propias compilaciones.
    if valor is not None and not (nombre == "DEBUG" and valor == "release"):
        return valor
    if anterior and anterior in os.environ:
        return os.environ[anterior]
    valor = archivo_env.get(nombre)
    if valor is not None:
        return valor
    valor = archivo_env.get(anterior) if anterior else None
    return valor if valor is not None else defecto


def env_bool(nombre, defecto, anterior=None):
    valor = env(nombre, "1" if defecto else "0", anterior).strip().lower()
    if valor not in {"0", "1", "false", "true", "no", "yes"}:
        raise ImproperlyConfigured(f"{nombre} debe ser un booleano.")
    return valor in {"1", "true", "yes"}


def env_lista(nombre, defecto="", anterior=None):
    return [parte.strip() for parte in env(nombre, defecto, anterior).split(",") if parte.strip()]


DEBUG = env_bool("DEBUG", True, "DJANGO_DEBUG")
SECRET_KEY = env("SECRET_KEY", "dev-solo-para-desarrollo-cambiar" if DEBUG else "", "DJANGO_SECRET_KEY")
if not SECRET_KEY.strip() or (not DEBUG and SECRET_KEY.startswith(("django-insecure-", "dev-solo-"))):
    raise ImproperlyConfigured("Configura SECRET_KEY con un valor privado para producción.")

ALLOWED_HOSTS = env_lista("ALLOWED_HOSTS", "*" if DEBUG else "", "DJANGO_ALLOWED_HOSTS")
if not DEBUG and (not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS):
    raise ImproperlyConfigured("Configura dominios explícitos en ALLOWED_HOSTS para producción.")
CSRF_TRUSTED_ORIGINS = env_lista("CSRF_TRUSTED_ORIGINS", anterior="DJANGO_CSRF_ORIGINS")
SESSION_COOKIE_SECURE = env_bool("SESSION_COOKIE_SECURE", not DEBUG)
CSRF_COOKIE_SECURE = env_bool("CSRF_COOKIE_SECURE", not DEBUG)
SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", not DEBUG)
SECURE_PROXY_SSL_HEADER = (
    ("HTTP_X_FORWARDED_PROTO", "https") if env_bool("SECURE_PROXY_SSL_HEADER", False) else None
)

INSTALLED_APPS = [
    "config.admin.TallerAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "taller",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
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
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
        "OPTIONS": {
            # Varios usuarios en el taller escribiendo a la vez sin "database is locked".
            "timeout": 20,
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
            "transaction_mode": "IMMEDIATE",
        },
    }
}
database_url = env("DATABASE_URL").strip()
if database_url:
    configuracion = dj_database_url.parse(database_url)
    if configuracion["ENGINE"] not in {"django.db.backends.postgresql", "django.db.backends.sqlite3"}:
        raise ImproperlyConfigured("DATABASE_URL debe apuntar a PostgreSQL o SQLite.")
    opciones = DATABASES["default"]["OPTIONS"] if configuracion["ENGINE"].endswith("sqlite3") else {}
    configuracion["OPTIONS"] = {**opciones, **configuracion.get("OPTIONS", {})}
    DATABASES["default"] = configuracion

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "es-cl"
TIME_ZONE = "America/Santiago"
USE_I18N = True
USE_TZ = True

# Fechas como se escriben en Chile: 12-11-2026.
DATE_INPUT_FORMATS = ["%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d"]

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
MEDIA_ROOT = BASE_DIR / "media"
MEDIA_URL = "/media/"
SERIALIZATION_MODULES = {"jsonpreciso": "config.serializador_migracion"}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "/"

# Datos reales del taller. Se configuran una vez en el entorno del VPS.
TALLER = {
    "nombre": env("TALLER_NOMBRE"),
    "rut": env("TALLER_RUT"),
    "direccion": env("TALLER_DIRECCION"),
    "telefono": env("TALLER_TELEFONO"),
    "correo": env("TALLER_CORREO"),
}
