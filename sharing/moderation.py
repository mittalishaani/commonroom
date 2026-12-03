from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .accounts import community_member_required
from .forms import ListingReportForm
from .models import ListingReport, Resource
from .views import resource_detail

Status = ListingReport.Status
REVIEW_ACTIONS = {"review": Status.REVIEWED, "dismiss": Status.DISMISSED, "hide": Status.HIDDEN}


@community_member_required
@require_POST
def submit_report(request, pk):
    form = ListingReportForm(request.POST)
    with transaction.atomic():
        resource = get_object_or_404(Resource.objects.public().exclude(owner=request.user), pk=pk)
        if form.is_valid():
            report = form.save(commit=False)
            _, created = ListingReport.objects.get_or_create(
                resource=resource, reporter=request.user, target=report.target, status=Status.OPEN,
                defaults={"details": report.details},
            )
            if created:
                messages.success(request, "Your report was sent privately to the moderation team.")
            else:
                messages.info(request, "You already have an open report about this issue.")
            return redirect(reverse("resource_detail", args=[pk]) + "#listing-help")
    return resource_detail(request, pk, report_form=form)


@never_cache
def dashboard(request):
    if not request.user.is_active or not request.user.is_staff:
        raise Http404
    can_view_reports = request.user.has_perm("sharing.view_listingreport")
    closed = request.GET.get("status") == "closed"
    page = None
    open_count = 0
    if can_view_reports:
        reports = ListingReport.objects.select_related("resource__owner", "reporter", "reviewed_by")
        open_reports = reports.filter(status=Status.OPEN)
        open_count = open_reports.count()
        queue = reports.exclude(status=Status.OPEN) if closed else open_reports
        page = Paginator(queue, 20).get_page(request.GET.get("page"))
    return render(request, "sharing/moderation.html", {
        "can_view_reports": can_view_reports, "closed": closed, "page": page, "open_count": open_count,
    })


@require_POST
@transaction.atomic
def review_report(request, pk, action):
    user = request.user
    if not user.is_active or not user.is_staff or not user.has_perms((
        "sharing.view_listingreport", "sharing.change_listingreport",
    )):
        raise Http404
    if action not in REVIEW_ACTIONS or (action == "hide" and not user.has_perm("sharing.change_resource")):
        raise Http404
    report = get_object_or_404(ListingReport.objects.select_related("resource"), pk=pk)
    if action == "hide" and report.target != ListingReport.Target.LISTING:
        raise Http404
    if report.status != Status.OPEN:
        messages.info(request, "This report has already been closed.")
        return redirect("moderation")
    if action == "hide":
        Resource.objects.filter(pk=report.resource_id).update(moderation_hidden=True)
    report.status = REVIEW_ACTIONS[action]
    report.reviewed_at = timezone.now()
    report.reviewed_by = user
    report.save(update_fields=["status", "reviewed_at", "reviewed_by"])
    messages.success(request, f"Report closed · {report.get_status_display()}.")
    return redirect("moderation")
