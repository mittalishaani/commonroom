from datetime import timedelta

from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import Exchange, Resource

Status = Exchange.Status

LABELS = {
    "approve": "Approve request", "decline": "Decline request", "cancel": "Cancel request",
    "activate": "Check out item", "complete": "Check in return",
}


def available_actions(exchange, user):
    if user.is_staff:
        return {}
    if exchange.resource.owner_id == user.pk:
        if exchange.status == Status.PENDING:
            if exchange.requester.is_staff:
                return {"decline": LABELS["decline"]}
            return {"approve": LABELS["approve"], "decline": LABELS["decline"]}
        if exchange.status == Status.APPROVED:
            label = {
                Resource.Kind.EXHAUSTIBLE: "Confirm collection",
                Resource.Kind.SUBSCRIPTION: "Confirm access started",
            }.get(exchange.resource.kind, LABELS["activate"])
            actions = {"cancel": "Release reservation"}
            if not exchange.requester.is_staff and (
                exchange.resource.kind != Resource.Kind.REUSABLE or exchange.photo_confirmed_at
            ):
                actions = {"activate": label, **actions}
            return actions
        if exchange.status == Status.ACTIVE:
            label = "Confirm access ended" if exchange.resource.kind == Resource.Kind.SUBSCRIPTION else LABELS["complete"]
            return {"complete": label}
    if exchange.requester_id == user.pk and exchange.status in (Status.PENDING, Status.APPROVED):
        actions = {"cancel": LABELS["cancel"]}
        if (exchange.status == Status.APPROVED and exchange.has_photo
                and not exchange.photo_confirmed_at and not exchange.resource.owner.is_staff):
            actions = {"verify": "Confirm photo review", **actions}
        return actions
    return {}


def transition(exchange, user, action, photo_digest=""):
    """Apply a transition inside the caller's write transaction."""
    if action not in available_actions(exchange, user):
        raise ValidationError("This action is no longer available.")
    resource = exchange.resource
    event = {
        "approve": "Request approved", "decline": "Request declined", "cancel": "Request cancelled",
        "verify": "Condition photo reviewed", "activate": "Checked out", "complete": "Checked in",
    }[action]
    if action == "approve":
        if not resource.is_public:
            raise ValidationError("Relist this resource before approving requests.")
        if exchange.quantity > resource.available:
            raise ValidationError("There are too few units or slots available to approve this request.")
        if exchange.days and exchange.days > resource.max_days:
            raise ValidationError("This request exceeds the current day limit. Ask the member to send a new request.")
        if resource.kind == Resource.Kind.SUBSCRIPTION and exchange.accepted_terms != resource.fair_use_terms:
            raise ValidationError("The fair-use terms changed. Ask the member to submit a new request.")
        if resource.kind != Resource.Kind.SUBSCRIPTION:
            offered = {point.pk: str(point) for point in resource.pickup_points.filter(active=True)}
            if (offered.get(exchange.pickup_point_id) != exchange.agreed_pickup
                    or (resource.kind == Resource.Kind.REUSABLE
                        and offered.get(exchange.return_point_id) != exchange.agreed_return)):
                raise ValidationError("A meeting point changed. Ask the member to submit a new request.")
        exchange.status = Status.APPROVED
    elif action == "decline":
        exchange.status = Status.DECLINED
    elif action == "cancel":
        exchange.status = Status.CANCELLED
    elif action == "verify":
        if photo_digest != exchange.photo_digest:
            raise ValidationError("The photo changed. Review the current photo before confirming.")
        exchange.photo_confirmed_at = timezone.now()
    elif action == "activate":
        if resource.kind == Resource.Kind.EXHAUSTIBLE:
            resource.quantity -= exchange.quantity
            resource.save(update_fields=["quantity"])
            exchange.status = Status.COMPLETED
            event = "Collection confirmed"
        else:
            exchange.status = Status.ACTIVE
            exchange.due_at = timezone.now() + timedelta(days=exchange.days)
            if resource.kind == Resource.Kind.SUBSCRIPTION:
                event = "Access started"
    elif action == "complete":
        exchange.status = Status.COMPLETED
        if resource.kind == Resource.Kind.SUBSCRIPTION:
            event = "Access ended"
    exchange.save(update_fields=["status", "due_at", "photo_confirmed_at", "updated_at"])
    exchange.events.create(actor=user, label=event)
