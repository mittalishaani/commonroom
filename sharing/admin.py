from django.contrib import admin

from .models import Exchange, PickupPoint, Profile, Resource


@admin.register(Resource)
class ResourceAdmin(admin.ModelAdmin):
    list_display = ("title", "kind", "owner", "quantity", "listed", "moderation_hidden")
    list_filter = ("kind", "listed", "moderation_hidden")
    search_fields = ("title", "owner__username")
    readonly_fields = ("owner", "kind", "quantity", "max_days", "care_instructions", "return_instructions", "fair_use_terms")

    def has_add_permission(self, request):
        return False


@admin.register(Exchange)
class ExchangeAdmin(admin.ModelAdmin):
    list_display = ("resource", "requester", "status", "quantity", "created_at")
    list_filter = ("status",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.register(Profile)


@admin.register(PickupPoint)
class PickupPointAdmin(admin.ModelAdmin):
    list_display = ("name", "location", "active")
    list_filter = ("active",)
    search_fields = ("name", "location")
