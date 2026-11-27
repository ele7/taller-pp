"""Password-free access for the explicitly launched local workshop server."""

from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured

from .settings import *  # noqa: F403


if (
    not DEBUG
    or DATABASES["default"]["ENGINE"] != "django.db.backends.sqlite3"
    or Path(DATABASES["default"]["NAME"]).resolve() != BASE_DIR / "db.sqlite3"
):
    raise ImproperlyConfigured("El acceso local requiere DEBUG y db.sqlite3.")

ALLOWED_HOSTS = ["127.0.0.1", "localhost", "[::1]"]
MIDDLEWARE = [*MIDDLEWARE, "config.settings_local.acceso_local"]


def acceso_local(get_response):
    def middleware(request):
        if (
            not request.user.is_authenticated
            and request.META.get("REMOTE_ADDR") in {"127.0.0.1", "::1"}
            and not request.headers.get("Forwarded")
            and not request.headers.get("X-Forwarded-For")
            and not request.path_info.startswith("/admin/")
        ):
            request.get_host()
            usuario = get_user_model().objects.filter(
                username="eleazarpereira", is_active=True
            ).first()
            if usuario is not None:
                request.user = usuario
        return get_response(request)

    return middleware
