from urllib.parse import urlsplit

from django.urls import NoReverseMatch, Resolver404, resolve, reverse


LABELS = {
    "catalog": "Back to resources",
    "activity": "Back to activity",
    "resource_detail": "Back to listing",
    "login": "Back to sign in",
    "profile_settings": "Back to profile",
    "moderation": "Back to moderation",
    "moderation_points": "Back to meeting points",
    "moderation_members": "Back to accounts",
    "moderation_listings": "Back to listings",
    "moderation_listing": "Back to listing moderation",
}

PAGE_PARENTS = {
    "signup": "login",
    "password_change": "profile_settings",
    "moderation_points": "moderation",
    "moderation_members": "moderation",
    "moderation_listings": "moderation",
    "moderation_point": "moderation_points",
    "moderation_point_new": "moderation_points",
    "moderation_member": "moderation_members",
    "moderation_listing": "moderation_listings",
}
CONTEXTUAL_PARENTS = {
    "resource_detail": {"catalog", "activity", "moderation", "moderation_listing"},
    "submit_report": {"catalog", "activity"},
    "resource_edit": {"resource_detail"},
    "resource_request": {"resource_detail"},
    "exchange_detail": {"resource_detail", "activity"},
    "moderation_point": {"moderation_points"},
    "moderation_point_new": {"moderation_points"},
    "moderation_member": {"moderation_members", "moderation", "moderation_listing"},
    "moderation_listing": {"moderation_listings", "moderation"},
}


def resolve_local_url(candidate):
    if not candidate.startswith("/") or candidate.startswith("//") or len(candidate) > 2048:
        return None
    if "\\" in candidate or any(ord(character) < 32 or ord(character) == 127 for character in candidate):
        return None
    try:
        location = urlsplit(candidate)
        if not location.netloc and not location.scheme:
            return resolve(location.path)
    except (Resolver404, ValueError):
        return None


def contextual_parent(request, name, pk):
    allowed = CONTEXTUAL_PARENTS.get(name)
    if not allowed:
        return None
    candidate = request.GET.get("return_to", "")
    target = resolve_local_url(candidate)
    if target is None or target.view_name not in allowed:
        return None
    if name in {"resource_edit", "resource_request"} and target.kwargs.get("pk") != pk:
        return None
    if target.view_name == "activity" and request.user.is_staff:
        return None
    if target.view_name.startswith("moderation") and not (request.user.is_active and request.user.is_staff):
        return None
    label = "Back to reports" if target.view_name == "moderation" else LABELS[target.view_name]
    return {"url": candidate, "label": label}


def admin_parent(match):
    name = match.url_name or ""
    if name in ("index", "login", "logout"):
        return {"url": reverse("catalog"), "label": "Back to Commonroom"}
    model_name, _, action = name.rpartition("_")
    parent = None
    if name == "auth_user_password_change":
        parent = ("admin:auth_user_change", (match.kwargs["id"],))
    elif action in {"history", "delete"} and "object_id" in match.kwargs:
        parent = (f"admin:{model_name}_change", (match.kwargs["object_id"],))
    elif action in {"add", "change"}:
        parent = (f"admin:{model_name}_changelist", ())
    if parent:
        try:
            return {"url": reverse(parent[0], args=parent[1]), "label": "Back"}
        except NoReverseMatch:
            pass
    return {"url": reverse("admin:index"), "label": "Back to developer admin"}


def back_link_for(request, *, exchange_owner=False):
    match = request.resolver_match
    if match is None:
        return None
    if match.namespace == "admin":
        return admin_parent(match)
    name = match.view_name
    pk = match.kwargs.get("pk")
    parent = contextual_parent(request, name, pk)
    if parent:
        return parent
    if name in {"resource_edit", "resource_request"}:
        return {"url": reverse("resource_detail", args=[pk]), "label": LABELS["resource_detail"]}
    if name == "exchange_detail":
        url = reverse("activity") + ("?tab=received" if exchange_owner else "?tab=sent")
        return {"url": url, "label": LABELS["activity"]}
    if name == "login":
        next_url = request.GET.get("next", "")
        destination = resolve_local_url(next_url)
        if destination and destination.view_name in {"resource_detail", "resource_request"}:
            url = next_url if destination.view_name == "resource_detail" else reverse(
                "resource_detail", args=[destination.kwargs["pk"]],
            )
            return {"url": url, "label": LABELS["resource_detail"]}
    if name == "catalog":
        return None
    target = PAGE_PARENTS.get(name, "catalog")
    url = reverse(target)
    if name in {"resource_detail", "submit_report"}:
        url += "#browse"
    return {"url": url, "label": LABELS[target]}


def back_navigation(request):
    return {"back_link": back_link_for(request)}
