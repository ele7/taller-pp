from django.contrib.admin import AdminSite
from django.contrib.admin.apps import AdminConfig


class TallerAdminSite(AdminSite):
    def has_permission(self, request):
        return super().has_permission(request) and request.user.is_superuser


class TallerAdminConfig(AdminConfig):
    default_site = "config.admin.TallerAdminSite"
