"""Server-side scoped authorization. Unknown capabilities fail closed."""
from django.db.models import F, Q
from .models import Membership, Store

VIEW_STORES = "can_view_stores"
VIEW_CATALOG = "can_view_catalog"
EDIT_CARDS = "can_edit_cards"
CAPABILITIES = {
    VIEW_STORES: (VIEW_STORES,),
    VIEW_CATALOG: (VIEW_STORES, VIEW_CATALOG),
    EDIT_CARDS: (VIEW_STORES, VIEW_CATALOG, EDIT_CARDS),
}


def accessible_stores(user, capability=VIEW_STORES):
    if capability not in CAPABILITIES or not user.is_authenticated or not user.is_active:
        return Store.objects.none()
    if user.is_superuser:
        return Store.objects.filter(active=True)
    filters = {f"role__{flag}": True for flag in CAPABILITIES[capability]}
    memberships = Membership.objects.filter(user=user, role__active=True, **filters)
    organizations = memberships.filter(store__isnull=True).values("organization_id")
    stores = memberships.filter(store__isnull=False,
                                store__organization_id=F("organization_id")).values("store_id")
    return Store.objects.filter(active=True).filter(Q(organization_id__in=organizations) | Q(pk__in=stores))
