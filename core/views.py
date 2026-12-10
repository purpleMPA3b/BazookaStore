from datetime import timedelta
from django.contrib.auth.decorators import login_required
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.views.decorators.http import require_http_methods
from django.core.paginator import Paginator
from django.db.models import F, Prefetch
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from .access import accessible_stores, VIEW_CATALOG, EDIT_CARDS
from .models import City, Classification, Product, StoreStock
from .forms import StoreCardForm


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
    catalog_ids = set(accessible_stores(request.user, VIEW_CATALOG).values_list("pk", flat=True))
    for store in stores:
        store.can_view_catalog = store.pk in catalog_ids
    return render(request, "core/staff.html", {"stores": stores})


@login_required
def staff_catalog(request, store_id):
    store = get_object_or_404(accessible_stores(request.user, VIEW_CATALOG), pk=store_id)
    search = request.GET.get("q", "").strip()[:100]
    stocks = StoreStock.objects.filter(store=store, product__organization_id=store.organization_id).select_related("product")
    if search:
        from django.db.models import Q
        stocks = stocks.filter(Q(product__source_search__contains=search.casefold()) |
                               Q(product__display_search__contains=search.casefold()) |
                               Q(local_title__icontains=search))
    stocks = stocks.order_by("product__source_name", "pk")
    page = Paginator(stocks, 30).get_page(request.GET.get("page"))
    return render(request, "core/staff_catalog.html", {
        "store": store, "page": page, "search": search,
        "can_edit": accessible_stores(request.user, EDIT_CARDS).filter(pk=store.pk).exists(),
    })


@login_required
@require_http_methods(["GET", "POST"])
def edit_store_card(request, store_id, stock_id):
    store = get_object_or_404(accessible_stores(request.user, EDIT_CARDS), pk=store_id)
    with transaction.atomic():
        stocks = StoreStock.objects.filter(store=store, product__organization_id=store.organization_id)
        if request.method == "POST":
            stocks = stocks.select_for_update()
        stock = get_object_or_404(stocks, pk=stock_id)
        form = StoreCardForm(request.POST if request.method == "POST" else None, instance=stock)
        if request.method == "POST" and form.is_valid():
            if form.has_changed():
                # Never overwrite price, quantity or other source-owned data.
                stock.save(update_fields=["local_title", "local_description"])
                LogEntry.objects.create(
                    user=request.user, content_type=ContentType.objects.get_for_model(StoreStock),
                    object_id=str(stock.pk), object_repr=f"Карточка магазина #{store.pk}, запись #{stock.pk}",
                    action_flag=CHANGE, change_message="Изменены поля: " + ", ".join(form.changed_data),
                )
            return redirect("staff_catalog", store_id=store.pk)
    return render(request, "core/edit_store_card.html", {"store": store, "stock": stock, "form": form})
