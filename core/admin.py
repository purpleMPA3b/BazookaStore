from django.contrib import admin, messages
from django.contrib.admin.utils import unquote
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import reverse
from .forms import MembershipBatchForm
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin
from django.contrib.admin.models import LogEntry
from .models import Organization, City, Store, Membership, Product, StoreStock, IntegrationEvent, RoleProfile


class LocalAdminSite(admin.AdminSite):
    site_header = "Bazooka Store / учебная админ-панель"
    site_title = "Bazooka Local"
    index_title = "Управление магазинами, сотрудниками и правами · только синтетические данные"

    def has_permission(self, request):
        return request.user.is_active and request.user.is_staff and request.user.is_superuser


local_admin = LocalAdminSite(name="local_admin")


@admin.register(Product, site=local_admin)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("source_name", "organization", "classification", "is_public")
    list_filter = ("classification", "is_public", "organization")
    search_fields = ("source_name", "display_name", "external_id")
    readonly_fields = ("organization", "classification", "is_public", "external_id", "source_name")

    def has_add_permission(self, request):
        return False


@admin.register(StoreStock, site=local_admin)
class StockAdmin(admin.ModelAdmin):
    list_display = ("product", "store", "quantity", "price", "last_sync")
    list_filter = ("store",)
    search_fields = ("product__source_name", "product__external_id")
    readonly_fields = ("store", "product", "last_sync")  # Manual values only in local_demo; not a new source sync.

    def has_add_permission(self, request):
        return False


@admin.register(IntegrationEvent, site=local_admin)
class EventAdmin(admin.ModelAdmin):
    list_display = ("kind", "organization", "created_at")
    readonly_fields = ("organization", "kind", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False  # Event contents are historical; technical admin can delete operational events.


# Only the technical administrator (superuser) may manage roles and grants.
# Normal employee accounts never receive Django's global admin privileges here.
@admin.register(RoleProfile, site=local_admin)
class RoleProfileAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "active", "can_view_stores", "can_view_catalog", "can_edit_cards")
    list_filter = ("active", "can_view_stores", "can_view_catalog", "can_edit_cards")
    search_fields = ("name", "code")
    ordering = ("name",)

    def get_readonly_fields(self, request, obj=None):
        return ("code",) if obj else ()

    # Referenced roles are protected by Membership.role (PROTECT).


class EmployeeAdmin(UserAdmin):
    list_display = ("username", "first_name", "last_name", "is_active")
    list_filter = ("is_active",)
    fieldsets = (
        (None, {"fields": ("username", "password")}),
        ("Сотрудник", {"fields": ("first_name", "last_name", "email", "is_active")}),
        ("Служебные даты", {"fields": ("last_login", "date_joined")}),
    )
    readonly_fields = ("last_login", "date_joined")
    filter_horizontal = ()

    def get_queryset(self, request):
        return super().get_queryset(request).filter(is_superuser=False)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and (obj.is_superuser or obj.pk == request.user.pk
                                or LogEntry.objects.filter(user=obj).exists()):
            return False  # Preserve audit actors; deactivate these employees instead.
        return super().has_delete_permission(request, obj)

    def save_model(self, request, obj, form, change):
        # Platform admins are provisioned separately, never through employee UI.
        obj.is_staff = False
        obj.is_superuser = False
        super().save_model(request, obj, form, change)


