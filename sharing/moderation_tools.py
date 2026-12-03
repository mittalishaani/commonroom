from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .forms import PickupPointForm
from .models import PickupPoint, Resource
from .navigation import back_link_for


def require_moderator(user, *permissions):
    if not user.is_active or not user.is_staff:
        raise Http404
    if permissions and not any(user.has_perm(permission) for permission in permissions):
        raise Http404


def render_list(request, section, rows, query, status, statuses):
    return render(request, "sharing/moderation_list.html", {
        "section": section, "page": Paginator(rows, 20).get_page(request.GET.get("page")),
        "query": query, "status": status, "statuses": statuses,
    })


@never_cache
def points(request):
    require_moderator(request.user, "sharing.view_pickuppoint", "sharing.change_pickuppoint", "sharing.add_pickuppoint")
    query = request.GET.get("q", "").strip()[:150]
    status = request.GET.get("status", "")
    rows = PickupPoint.objects.order_by("name", "location", "pk")
    if query:
        rows = rows.filter(Q(name__icontains=query) | Q(location__icontains=query))
    if status in {"active", "retired"}:
        rows = rows.filter(active=status == "active")
    return render_list(request, "points", rows, query, status, [("active", "Active"), ("retired", "Retired")])


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def point_form(request, pk=None):
    if pk is None:
        require_moderator(request.user, "sharing.add_pickuppoint")
    elif request.method == "POST":
        require_moderator(request.user, "sharing.change_pickuppoint")
    else:
        require_moderator(request.user, "sharing.view_pickuppoint", "sharing.change_pickuppoint")
    point = get_object_or_404(PickupPoint, pk=pk) if pk is not None else None
    form = PickupPointForm(request.POST if request.method == "POST" else None, instance=point)
    if request.method == "POST":
        with transaction.atomic():
            if form.is_valid():
                form.save()
                messages.success(request, "Meeting point saved.")
                return redirect(back_link_for(request)["url"])
    can_edit = pk is None or request.user.has_perm("sharing.change_pickuppoint")
    if not can_edit:
        for field in form.fields.values():
            field.disabled = True
    return render(request, "sharing/moderation_detail.html", {
        "section": "points", "record": point, "form": form, "can_edit": can_edit,
    })


@never_cache
def members(request):
    require_moderator(request.user, "auth.view_user", "auth.change_user")
    query = request.GET.get("q", "").strip()[:150]
    status = request.GET.get("status", "")
    rows = get_user_model().objects.select_related("profile").order_by("username", "pk")
    if query:
        rows = rows.filter(Q(username__icontains=query) | Q(profile__full_name__icontains=query))
    if status in {"active", "suspended"}:
        rows = rows.filter(is_active=status == "active")
    return render_list(request, "members", rows, query, status, [("active", "Active"), ("suspended", "Suspended")])


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def member(request, pk):
    user = request.user
    require_moderator(user, "auth.view_user", "auth.change_user")
    users = get_user_model().objects
    account = get_object_or_404(users.select_related("profile"), pk=pk)
    can_edit = user.has_perm("auth.change_user") and not (account.is_staff or account.is_superuser)
    if request.method == "POST":
        if not can_edit:
            raise Http404
        action = request.POST.get("action")
        if action not in {"suspend", "reactivate"}:
            return HttpResponseBadRequest("Select a valid account action.")
        with transaction.atomic():
            eligible = users.filter(pk=pk, is_staff=False, is_superuser=False)
            get_object_or_404(eligible)
            eligible.update(is_active=action == "reactivate")
        messages.success(request, "Account suspended." if action == "suspend" else "Account reactivated.")
        return redirect(request.get_full_path())
    return render(request, "sharing/moderation_detail.html", {
        "section": "members", "record": account, "can_edit": can_edit,
    })


@never_cache
def listings(request):
    require_moderator(request.user, "sharing.view_resource", "sharing.change_resource")
    query = request.GET.get("q", "").strip()[:150]
    status = request.GET.get("status", "")
    rows = Resource.objects.select_related("owner")
    if query:
        rows = rows.filter(Q(title__icontains=query) | Q(owner__username__icontains=query))
    if status == "visible":
        rows = rows.public()
    elif status == "hidden":
        rows = rows.filter(moderation_hidden=True)
    return render_list(request, "listings", rows, query, status, [("visible", "Public"), ("hidden", "Hidden by moderation")])


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def listing(request, pk):
    user = request.user
    require_moderator(user, "sharing.view_resource", "sharing.change_resource")
    resource = get_object_or_404(Resource.objects.select_related("owner").with_listing_photo(), pk=pk)
    can_edit = user.has_perm("sharing.change_resource")
    if request.method == "POST":
        if not can_edit:
            raise Http404
        action = request.POST.get("action")
        if action not in {"hide", "restore"}:
            return HttpResponseBadRequest("Select a valid listing action.")
        Resource.objects.filter(pk=pk).update(moderation_hidden=action == "hide")
        messages.success(request, "Listing hidden." if action == "hide" else "Moderation hold removed.")
        return redirect(request.get_full_path())
    return render(request, "sharing/moderation_detail.html", {
        "section": "listings", "record": resource, "can_edit": can_edit,
    })
