from datetime import timedelta
from io import BytesIO, StringIO
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import CommandError, call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from .models import Exchange, ListingReport, PickupPoint, Profile, Resource


class SharingWorkflowTests(TestCase):
    def setUp(self):
        self.owner = self.member("lender", "Maya Private")
        self.borrower = self.member("borrower", "Ravi Private")
        self.visitor = self.member("visitor", "Sam Private")
        self.pickup = PickupPoint.objects.create(name="Library", location="Main entrance")
        self.dropoff = PickupPoint.objects.create(name="Market", location="Information desk")
        self.lender_client = Client()
        self.lender_client.force_login(self.owner)
        self.borrower_client = Client()
        self.borrower_client.force_login(self.borrower)

    def member(self, username, full_name):
        user = get_user_model().objects.create_user(username=username)
        Profile.objects.create(user=user, full_name=full_name, neighborhood="Private neighborhood")
        return user

    def listing_data(self, kind, **changes):
        return {
            "kind": kind, "title": "Community kit", "description": "A good kit.",
            "location": "West District", "quantity": 1, "max_days": 7, "listed": "on",
            "pickup_points": [self.pickup.pk, self.dropoff.pk], "handoff_instructions": "Member-only handoff note.",
            **changes,
        }

    def post_listing(self, kind, **changes):
        return self.lender_client.post(reverse("resource_new"), self.listing_data(kind, **changes))

    def make_listing(self, kind, **changes):
        response = self.post_listing(kind, **changes)
        self.assertEqual(response.status_code, 302, response.context and response.context["form"].errors)
        return Resource.objects.get(title=changes.get("title", "Community kit"))

    def photo(self, color):
        buffer = BytesIO()
        Image.new("RGB", (60, 50), color).save(buffer, format="PNG")
        return SimpleUploadedFile("condition.png", buffer.getvalue(), content_type="image/png")

    def action(self, client, exchange, action, **data):
        return client.post(reverse("exchange_action", args=[exchange.pk, action]), data, follow=True)

    def test_listing_photo_upload_replace_and_remove(self):
        invalid = self.post_listing("exhaustible", listing_photo=SimpleUploadedFile("fake.png", b"invalid"))
        self.assertIn("listing_photo", invalid.context["form"].errors)
        resource = self.make_listing("exhaustible", listing_photo=self.photo("red"))
        photo_url = reverse("listing_photo", args=[resource.pk])
        edit_url = reverse("resource_edit", args=[resource.pk])
        detail_url = reverse("resource_detail", args=[resource.pk])
        original = self.client.get(photo_url)
        self.assertEqual(original["Content-Type"], "image/jpeg")
        self.assertContains(self.client.get(reverse("catalog")), photo_url)
        self.assertContains(self.client.get(detail_url), photo_url)
        self.assertContains(self.lender_client.get(edit_url), "Current listing photo")
        self.assertEqual(self.borrower_client.post(edit_url, self.listing_data("exhaustible")).status_code, 404)
        self.assertEqual(self.lender_client.post(edit_url, self.listing_data("exhaustible")).status_code, 302)
        self.assertEqual(self.client.get(photo_url).content, original.content)
        updated = self.listing_data("exhaustible", listing_photo=self.photo("blue"), listed="")
        self.assertEqual(self.lender_client.post(edit_url, updated).status_code, 302)
        self.assertEqual(self.client.get(photo_url).status_code, 404)
        private_photo = self.lender_client.get(photo_url)
        self.assertEqual(private_photo.status_code, 200)
        self.assertNotEqual(private_photo.content, original.content)
        remove = self.listing_data("exhaustible", remove_photo="on")
        self.assertEqual(self.lender_client.post(edit_url, remove).status_code, 302)
        self.assertEqual(self.client.get(photo_url).status_code, 404)
        self.assertNotContains(self.client.get(detail_url), photo_url)

    def test_reports_are_private_and_hidden_listings_cannot_be_relisted_by_owner(self):
        resource = self.make_listing("exhaustible", listing_photo=self.photo("red"))
        detail_url = reverse("resource_detail", args=[resource.pk])
        report_url = reverse("submit_report", args=[resource.pk])
        dashboard = reverse("moderation")
        self.assertContains(self.client.get(detail_url), "Sign in to report")
        self.assertEqual(self.client.get(dashboard).status_code, 404)
        self.assertNotContains(self.borrower_client.get(detail_url), 'href="/moderation/"')
        self.assertEqual(self.borrower_client.get(dashboard).status_code, 404)
        self.assertEqual(self.lender_client.post(report_url, {"target": "owner", "details": "self"}).status_code, 404)
        invalid = self.borrower_client.post(report_url, {"target": "listing", "details": "   "})
        self.assertIn("details", invalid.context["report_form"].errors)
        details = "Private details for staff only."
        payload = {"target": "listing", "details": details}
        self.assertContains(self.borrower_client.post(report_url, payload, follow=True), "sent privately")
        self.assertContains(self.borrower_client.post(report_url, payload, follow=True), "already have an open report")
        report = ListingReport.objects.get()
        hide_url = reverse("review_report", args=[report.pk, "hide"])
        self.assertEqual(self.borrower_client.post(hide_url).status_code, 404)
        self.assertNotContains(self.lender_client.get(detail_url), details)

        self.visitor.is_staff = True
        self.visitor.save(update_fields=["is_staff"])
        self.client.force_login(self.visitor)
        self.assertNotContains(self.client.get(dashboard), details)
        self.visitor.user_permissions.add(Permission.objects.get(codename="view_listingreport"))
        self.assertContains(self.client.get(dashboard), details)
        self.assertEqual(self.client.post(hide_url).status_code, 404)

        admin = get_user_model().objects.create_superuser("moderator", password="local-test-password")
        self.client.force_login(admin)
        response = self.client.get(dashboard)
        for label in ("Manage points", "Manage accounts", "Manage listings", "Hide listing and close report"):
            self.assertContains(response, label)
        self.assertEqual(self.client.post(hide_url).status_code, 302)
        report.refresh_from_db()
        self.assertEqual(report.status, ListingReport.Status.HIDDEN)
        self.assertEqual(report.reviewed_by, admin)
        self.assertContains(self.client.get(dashboard, {"status": "closed"}), details)
        self.assertEqual(self.client.get(detail_url).status_code, 200)
        self.assertEqual(self.borrower_client.get(detail_url).status_code, 404)
        self.assertEqual(self.borrower_client.get(reverse("listing_photo", args=[resource.pk])).status_code, 404)
        self.assertEqual(self.borrower_client.get(reverse("resource_request", args=[resource.pk])).status_code, 404)
        self.lender_client.post(reverse("resource_edit", args=[resource.pk]), self.listing_data("exhaustible"))
        self.assertEqual(self.borrower_client.get(detail_url).status_code, 404)

    def test_owner_report_and_account_deactivation(self):
        resource = self.make_listing("exhaustible")
        self.borrower_client.post(reverse("submit_report", args=[resource.pk]), {
            "target": "owner", "details": "Conduct during handoff.",
        })
        report = ListingReport.objects.get()
        self.assertEqual(report.target, ListingReport.Target.OWNER)
        admin = get_user_model().objects.create_superuser("moderator", password="local-test-password")
        self.client.force_login(admin)
        self.assertEqual(self.client.post(reverse("review_report", args=[report.pk, "dismiss"])).status_code, 302)
        report.refresh_from_db()
        self.assertEqual(report.status, ListingReport.Status.DISMISSED)
        self.owner.is_active = False
        self.owner.save(update_fields=["is_active"])
        self.assertNotContains(self.borrower_client.get(reverse("catalog")), resource.title)
        self.assertEqual(self.borrower_client.get(reverse("resource_detail", args=[resource.pk])).status_code, 404)

    def test_back_navigation_preserves_moderation_and_catalog_context(self):
        resource = self.make_listing("exhaustible")
        catalog = reverse("catalog") + "?kind=exhaustible&q=kit#browse"
        listing = reverse("resource_detail", args=[resource.pk])
        self.assertEqual(self.client.get(listing, {"return_to": catalog}).context["back_link"]["url"], catalog)
        for unsafe in ("//example.com/", "https://example.com/", "/\\example.com/", reverse("login")):
            response = self.client.get(listing, {"return_to": unsafe})
            self.assertEqual(response.context["back_link"]["url"], reverse("catalog") + "#browse")
        edit = reverse("resource_edit", args=[resource.pk])
        self.assertEqual(
            self.lender_client.get(edit, {"return_to": reverse("resource_detail", args=[resource.pk + 1])})
            .context["back_link"]["url"], listing,
        )
        self.assertEqual(self.client.get(reverse("signup")).context["back_link"]["url"], reverse("login"))
        self.assertEqual(
            self.client.get(reverse("login"), {"next": listing + "#listing-help"}).context["back_link"]["url"],
            listing + "#listing-help",
        )
        self.assertEqual(
            self.lender_client.get(reverse("password_change")).context["back_link"]["url"],
            reverse("profile_settings"),
        )

        admin = get_user_model().objects.create_superuser("moderator", password="local-test-password")
        self.client.force_login(admin)
        dashboard = reverse("moderation")
        self.assertEqual(self.client.get(dashboard).context["back_link"]["url"], reverse("catalog"))
        points = reverse("moderation_points")
        self.assertEqual(self.client.get(points).context["back_link"]["url"], dashboard)
        point = reverse("moderation_point", args=[self.pickup.pk])
        filtered = points + "?q=library&status=active"
        self.assertEqual(self.client.get(point, {"return_to": filtered}).context["back_link"]["url"], filtered)
        response = self.client.post(point + "?" + urlencode({"return_to": filtered}), {
            "name": self.pickup.name, "location": self.pickup.location, "active": "on",
        })
        self.assertEqual(response["Location"], filtered)
        report_queue = dashboard + "?status=closed&page=2#reports-heading"
        owner = reverse("moderation_member", args=[self.owner.pk])
        self.assertEqual(self.client.get(owner, {"return_to": report_queue}).context["back_link"], {
            "url": report_queue, "label": "Back to reports",
        })

    def test_activity_filters_sent_and_incoming_requests(self):
        now = timezone.now()
        for title, status, due in (
            ("Pending kit", Exchange.Status.PENDING, None),
            ("Completed kit", Exchange.Status.COMPLETED, None),
            ("Cancelled kit", Exchange.Status.CANCELLED, None),
            ("Overdue kit", Exchange.Status.ACTIVE, now - timedelta(days=1)),
            ("Current kit", Exchange.Status.ACTIVE, now + timedelta(days=1)),
        ):
            resource = self.make_listing("reusable", title=title, care_instructions="Keep dry.",
                                         return_instructions="Return in the case.")
            Exchange.objects.create(
                resource=resource, requester=self.borrower, quantity=1, days=2, status=status, due_at=due,
            )
        url = reverse("activity")
        for client, tab in ((self.borrower_client, "sent"), (self.lender_client, "received")):
            for status, title in (
                ("pending", "Pending kit"), ("completed", "Completed kit"),
                ("cancelled", "Cancelled kit"), ("overdue", "Overdue kit"),
            ):
                response = client.get(url, {"tab": tab, "status": status})
                self.assertEqual([row.resource.title for row in response.context["exchanges"]], [title])
                self.assertEqual(response.context["received_count"], int(tab == "received"))
            self.assertContains(client.get(url, {"tab": tab, "status": "declined"}), "No requests match this status")
        self.assertEqual(self.borrower_client.get(url, {"status": "listed"}).context["exchanges"].count(), 5)
        self.assertEqual(self.borrower_client.get(url, {"tab": "received", "status": "pending"})
                         .context["exchanges"].count(), 0)

    def test_activity_filters_listed_and_unlisted_resources(self):
        self.make_listing("exhaustible", title="Listed kit")
        self.make_listing("exhaustible", title="Unlisted kit", listed="")
        hidden = self.make_listing("exhaustible", title="Moderated kit")
        hidden.moderation_hidden = True
        hidden.save(update_fields=["moderation_hidden"])
        url = reverse("activity")
        for status, titles in (
            ("listed", {"Listed kit"}),
            ("unlisted", {"Unlisted kit", "Moderated kit"}),
            ("pending", {"Listed kit", "Unlisted kit", "Moderated kit"}),
        ):
            response = self.lender_client.get(url, {"tab": "listings", "status": status})
            self.assertEqual({row.title for row in response.context["listings"]}, titles)
        self.assertContains(self.borrower_client.get(url, {"tab": "listings", "status": "listed"}),
                            "No listings match this status")

    def test_moderators_cannot_use_member_features_or_receive_requests(self):
        public = self.make_listing("exhaustible", title="Public resource")
        former = self.make_listing("exhaustible", title="Moderator's former resource", listing_photo=self.photo("red"))
        moderator = self.member("moderator_only", "Community Moderator")
        former.owner = moderator
        former.save(update_fields=["owner"])
        call_command("grant_moderator", moderator.username, stdout=StringIO())
        self.client.force_login(moderator)

        home = self.client.get(reverse("catalog"))
        self.assertContains(home, '<header class="site-header">')
        self.assertContains(home, "Moderation")
        self.assertNotContains(home, "My activity")
        self.assertNotContains(home, "List a resource")
        self.assertContains(home, '<a class="resource-card"')
        self.assertNotContains(home, former.title)
        detail = self.client.get(reverse("resource_detail", args=[public.pk]))
        self.assertContains(detail, "Moderate listing")
        self.assertNotContains(detail, "Request resource")
        self.assertNotContains(detail, "Report a problem")

        legacy_exchange = Exchange.objects.create(resource=public, requester=moderator, quantity=1)
        urls = [
            reverse("activity"), reverse("resource_new"), reverse("resource_edit", args=[former.pk]),
            reverse("resource_request", args=[public.pk]), reverse("exchange_detail", args=[legacy_exchange.pk]),
            reverse("handoff_photo", args=[legacy_exchange.pk]),
        ]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 403, url)
        for url in (
            reverse("resource_new"), reverse("resource_request", args=[public.pk]),
            reverse("exchange_action", args=[legacy_exchange.pk, "cancel"]),
            reverse("submit_report", args=[public.pk]),
        ):
            self.assertEqual(self.client.post(url).status_code, 403, url)
        self.assertEqual(self.borrower_client.get(reverse("resource_detail", args=[former.pk])).status_code, 404)
        self.assertEqual(self.borrower_client.get(reverse("listing_photo", args=[former.pk])).status_code, 404)
        self.assertEqual(self.borrower_client.post(reverse("resource_request", args=[former.pk])).status_code, 404)
        self.action(self.lender_client, legacy_exchange, "approve")
        legacy_exchange.refresh_from_db()
        self.assertEqual(legacy_exchange.status, Exchange.Status.PENDING)

    def test_moderation_role_requires_open_exchanges_to_be_closed(self):
        resource = self.make_listing("exhaustible")
        Exchange.objects.create(resource=resource, requester=self.borrower, quantity=1)
        for member in (self.owner, self.borrower):
            with self.assertRaisesMessage(CommandError, "Close this member's open exchanges"):
                call_command("grant_moderator", member.username)
            member.refresh_from_db()
            self.assertFalse(member.is_staff)

    @override_settings(COMMONROOM_DEVELOPER_USERNAME="developer")
    def test_native_moderation_and_developer_only_admin(self):
        users = get_user_model().objects
        password = "local-test-password"
        reserved = self.client.post(reverse("signup"), {"username": "Developer"})
        self.assertIn("That username is unavailable.", reserved.context["form"].errors["username"])
        moderator = users.create_superuser("moderator", password=password)
        developer = users.create_superuser("developer", password=password)
        admin_url = reverse("admin:index")
        admin_login_url = reverse("admin:login")
        self.client.force_login(moderator)
        self.assertEqual(self.client.get(admin_url).status_code, 302)
        self.client.logout()
        self.assertEqual(self.client.post(admin_login_url, {
            "username": "moderator", "password": password, "next": admin_url,
        }).status_code, 200)
        self.assertEqual(self.client.get(admin_url).status_code, 302)
        self.assertEqual(self.client.post(admin_login_url, {
            "username": "developer", "password": password, "next": admin_url,
        }).status_code, 302)
        self.assertContains(self.client.get(admin_url), "Commonroom developer admin")
        self.assertContains(self.client.get(admin_url), "Back to Commonroom")
        detail = self.client.get(reverse("admin:sharing_pickuppoint_change", args=[self.pickup.pk]))
        self.assertEqual(detail.context["back_link"]["url"], reverse("admin:sharing_pickuppoint_changelist"))

        call_command("grant_moderator", moderator.username, verbosity=0)
        moderator.refresh_from_db()
        self.assertFalse(moderator.is_superuser)
        self.client.force_login(moderator)
        self.assertEqual(self.client.get(admin_url).status_code, 302)
        dashboard = self.client.get(reverse("moderation"))
        self.assertNotContains(dashboard, 'href="/admin/')
        for name in ("moderation_points", "moderation_members", "moderation_listings"):
            self.assertContains(dashboard, reverse(name))
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)
            self.assertEqual(self.borrower_client.get(reverse(name)).status_code, 404)

        payload = {"name": "Transit Center", "location": "Information desk", "active": "on"}
        self.assertEqual(self.client.post(reverse("moderation_point_new"), payload).status_code, 302)
        point = PickupPoint.objects.get(name="Transit Center")
        point_url = reverse("moderation_point", args=[point.pk])
        self.assertEqual(self.client.get(point_url).status_code, 200)
        self.assertEqual(self.client.post(point_url, {**payload, "active": ""}).status_code, 302)
        point.refresh_from_db()
        self.assertFalse(point.active)

        resource = self.make_listing("exhaustible")
        listing_url = reverse("moderation_listing", args=[resource.pk])
        detail_url = reverse("resource_detail", args=[resource.pk])
        self.assertEqual(self.client.get(listing_url).status_code, 200)
        self.assertEqual(self.client.post(listing_url, {"action": "hide"}).status_code, 302)
        self.assertEqual(self.borrower_client.get(detail_url).status_code, 404)
        self.assertEqual(self.client.post(listing_url, {"action": "restore"}).status_code, 302)
        self.assertEqual(self.borrower_client.get(detail_url).status_code, 200)

        account_url = reverse("moderation_member", args=[self.owner.pk])
        self.assertEqual(self.client.get(account_url).status_code, 200)
        self.assertEqual(self.client.post(account_url, {"action": "suspend"}).status_code, 302)
        self.assertEqual(self.borrower_client.get(detail_url).status_code, 404)
        self.assertEqual(self.client.post(account_url, {"action": "reactivate"}).status_code, 302)
        self.assertEqual(self.borrower_client.get(detail_url).status_code, 200)
        self.assertEqual(self.client.post(reverse("moderation_member", args=[developer.pk]), {
            "action": "suspend",
        }).status_code, 404)

    def test_reusable_requires_instructions_points_and_reviewed_photo(self):
        response = self.post_listing("reusable", pickup_points=[])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            set(response.context["form"].errors), {"care_instructions", "return_instructions", "pickup_points"}
        )
        resource = self.make_listing("reusable", care_instructions="Keep dry.", return_instructions="Return the case.")
        form_url = reverse("resource_request", args=[resource.pk])
        options = {"quantity": 1, "days": 3, "pickup_point": self.pickup.pk, "return_point": self.dropoff.pk}
        other_point = PickupPoint.objects.create(name="Station", location="West entrance")
        response = self.borrower_client.post(form_url, {**options, "pickup_point": other_point.pk})
        self.assertIn("pickup_point", response.context["form"].errors)
        self.assertEqual(self.borrower_client.post(form_url, options).status_code, 302)
        exchange = Exchange.objects.get(resource=resource)
        detail_url = reverse("exchange_detail", args=[exchange.pk])
        response = self.borrower_client.get(detail_url)
        self.assertContains(response, "Library · Main entrance")
        self.assertContains(response, "Market · Information desk")
        self.assertNotContains(response, "Member-only handoff note.")
        self.action(self.lender_client, exchange, "approve")
        self.assertEqual(Resource.objects.get(pk=resource.pk).available, 0)
        self.dropoff.location = "Outside entrance"
        self.dropoff.save()
        self.assertContains(self.borrower_client.get(detail_url), "Market · Information desk")
        self.assertContains(self.borrower_client.get(detail_url), "Member-only handoff note.")
        self.assertContains(self.action(self.lender_client, exchange, "activate"), "This action is no longer available.")
        self.assertContains(self.action(self.lender_client, exchange, "photo", photo=SimpleUploadedFile(
            "fake.png", b"invalid-image", content_type="image/png",
        )), "Choose a valid")
        self.action(self.lender_client, exchange, "photo", photo=self.photo("red"))
        exchange.refresh_from_db()
        previous_digest = exchange.photo_digest
        self.action(self.lender_client, exchange, "photo", photo=self.photo("blue"))
        photo_url = reverse("handoff_photo", args=[exchange.pk])
        self.assertEqual(self.borrower_client.get(photo_url)["Content-Type"], "image/jpeg")
        self.client.force_login(self.visitor)
        self.assertEqual(self.client.get(photo_url).status_code, 404)
        self.assertEqual(self.client.get(detail_url).status_code, 404)
        self.assertContains(
            self.action(self.borrower_client, exchange, "verify", photo_digest=previous_digest), "The photo changed."
        )
        exchange.refresh_from_db()
        self.action(self.borrower_client, exchange, "verify", photo_digest=exchange.photo_digest)
        self.action(self.lender_client, exchange, "activate")
        exchange.refresh_from_db()
        self.assertEqual(exchange.status, Exchange.Status.ACTIVE)
        self.assertIsNotNone(exchange.due_at)
        self.assertContains(self.action(self.lender_client, exchange, "complete"), "Checked in")
        self.assertEqual(Resource.objects.get(pk=resource.pk).available, 1)
        self.action(self.borrower_client, exchange, "rate", score=5)
        self.action(self.lender_client, exchange, "rate", score=4)
        self.action(self.borrower_client, exchange, "rate", score=1)
        self.assertEqual(exchange.ratings.count(), 2)
        self.assertContains(self.client.get(reverse("resource_detail", args=[resource.pk])), "5.0")
        self.assertContains(self.client.get(reverse("leaderboard")), "Maya")
        self.assertNotContains(self.client.get(reverse("leaderboard")), "Maya Private")

    def test_consumable_reserves_before_collection_and_deducts_on_collection(self):
        resource = self.make_listing("exhaustible", quantity=3)
        url = reverse("resource_request", args=[resource.pk])
        payload = {"quantity": 2, "pickup_point": self.pickup.pk}
        self.borrower_client.post(url, payload)
        self.client.force_login(self.visitor)
        self.client.post(url, payload)
        first = Exchange.objects.get(requester=self.borrower)
        second = Exchange.objects.get(requester=self.visitor)
        self.action(self.lender_client, first, "approve")
        self.assertContains(self.action(self.lender_client, second, "approve"), "too few units")
        self.assertContains(self.action(self.lender_client, first, "activate"), "Collection confirmed")
        self.action(self.lender_client, first, "activate")
        resource.refresh_from_db()
        self.assertEqual(resource.quantity, 1)
        self.assertEqual(resource.available, 1)
        self.assertContains(self.client.get(reverse("catalog"), {"available": 1, "q": "Community"}), resource.title)

    def test_subscription_accepts_exact_terms_and_releases_access_slot(self):
        missing = self.post_listing("subscription")
        self.assertIn("fair_use_terms", missing.context["form"].errors)
        resource = self.make_listing("subscription", fair_use_terms="Use one personal guest seat.")
        url = reverse("resource_request", args=[resource.pk])
        signature = self.borrower_client.get(url).context["signature"]
        resource.fair_use_terms = "Use one authorized guest seat."
        resource.save()
        stale = self.borrower_client.post(url, {"quantity": 1, "days": 4, "accept_terms": "on", "terms_signature": signature})
        self.assertIn("terms_signature", stale.context["form"].errors)
        self.assertFalse(stale.context["form"]["accept_terms"].value())
        base = {"quantity": 1, "days": 4, "terms_signature": stale.context["signature"]}
        self.assertIn("accept_terms", self.borrower_client.post(url, base).context["form"].errors)
        self.assertEqual(self.borrower_client.post(url, {**base, "accept_terms": "on"}).status_code, 302)
        exchange = Exchange.objects.get(resource=resource)
        self.assertEqual(exchange.accepted_terms, resource.fair_use_terms)
        self.assertIsNotNone(exchange.accepted_at)
        self.action(self.lender_client, exchange, "approve")
        self.action(self.lender_client, exchange, "activate")
        self.assertContains(self.action(self.lender_client, exchange, "complete"), "Access ended")
        self.assertEqual(Resource.objects.get(pk=resource.pk).available, 1)

    def test_signup_and_private_profile(self):
        url = reverse("signup")
        payload = {
            "username": "newmember", "full_name": "Asha Secret", "neighborhood": "Private locality",
            "gender": "private", "password1": "Strong-example-K93!!", "password2": "Strong-example-K93!!",
        }
        response = self.client.post(url, payload, follow=True)
        self.assertContains(response, "Welcome to Commonroom.")
        self.assertNotContains(response, "Private locality")
        self.assertContains(self.client.get(reverse("profile_settings")), "Private locality")
        self.client.post(reverse("logout"))
        self.assertEqual(self.client.get(reverse("activity")).status_code, 302)
        self.assertEqual(self.client.post(reverse("login"), {
            "username": payload["username"], "password": payload["password1"],
        }).status_code, 302)

    def test_pending_request_cannot_be_approved_at_retired_point(self):
        resource = self.make_listing("exhaustible")
        self.borrower_client.post(reverse("resource_request", args=[resource.pk]), {
            "quantity": 1, "pickup_point": self.pickup.pk,
        })
        exchange = Exchange.objects.get(resource=resource)
        self.pickup.active = False
        self.pickup.save(update_fields=["active"])
        self.assertContains(self.action(self.lender_client, exchange, "approve"), "A meeting point changed.")
        exchange.refresh_from_db()
        self.assertEqual(exchange.status, Exchange.Status.PENDING)
