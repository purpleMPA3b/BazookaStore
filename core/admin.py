from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin
from .models import Organization, City, Store, Membership, Product, StoreStock, IntegrationEvent


class LocalAdminSite(admin.AdminSite):
    site_header = "Bazooka Store / учебная админ-панель"
    site_title = "Bazooka Local"
    index_title = "Только синтетические данные"

    def has_permission(self, request):
        return request.user.is_active and request.user.is_staff and request.user.is_superuser


local_admin = LocalAdminSite(name="local_admin")


@admin.register(Product, site=local_admin)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("source_name", "organization", "classification", "is_public")
    list_filter = ("classification", "is_public", "organization")
    search_fields = ("source_name", "display_name", "external_id")
    readonly_fields = ("classification", "is_public", "external_id", "source_name")

    def has_add_permission(self, request):
        return False


@admin.register(StoreStock, site=local_admin)
class StockAdmin(admin.ModelAdmin):
    list_display = ("product", "store", "quantity", "price", "last_sync")
    list_filter = ("store",)
    search_fields = ("product__source_name", "product__external_id")
    readonly_fields = ("store", "product", "quantity", "price", "last_sync")

    def has_add_permission(self, request):
        return False


@admin.register(IntegrationEvent, site=local_admin)
class EventAdmin(admin.ModelAdmin):
    list_display = ("kind", "organization", "created_at")
    readonly_fields = ("organization", "kind", "created_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


local_admin.register(get_user_model(), UserAdmin)
local_admin.register(Organization)
local_admin.register(City)
local_admin.register(Store)
local_admin.register(Membership)
