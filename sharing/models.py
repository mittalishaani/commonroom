from django.conf import settings
from django.db import models
from django.db.models import Exists, OuterRef, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone


class Profile(models.Model):
    class Gender(models.TextChoices):
        WOMAN = "woman", "Woman"
        MAN = "man", "Man"
        NONBINARY = "nonbinary", "Non-binary"
        SELF_DESCRIBE = "self_describe", "Another gender"
        PRIVATE = "private", "Prefer not to say"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    full_name = models.CharField(max_length=120)
    neighborhood = models.CharField(max_length=100, help_text="Use a neighborhood or locality only.")
    gender = models.CharField(max_length=16, choices=Gender, default=Gender.PRIVATE)

    @property
    def display_name(self):
        names = self.full_name.split()
        return names[0] if names else "Member"

    def __str__(self):
        return self.full_name or self.user.get_username()


class ResourceQuerySet(models.QuerySet):
    def public(self):
        return self.filter(listed=True, moderation_hidden=False, owner__is_active=True, owner__is_staff=False)

    def with_listing_photo(self):
        return self.annotate(has_listing_photo=Exists(ResourcePhoto.objects.filter(resource=OuterRef("pk"))))

    def with_inventory(self):
        return self.annotate(reserved=Coalesce(
            Sum("exchanges__quantity", filter=Q(exchanges__status__in=Exchange.HOLDING)),
            Value(0),
        ))


class PickupPoint(models.Model):
    name = models.CharField(max_length=100)
    location = models.CharField(max_length=150, help_text="A public meeting spot, such as a library entrance.")
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name", "location"]
        constraints = [models.UniqueConstraint(fields=["name", "location"], name="unique_pickup_point")]

    def __str__(self):
        return f"{self.name} · {self.location}"


class Resource(models.Model):
    class Kind(models.TextChoices):
        REUSABLE = "reusable", "Reusable item"
        EXHAUSTIBLE = "exhaustible", "Single-use item"
        SUBSCRIPTION = "subscription", "Subscription"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    title = models.CharField(max_length=100)
    kind = models.CharField(max_length=16, choices=Kind)
    description = models.TextField(max_length=1500)
    location = models.CharField(max_length=100, help_text="A neighborhood or general pickup area.")
    quantity = models.PositiveIntegerField(
        default=1, verbose_name="Total units or slots",
        help_text="Include units or slots currently reserved or in use. Exclude collected single-use items.",
    )
    max_days = models.PositiveSmallIntegerField(default=14, verbose_name="Maximum days per request")
    care_instructions = models.TextField(blank=True, max_length=1500)
    return_instructions = models.TextField(blank=True, max_length=1500)
    fair_use_terms = models.TextField(blank=True, max_length=2000, verbose_name="Fair-use terms and conditions")
    handoff_instructions = models.TextField(
        blank=True, max_length=1500,
        help_text="Visible to the requester after approval. For subscriptions, describe the authorized invite process.",
    )
    pickup_points = models.ManyToManyField(PickupPoint, blank=True, verbose_name="Offered pickup and drop-off points")
    listed = models.BooleanField(default=True, verbose_name="Show in the community catalog")
    moderation_hidden = models.BooleanField(default=False, verbose_name="Hidden by moderation")
    demo_image = models.CharField(max_length=40, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = ResourceQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(kind="reusable") | (~Q(care_instructions="") & ~Q(return_instructions="")),
                name="reusable_requires_instructions",
            ),
            models.CheckConstraint(
                condition=~Q(kind="subscription") | ~Q(fair_use_terms=""),
                name="subscription_requires_terms",
            ),
            models.CheckConstraint(condition=Q(max_days__gte=1, max_days__lte=365), name="valid_max_days"),
        ]

    @property
    def is_public(self):
        return self.listed and not self.moderation_hidden and self.owner.is_active and not self.owner.is_staff

    @property
    def available(self):
        reserved = getattr(self, "reserved", None)
        if reserved is None:
            reserved = self.exchanges.filter(status__in=Exchange.HOLDING).aggregate(
                total=Sum("quantity", default=0)
            )["total"]
        return self.quantity - reserved

    def __str__(self):
        return self.title


class ResourcePhoto(models.Model):
    resource = models.OneToOneField(Resource, on_delete=models.CASCADE, related_name="listing_image")
    content = models.BinaryField()


class ListingReport(models.Model):
    class Target(models.TextChoices):
        LISTING = "listing", "The listing"
        OWNER = "owner", "The listing owner"

    class Status(models.TextChoices):
        OPEN = "open", "Needs review"
        REVIEWED = "reviewed", "Reviewed"
        DISMISSED = "dismissed", "Dismissed"
        HIDDEN = "hidden", "Listing hidden"

    resource = models.ForeignKey(Resource, on_delete=models.PROTECT)
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="listing_reports")
    target = models.CharField(max_length=8, choices=Target)
    details = models.TextField(max_length=1500)
    status = models.CharField(max_length=10, choices=Status, default=Status.OPEN)
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="reports_reviewed"
    )

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["resource", "reporter", "target"], condition=Q(status="open"),
                name="one_open_report_per_member_and_target",
            ),
        ]


class Exchange(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        ACTIVE = "active", "In use"
        COMPLETED = "completed", "Completed"
        DECLINED = "declined", "Declined"
        CANCELLED = "cancelled", "Cancelled"

    HOLDING = (Status.APPROVED, Status.ACTIVE)
    OPEN = (Status.PENDING, *HOLDING)

    resource = models.ForeignKey(Resource, related_name="exchanges", on_delete=models.PROTECT)
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField()
    days = models.PositiveSmallIntegerField(null=True, blank=True)
    note = models.TextField(blank=True, max_length=1000)
    status = models.CharField(max_length=12, choices=Status, default=Status.PENDING)
    accepted_terms = models.TextField(blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    pickup_point = models.ForeignKey(PickupPoint, null=True, on_delete=models.PROTECT, related_name="+")
    return_point = models.ForeignKey(PickupPoint, null=True, on_delete=models.PROTECT, related_name="+")
    agreed_pickup = models.CharField(max_length=255, blank=True)
    agreed_return = models.CharField(max_length=255, blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    handoff_photo = models.BinaryField(null=True)
    has_photo = models.BooleanField(default=False)
    photo_digest = models.CharField(max_length=64, blank=True)
    photo_confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["resource", "requester"], condition=Q(status__in=["pending", "approved", "active"]),
                name="one_open_request_per_resource_and_member",
            ),
            models.CheckConstraint(condition=Q(quantity__gte=1), name="exchange_positive_quantity"),
        ]

    def __str__(self):
        return f"{self.resource} / {self.requester}"

    @property
    def overdue(self):
        return self.status == self.Status.ACTIVE and self.due_at and self.due_at < timezone.now()


class ExchangeEvent(models.Model):
    exchange = models.ForeignKey(Exchange, related_name="events", on_delete=models.CASCADE)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    label = models.CharField(max_length=60)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]


class Rating(models.Model):
    exchange = models.ForeignKey(Exchange, related_name="ratings", on_delete=models.PROTECT)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="ratings_given")
    subject = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="ratings_received")
    score = models.PositiveSmallIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["exchange", "reviewer"], name="one_rating_per_reviewer"),
            models.CheckConstraint(condition=Q(score__gte=1, score__lte=5), name="valid_rating"),
        ]
