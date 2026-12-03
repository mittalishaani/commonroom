from hashlib import sha256

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Avg, Count, Exists, F, OuterRef, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.http import require_POST

from .accounts import ProfileForm, SignupForm, community_member_required
from .forms import ExchangeForm, ListingReportForm, PhotoForm, RatingForm, ResourceForm
from .models import Exchange, PickupPoint, Profile, Rating, Resource, ResourcePhoto
from .navigation import back_link_for
from .workflow import available_actions, transition

Status = Exchange.Status


def catalog(request):
    listed = Resource.objects.public()
    query = request.GET.get("q", "").strip()[:150]
    kind = request.GET.get("kind", "")
    resources = listed.with_inventory().with_listing_photo().select_related("owner__profile").annotate(
        has_meeting_point=Exists(PickupPoint.objects.filter(active=True, resource=OuterRef("pk")))
    )
    if query:
        resources = resources.filter(
            Q(title__icontains=query) | Q(description__icontains=query) | Q(location__icontains=query)
        )
    if kind in Resource.Kind.values:
        resources = resources.filter(kind=kind)
    available_only = request.GET.get("available") == "1"
    if available_only:
        resources = resources.filter(
            Q(has_meeting_point=True) | Q(kind=Resource.Kind.SUBSCRIPTION), quantity__gt=F("reserved")
        )
    resources = list(resources.order_by("-created_at", "-pk"))
    counts = listed.aggregate(
        total=Count("id"),
        reusable=Count("id", filter=Q(kind=Resource.Kind.REUSABLE)),
        exhaustible=Count("id", filter=Q(kind=Resource.Kind.EXHAUSTIBLE)),
        subscription=Count("id", filter=Q(kind=Resource.Kind.SUBSCRIPTION)),
    )
    categories = [
        ("", "All resources", counts["total"], "grid"),
        ("reusable", "Reusable items", counts["reusable"], "repeat"),
        ("exhaustible", "Single-use items", counts["exhaustible"], "leaf"),
        ("subscription", "Subscriptions", counts["subscription"], "ticket"),
    ]
    return render(request, "sharing/catalog.html", {
        "resources": resources, "query": query, "kind": kind, "available_only": available_only,
        "categories": categories, "counts": counts,
    })


def leaderboard(request):
    leaders = list(
        Profile.objects.annotate(shares=Count(
            "user__resource__exchanges", filter=Q(user__resource__exchanges__status=Status.COMPLETED)
        )).filter(shares__gt=0).order_by("-shares", "full_name", "pk")[:25]
    )
    last_shares = None
    for position, profile in enumerate(leaders, start=1):
        if profile.shares != last_shares:
            rank = position
            last_shares = profile.shares
        profile.rank = rank
    return render(request, "sharing/leaderboard.html", {"leaders": leaders})


def can_inspect_resource(user):
    return user.is_active and user.is_staff and (
        user.has_perm("sharing.view_resource") or user.has_perm("sharing.change_resource")
    )


def resource_detail(request, pk, report_form=None):
    resource = get_object_or_404(
        Resource.objects.with_inventory().with_listing_photo().select_related("owner__profile"), pk=pk
    )
    is_owner = not request.user.is_staff and request.user.pk == resource.owner_id
    can_moderate = can_inspect_resource(request.user)
    if not resource.is_public and not is_owner and not can_moderate:
        raise Http404
    points = list(resource.pickup_points.filter(active=True))
    current = None
    if request.user.is_authenticated and not request.user.is_staff and not is_owner:
        current = resource.exchanges.filter(requester=request.user, status__in=Exchange.OPEN).first()
    reputation = Rating.objects.filter(subject=resource.owner).aggregate(average=Avg("score"), count=Count("id"))
    return render(request, "sharing/resource_detail.html", {
        "resource": resource, "is_owner": is_owner, "can_moderate": can_moderate,
        "current": current, "reputation": reputation,
        "points": points, "can_request": not request.user.is_staff and resource.is_public and resource.available > 0
        and (points or resource.kind == Resource.Kind.SUBSCRIPTION),
        "report_form": report_form if report_form is not None else ListingReportForm(),
    })


