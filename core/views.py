from datetime import timedelta
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import F, Prefetch
from django.http import HttpResponseForbidden
from django.shortcuts import render
from django.utils import timezone
from .access import accessible_stores
from .models import City, Classification, Product, StoreStock


def catalog(request):
    cities = City.objects.order_by("name")
    selected = request.GET.get("city", "")[:100]
    search = request.GET.get("q", "").strip()[:100]
    stocks = StoreStock.objects.filter(
        store__active=True, store__organization_id=F("product__organization_id"),
    ).select_related("store", "store__city").order_by("store__name")
    if selected:
        stocks = stocks.filter(store__city__slug=selected)
    products = Product.objects.filter(
        is_public=True, classification=Classification.DEMO_ORDINARY,
        organization__slug="demo-organization",
        stock_records__in=stocks,
    ).distinct()
    if search:
        from django.db.models import Q
        products = products.filter(Q(source_search__contains=search.casefold()) | Q(display_search__contains=search.casefold()))
    products = products.prefetch_related(Prefetch("stock_records", queryset=stocks, to_attr="visible_stocks"))
    page = Paginator(products, 24).get_page(request.GET.get("page"))
    threshold = timezone.now() - timedelta(minutes=15)
    for product in page.object_list:
        for stock in product.visible_stocks:
            stock.is_stale = stock.last_sync < threshold
    return render(request, "core/catalog.html", {"page": page, "cities": cities,
                                                  "selected": selected, "search": search})


@login_required
def staff(request):
    stores = accessible_stores(request.user).select_related("organization", "city")
    if not stores.exists() and not request.user.is_superuser:
        return HttpResponseForbidden("Нет доступа к магазинам.")
    from django.db.models import Count, Q
    stores = stores.annotate(
        product_count=Count("stock_records", filter=Q(stock_records__product__organization_id=F("organization_id"))),
    )
    return render(request, "core/staff.html", {"stores": stores})
