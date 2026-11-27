from django.core.exceptions import PermissionDenied


def puede_ver_costos(usuario):
    if not usuario.is_authenticated or usuario.is_superuser:
        return usuario.is_superuser
    if not hasattr(usuario, "_taller_permite_costos"):
        usuario._taller_permite_costos = usuario.groups.filter(name="Dueño").exists()
    return usuario._taller_permite_costos


def exigir_costos(usuario):
    if not puede_ver_costos(usuario):
        raise PermissionDenied
