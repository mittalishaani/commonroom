from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from sharing.models import Exchange

MODERATION_PERMISSIONS = {
    "auth": ("view_user", "change_user"),
    "sharing": (
        "view_pickuppoint", "add_pickuppoint", "change_pickuppoint",
        "view_resource", "change_resource", "view_listingreport", "change_listingreport",
    ),
}


class Command(BaseCommand):
    help = "Give an existing account access to Commonroom's moderation screens."

    def add_arguments(self, parser):
        parser.add_argument("username")

    @transaction.atomic
    def handle(self, *args, **options):
        username = options["username"]
        if username == settings.COMMONROOM_DEVELOPER_USERNAME:
            raise CommandError("The developer account has a separate role.")
        user = get_user_model().objects.filter(username=username).first()
        if user is None:
            raise CommandError("Create the member account first.")
        if not user.is_staff and Exchange.objects.filter(status__in=Exchange.OPEN).filter(
            Q(requester=user) | Q(resource__owner=user)
        ).exists():
            raise CommandError("Close this member's open exchanges before granting moderation access.")
        user.is_staff = True
        user.is_superuser = False
        user.save(update_fields=["is_staff", "is_superuser"])
        for app_label, codenames in MODERATION_PERMISSIONS.items():
            user.user_permissions.add(*Permission.objects.filter(
                content_type__app_label=app_label, codename__in=codenames,
            ))
        self.stdout.write(self.style.SUCCESS(f"Moderation role granted to {user.get_username()}."))
