from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from core.integrations import MockMoySklad, MockMessenger
from core.models import City, Organization, Store, Product, StoreStock, Classification


class Command(BaseCommand):
    help = "Creates or updates only synthetic records, without network access."

    @transaction.atomic
    def handle(self, *args, **options):
        org, _ = Organization.objects.get_or_create(slug="demo-organization", defaults={"name": "Учебная организация"})
        city, _ = City.objects.get_or_create(slug="ekaterinburg", defaults={"name": "Екатеринбург"})
        stores = [
            Store.objects.get_or_create(organization=org, external_id=f"demo-store-{i}",
                                        defaults={"city": city, "name": f"Учебный магазин №{i}"})[0]
            for i in range(1, 5)
        ]
        for item in MockMoySklad().get_items():
            p, _ = Product.objects.get_or_create(organization=org, external_id=item.external_id, defaults={
                "source_name": item.name, "category": item.category,
                "classification": Classification.DEMO_ORDINARY, "is_public": True,
            })
            Product.objects.filter(pk=p.pk).update(source_name=item.name, source_search=item.name.casefold())
            for store, quantity in zip(stores, item.quantities):
                StoreStock.objects.update_or_create(store=store, product=p, defaults={
                    "quantity": quantity, "price": item.price, "last_sync": timezone.now(),
                })
        Product.objects.get_or_create(organization=org, external_id="demo-hidden", defaults={
            "source_name": "Служебная тестовая позиция — не публикуется",
            "classification": Classification.UNKNOWN, "is_public": False,
        })
        MockMessenger().sync_completed(org)
        self.stdout.write(self.style.SUCCESS("Учебные магазины и товары синхронизированы; внешние запросы не выполнялись."))
