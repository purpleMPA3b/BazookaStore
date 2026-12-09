"""Authorization queries must scope both organization and store on the server."""
from django.db.models import F, Q
from .models import Membership, Store, ORG_ROLES, STORE_ROLES


def accessible_stores(user):
    if not user.is_authenticated or not user.is_active:
        return Store.objects.none()
    if user.is_superuser:
        return Store.objects.filter(active=True)
    memberships = Membership.objects.filter(user=user)
    organizations = memberships.filter(role__in=ORG_ROLES, store__isnull=True).values("organization_id")
    stores = memberships.filter(role__in=STORE_ROLES, store__isnull=False,
                                store__organization_id=F("organization_id")).values("store_id")
    return Store.objects.filter(active=True).filter(Q(organization_id__in=organizations) | Q(pk__in=stores))
