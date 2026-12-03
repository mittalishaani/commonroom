from django.conf import settings
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.admin.sites import AdminSite
from django.core.exceptions import ValidationError


def is_developer(user):
    return (
        user.is_active and user.is_staff and user.is_superuser
        and user.get_username() == settings.COMMONROOM_DEVELOPER_USERNAME
    )


class DeveloperLoginForm(AdminAuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not is_developer(user):
            raise ValidationError(self.error_messages["invalid_login"], code="invalid_login",
                                  params={"username": self.username_field.verbose_name})


class DeveloperAdminSite(AdminSite):
    site_header = "Commonroom developer admin"
    login_form = DeveloperLoginForm

    def has_permission(self, request):
        return is_developer(request.user)
