"""Acceso local de solo lectura al dashboard de la copia de simulación."""

from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from .settings import *  # noqa: F403


if (
    DATABASES["default"]["ENGINE"] != "django.db.backends.sqlite3"
    or Path(DATABASES["default"]["NAME"]).resolve()
    != BASE_DIR / "db.demo-rentabilidad.sqlite3"
):
    raise ImproperlyConfigured("Este modo requiere la base de simulación.")

MIDDLEWARE = [*MIDDLEWARE, "config.settings_demo.dashboard_local"]
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "[::1]"]


def dashboard_local(get_response):
    def middleware(request):
        if (
            request.method in {"GET", "HEAD"}
            and request.path_info == "/rentabilidad/"
            and request.META.get("REMOTE_ADDR") in {"127.0.0.1", "::1"}
            and not request.headers.get("X-Forwarded-For")
            and not request.headers.get("Forwarded")
        ):
            from django.contrib.auth import get_user_model

            usuario = get_user_model().objects.filter(
                username="eleazarpereira", is_active=True
            ).first()
            if usuario is not None:
                request.user = usuario
        return get_response(request)

    return middleware