@community_member_required
def edit_resource(request, pk=None):
    with transaction.atomic():
        resource = (
            get_object_or_404(Resource.objects.with_inventory().with_listing_photo(), pk=pk, owner=request.user)
            if pk else Resource(owner=request.user)
        )
        submitted = request.method == "POST"
        form = ResourceForm(request.POST if submitted else None, request.FILES if submitted else None, instance=resource)
        if submitted and form.is_valid():
            resource = form.save()
            photo = form.cleaned_data["listing_photo"]
            if photo:
                ResourcePhoto.objects.update_or_create(resource=resource, defaults={"content": photo})
            elif form.cleaned_data.get("remove_photo"):
                ResourcePhoto.objects.filter(resource=resource).delete()
            messages.success(request, "Your listing has been saved.")
            if pk:
                return redirect(back_link_for(request)["url"])
            return redirect("resource_detail", pk=resource.pk)
    return render(request, "sharing/resource_form.html", {"form": form, "editing": pk is not None})


def listing_photo(request, pk):
    photos = ResourcePhoto.objects.all()
    if not can_inspect_resource(request.user):
        visible = Q(resource__in=Resource.objects.public())
        if request.user.is_authenticated and not request.user.is_staff:
            visible |= Q(resource__owner_id=request.user.pk)
        photos = photos.filter(visible)
    photo = get_object_or_404(photos, resource_id=pk)
    return HttpResponse(bytes(photo.content), content_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


@community_member_required
def request_resource(request, pk):
    with transaction.atomic():
        resource = get_object_or_404(Resource.objects.public().with_inventory(), pk=pk)
        if resource.owner_id == request.user.pk:
            return redirect("resource_detail", pk=pk)
        current = resource.exchanges.filter(requester=request.user, status__in=Exchange.OPEN).first()
        if current:
            return redirect("exchange_detail", pk=current.pk)
        if resource.available < 1:
            messages.error(request, "This resource is currently unavailable.")
            return redirect("resource_detail", pk=pk)
        if resource.kind != Resource.Kind.SUBSCRIPTION and not resource.pickup_points.filter(active=True).exists():
            messages.error(request, "The owner needs to offer a public pickup point.")
            return redirect("resource_detail", pk=pk)
        signature = salted_hmac(
            "subscription-terms", f"{resource.pk}:{resource.fair_use_terms}", algorithm="sha256"
        ).hexdigest()
        form = ExchangeForm(
            request.POST if request.method == "POST" else None, resource=resource, signature=signature,
        )
        if request.method == "POST" and form.is_valid():
            accepted = form.cleaned_data.get("accept_terms", False)
            pickup = form.cleaned_data.get("pickup_point")
            return_point = form.cleaned_data.get("return_point")
            exchange = Exchange.objects.create(
                resource=resource, requester=request.user, quantity=form.cleaned_data["quantity"],
                days=form.cleaned_data.get("days"), note=form.cleaned_data["note"],
                accepted_terms=resource.fair_use_terms if accepted else "",
                accepted_at=timezone.now() if accepted else None,
                pickup_point=pickup, return_point=return_point,
                agreed_pickup=str(pickup) if pickup else "", agreed_return=str(return_point) if return_point else "",
            )
            exchange.events.create(actor=request.user, label="Request sent")
            messages.success(request, "Request sent. You can follow it in My activity.")
            return redirect("exchange_detail", pk=exchange.pk)
        if form.is_bound and "terms_signature" in form.errors:
            updated_data = form.data.copy()
            updated_data.pop("accept_terms", None)
            form.data = updated_data
    return render(request, "sharing/request_form.html", {"resource": resource, "form": form, "signature": signature})


@community_member_required
def activity(request):
    section = request.GET.get("tab", "sent")
    if section not in {"sent", "received", "listings"}:
        section = "sent"
    status_options = (
        [("listed", "Listed"), ("unlisted", "Unlisted")] if section == "listings"
        else [*Status.choices, ("overdue", "Overdue")]
    )
    selected = request.GET.get("status", "")
    if selected not in dict(status_options):
        selected = ""
    received = Exchange.objects.filter(resource__owner=request.user)
    exchanges = received if section == "received" else Exchange.objects.filter(requester=request.user)
    exchanges = exchanges.select_related("resource__owner__profile", "requester__profile").defer("handoff_photo")
    listings = Resource.objects.with_inventory().filter(owner=request.user)
    if section == "listings":
        if selected == "listed":
            listings = listings.filter(listed=True, moderation_hidden=False)
        elif selected == "unlisted":
            listings = listings.exclude(listed=True, moderation_hidden=False)
    elif selected == "overdue":
        exchanges = exchanges.filter(status=Status.ACTIVE, due_at__lt=timezone.now())
    elif selected:
        exchanges = exchanges.filter(status=selected)
    profile, _ = Profile.objects.get_or_create(user=request.user)
    rating = Rating.objects.filter(subject=request.user).aggregate(average=Avg("score"), count=Count("id"))
    return render(request, "sharing/activity.html", {
        "section": section, "profile": profile, "rating": rating,
        "status_options": status_options, "selected": selected,
        "received_count": received.filter(status=Status.PENDING).count(),
        "exchanges": exchanges, "listings": listings,
    })


def member_exchange(user, pk):
    return get_object_or_404(
        Exchange.objects.select_related("resource__owner__profile", "requester__profile").defer("handoff_photo")
        .filter(Q(resource__owner=user) | Q(requester=user)), pk=pk,
    )


@community_member_required
def exchange_detail(request, pk):
    exchange = member_exchange(request.user, pk)
    owner = exchange.resource.owner_id == request.user.pk
    rating = exchange.ratings.filter(reviewer=request.user).first()
    counterpart_id = exchange.requester_id if owner else exchange.resource.owner_id
    reputation = Rating.objects.filter(subject_id=counterpart_id).aggregate(average=Avg("score"), count=Count("id"))
    return render(request, "sharing/exchange_detail.html", {
        "back_link": back_link_for(request, exchange_owner=owner),
        "exchange": exchange, "owner": owner, "actions": available_actions(exchange, request.user),
        "show_photo": exchange.has_photo and (owner or exchange.status in (*Exchange.HOLDING, Status.COMPLETED)),
        "can_rate": exchange.status == Status.COMPLETED and exchange.resource.kind == Resource.Kind.REUSABLE,
        "rating": rating, "reputation": reputation, "rating_form": RatingForm(), "photo_form": PhotoForm(),
        "events": exchange.events.select_related("actor__profile"),
    })


@community_member_required
@require_POST
@transaction.atomic
def exchange_action(request, pk, action):
    exchange = member_exchange(request.user, pk)
    if action == "photo":
        if (exchange.resource.owner_id != request.user.pk or exchange.status != Status.APPROVED
                or exchange.resource.kind != Resource.Kind.REUSABLE):
            raise Http404
        form = PhotoForm(request.POST, request.FILES)
        if not form.is_valid():
            for error in form.errors["photo"]:
                messages.error(request, error)
            return redirect("exchange_detail", pk=pk)
        exchange.handoff_photo = form.cleaned_data["photo"]
        exchange.has_photo = True
        exchange.photo_digest = sha256(exchange.handoff_photo).hexdigest()
        exchange.photo_confirmed_at = None
        exchange.save(update_fields=["handoff_photo", "has_photo", "photo_digest", "photo_confirmed_at", "updated_at"])
        exchange.events.create(actor=request.user, label="Condition photo uploaded")
    elif action == "rate":
        if exchange.status != Status.COMPLETED or exchange.resource.kind != Resource.Kind.REUSABLE:
            raise Http404
        form = RatingForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Choose a rating from 1 to 5.")
            return redirect("exchange_detail", pk=pk)
        subject_id = exchange.requester_id if request.user.pk == exchange.resource.owner_id else exchange.resource.owner_id
        _, created = Rating.objects.get_or_create(
            exchange=exchange, reviewer=request.user, defaults={"subject_id": subject_id, "score": form.cleaned_data["score"]},
        )
        if not created:
            messages.error(request, "You’ve already rated this exchange.")
            return redirect("exchange_detail", pk=pk)
    else:
        try:
            transition(exchange, request.user, action, request.POST.get("photo_digest", ""))
        except ValidationError as error:
            messages.error(request, error.messages[0])
            return redirect("exchange_detail", pk=pk)
    messages.success(request, "Exchange updated.")
    return redirect("exchange_detail", pk=pk)


@community_member_required
def handoff_photo(request, pk):
    exchange = member_exchange(request.user, pk)
    visible = request.user.pk == exchange.resource.owner_id or exchange.status in (*Exchange.HOLDING, Status.COMPLETED)
    if not visible or not exchange.has_photo:
        raise Http404
    return HttpResponse(bytes(exchange.handoff_photo), content_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


def signup(request):
    if request.user.is_authenticated:
        return redirect("catalog")
    form = SignupForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        login(request, form.save())
        messages.success(request, "Welcome to Commonroom.")
        return redirect("catalog")
    return render(request, "sharing/account.html", {"form": form, "heading": "Join Commonroom", "button": "Create account"})


@login_required
def profile_settings(request):
    profile, _ = Profile.objects.get_or_create(user=request.user)
    form = ProfileForm(request.POST if request.method == "POST" else None, instance=profile)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Your profile has been updated.")
        return redirect("profile_settings")
    return render(request, "sharing/account.html", {
        "form": form, "heading": "Your profile", "button": "Save profile", "editing_profile": True,
    })
