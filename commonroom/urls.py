from django.contrib import admin
from django.contrib.auth import views as auth
from django.urls import path

from sharing import moderation, moderation_tools, views

urlpatterns = [
    path("", views.catalog, name="catalog"),
    path("leaderboard/", views.leaderboard, name="leaderboard"),
    path("resources/new/", views.edit_resource, name="resource_new"),
    path("resources/<int:pk>/", views.resource_detail, name="resource_detail"),
    path("resources/<int:pk>/edit/", views.edit_resource, name="resource_edit"),
    path("resources/<int:pk>/photo/", views.listing_photo, name="listing_photo"),
    path("resources/<int:pk>/request/", views.request_resource, name="resource_request"),
    path("resources/<int:pk>/report/", moderation.submit_report, name="submit_report"),
    path("moderation/", moderation.dashboard, name="moderation"),
    path("moderation/points/", moderation_tools.points, name="moderation_points"),
    path("moderation/points/new/", moderation_tools.point_form, name="moderation_point_new"),
    path("moderation/points/<int:pk>/", moderation_tools.point_form, name="moderation_point"),
    path("moderation/members/", moderation_tools.members, name="moderation_members"),
    path("moderation/members/<int:pk>/", moderation_tools.member, name="moderation_member"),
    path("moderation/listings/", moderation_tools.listings, name="moderation_listings"),
    path("moderation/listings/<int:pk>/", moderation_tools.listing, name="moderation_listing"),
    path("moderation/reports/<int:pk>/<slug:action>/", moderation.review_report, name="review_report"),
    path("activity/", views.activity, name="activity"),
    path("exchanges/<int:pk>/", views.exchange_detail, name="exchange_detail"),
    path("exchanges/<int:pk>/condition-photo/", views.handoff_photo, name="handoff_photo"),
    path("exchanges/<int:pk>/<slug:action>/", views.exchange_action, name="exchange_action"),
    path("accounts/signup/", views.signup, name="signup"),
    path("accounts/profile/", views.profile_settings, name="profile_settings"),
    path("accounts/password/", auth.PasswordChangeView.as_view(
        template_name="registration/password_change.html", success_url="/accounts/profile/"
    ), name="password_change"),
    path("accounts/login/", auth.LoginView.as_view(), name="login"),
    path("accounts/logout/", auth.LogoutView.as_view(), name="logout"),
    path("admin/", admin.site.urls),
]