class MembershipAdmin(admin.ModelAdmin):
    list_display = ("user", "role", "organization", "store")
    list_filter = ("organization", "store", "role")
    search_fields = ("user__username", "role__name", "store__name")

    def add_view(self, request, form_url="", extra_context=None):
        if not self.has_add_permission(request):
            raise PermissionDenied
        return self._batch_view(request, extra_context=extra_context)

    def change_view(self, request, object_id, form_url="", extra_context=None):
        obj = self.get_object(request, unquote(object_id))
        if obj is None:
            raise Http404
        if not self.has_change_permission(request, obj):
            raise PermissionDenied
        return self._batch_view(request, obj=obj, extra_context=extra_context)

    def _batch_view(self, request, obj=None, extra_context=None):
        # Editing expands/replaces only the opened grant, never unrelated grants.
        initial = {}
        if obj is not None:
            initial = {"user": obj.user_id, "role": obj.role_id,
                       "organizations": [obj.organization_id],
                       "scope": "stores" if obj.store_id else "organizations",
                       "stores": [obj.store_id] if obj.store_id else []}
        form = MembershipBatchForm(request.POST if request.method == "POST" else None, initial=initial)
        if request.method == "POST" and form.is_valid():
            user = form.cleaned_data["user"]
            role = form.cleaned_data["role"]
            targets = form.grant_keys()
            with transaction.atomic():
                if obj is not None:
                    obj = Membership.objects.select_for_update().filter(pk=obj.pk).first()
                    if obj is None:
                        raise Http404("Назначение уже удалено.")
                original_key = (obj.user_id, obj.role_id, obj.organization_id, obj.store_id) if obj else None
                desired_keys = {(user.pk, role.pk, org_id, store_id) for org_id, store_id in targets}
                if (obj is None or desired_keys - {original_key}) and not self.has_add_permission(request):
                    raise PermissionDenied
                if obj is not None and original_key not in desired_keys and not self.has_delete_permission(request, obj):
                    raise PermissionDenied
                created = 0
                for org_id, store_id in targets:
                    grant, was_created = Membership.objects.get_or_create(
                        user=user, role=role, organization_id=org_id, store_id=store_id)
                    if was_created:
                        self.log_addition(request, grant, "Массовое назначение доступа через интерфейс")
                        created += 1
                if obj is not None and original_key not in desired_keys:
                    self.log_deletions(request, Membership.objects.filter(pk=obj.pk))
                    obj.delete()
            self.message_user(request, f"Создано назначений: {created}. Уже существующие не дублируются.", messages.SUCCESS)
            return redirect(reverse(f"{self.admin_site.name}:core_membership_changelist"))
        request.current_app = self.admin_site.name
        context = {
            **self.admin_site.each_context(request),
            "title": "Изменить назначение доступа" if obj else "Добавить назначения доступа",
            "opts": self.model._meta, "form": form, "original": obj,
            "has_delete_permission": bool(obj and self.has_delete_permission(request, obj)),
            "list_url": reverse(f"{self.admin_site.name}:core_membership_changelist"),
            "delete_url": reverse(f"{self.admin_site.name}:core_membership_delete", args=[obj.pk]) if obj else "",
            **(extra_context or {}),
        }
        return TemplateResponse(request, "admin/core/membership/batch_form.html", context)


class StoreAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "city", "external_id", "active")
    list_filter = ("organization", "city", "active")
    search_fields = ("name", "external_id")

    def get_readonly_fields(self, request, obj=None):
        # Reassignment across tenants needs a dedicated, audited migration.
        return ("organization", "external_id") if obj else ()


class OrganizationAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    search_fields = ("name", "slug")

    def get_readonly_fields(self, request, obj=None):
        # The local public catalog is bound to this synthetic slug.
        return ("slug",) if obj and obj.slug == "demo-organization" else ()


@admin.register(LogEntry, site=local_admin)
class AccessLogAdmin(admin.ModelAdmin):
    list_display = ("action_time", "user", "content_type", "object_repr", "action_flag")
    list_filter = ("action_flag", "content_type")
    search_fields = ("user__username", "object_repr")
    readonly_fields = ("action_time", "user", "content_type", "object_id", "object_repr", "action_flag", "change_message")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


local_admin.register(get_user_model(), EmployeeAdmin)
local_admin.register(Organization, OrganizationAdmin)
local_admin.register(City)
local_admin.register(Store, StoreAdmin)
local_admin.register(Membership, MembershipAdmin)
