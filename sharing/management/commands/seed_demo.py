from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from sharing.models import PickupPoint, Profile, Resource


class Command(BaseCommand):
    help = "Create example listings, public pickup points, and two local demo accounts."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Demo accounts require DJANGO_DEBUG=1.")
        User = get_user_model()
        members = {}
        for username, name, area in (
            ("demo_maya", "Maya Sen", "Maple Ward"),
            ("demo_ravi", "Ravi Shah", "Market Quarter"),
        ):
            member, created = User.objects.get_or_create(username=username)
            if created:
                member.set_password("Commonroom-Demo-2026!")
                member.save(update_fields=["password"])
                Profile.objects.create(user=member, full_name=name, neighborhood=area)
            members[username] = member
        library, _ = PickupPoint.objects.get_or_create(
            name="Central Library", location="Main entrance · Example location"
        )
        market, _ = PickupPoint.objects.get_or_create(
            name="Market Square", location="Information kiosk · Example location"
        )
        reusable = Resource.Kind.REUSABLE
        rows = [
            ("garden", "Garden tool set", reusable, "demo_ravi", "Maple Ward", 2,
             "A trowel, pruners, and gloves for a weekend of gardening.",
             "Brush away soil and dry each tool after use.", "Return every tool and both gloves together."),
            ("calculator", "Scientific calculator", reusable, "demo_maya", "Library District", 1,
             "A scientific calculator for class, exam practice, or problem sets. Includes a slide cover.",
             "Keep the cover on when carrying it and avoid moisture.", "Return with the cover and working batteries."),
            ("camera", "Mirrorless camera kit", reusable, "demo_ravi", "Market Quarter", 1,
             "Compact mirrorless camera with a kit lens, padded case, and battery charger.",
             "Use the strap, fit the lens cap between uses, and keep the kit dry.",
             "Bring the camera, battery, charger, lens, caps, and case to the agreed return point."),
            ("audio", "Audiobook club access", Resource.Kind.SUBSCRIPTION, "demo_ravi", "Online", 2,
             "A guest seat in our community listening group, with a rotating collection of audiobooks.",
             "", ""),
            ("seeds", "Herb seed packets", Resource.Kind.EXHAUSTIBLE, "demo_maya", "Library District", 8,
             "Extra basil, coriander, and dill seeds from this season’s community garden.",
             "", ""),
            ("drill", "Cordless drill kit", reusable, "demo_maya", "Maple Ward", 1,
             "A dependable cordless drill with a driver bit set and charger for small projects.",
             "Keep the drill dry and use the correct bits for your material.",
             "Pack the drill, bits, battery, and charger in the case before returning them."),
        ]
        for image, title, kind, username, area, quantity, description, care, returns in rows:
            online = kind == Resource.Kind.SUBSCRIPTION
            resource, created = Resource.objects.get_or_create(owner=members[username], title=title, defaults={
                "kind": kind, "description": description, "location": area, "quantity": quantity,
                "max_days": 14 if kind != Resource.Kind.EXHAUSTIBLE else 1,
                "care_instructions": care, "return_instructions": returns, "demo_image": image,
                "fair_use_terms": (
                    "Use one authorized guest seat for personal listening. Keep your invite private, "
                    "follow the service’s sharing rules, and relinquish access at the end of your booking."
                    if online else ""
                ),
                "handoff_instructions": (
                    "The group coordinator will arrange an authorized invitation for your seat."
                    if online else "Check the agreed meeting point before coordinating the handoff."
                ),
            })
            if created and not online:
                resource.pickup_points.set([library, market])
        self.stdout.write(self.style.SUCCESS("Demo catalog ready. Accounts: demo_maya and demo_ravi."))
