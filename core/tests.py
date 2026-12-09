from datetime import timedelta
from io import StringIO
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from .access import accessible_stores
from .models import City, Classification, IntegrationEvent, Membership, Organization, Product, Role, Store, StoreStock


class LocalStarterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", stdout=StringIO())
        cls.org = Organization.objects.get(slug="demo-organization")
        cls.city = City.objects.get(slug="ekaterinburg")
        cls.store = Store.objects.get(organization=cls.org, external_id="demo-store-1")
        cls.store2 = Store.objects.get(organization=cls.org, external_id="demo-store-2")
        cls.other_org = Organization.objects.create(name="Вторая учебная организация", slug="other-demo")
        cls.other_store = Store.objects.create(organization=cls.other_org, city=cls.city,
                                              name="Чужой магазин", external_id="other-1")
        cls.seller = get_user_model().objects.create_user("test_seller", password="ExampleOnly!123456")
        cls.owner = get_user_model().objects.create_user("test_owner", password="ExampleOnly!123456")
        cls.outside = get_user_model().objects.create_user("test_unassigned", password="ExampleOnly!123456")
        cls.admin = get_user_model().objects.create_superuser("test_admin", password="ExampleOnly!123456")
        Membership.objects.create(user=cls.seller, organization=cls.org, store=cls.store, role=Role.SELLER)
        Membership.objects.create(user=cls.owner, organization=cls.org, role=Role.OWNER)

    def test_public_catalog(self):
        r = self.client.get(reverse("catalog"))
        self.assertContains(r, "Чипсы картофельные")
        self.assertContains(r, "Учебный магазин №4")
        self.assertNotContains(r, "Служебная тестовая позиция")
        self.assertContains(r, "В наличии")

    def test_search_and_filter(self):
        r = self.client.get(reverse("catalog"), {"city": self.city.slug, "q": "шоколад"})
        self.assertContains(r, "Шоколад молочный")
        self.assertNotContains(r, "Чипсы картофельные")
        self.assertNotContains(self.client.get(reverse("catalog"), {"city": "invalid"}), "Шоколад молочный")

    def test_stale_stock_is_not_presented_current(self):
        StoreStock.objects.all().update(last_sync=timezone.now() - timedelta(hours=1))
        r = self.client.get(reverse("catalog"))
        self.assertContains(r, "Уточняется")
        self.assertNotContains(r, ">В наличии</span>")

    def test_unclassified_product_cannot_be_published(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Product.objects.create(organization=self.org, external_id="blocked",
                                       source_name="Тест", classification=Classification.RESTRICTED, is_public=True)

    def test_other_organization_never_public(self):
        p = Product.objects.create(organization=self.other_org, external_id="other",
                                   source_name="Чужая карточка", classification=Classification.DEMO_ORDINARY,
                                   is_public=True)
        StoreStock.objects.create(store=self.other_store, product=p, quantity=20, price=42, last_sync=timezone.now())
        self.assertNotContains(self.client.get(reverse("catalog")), "Чужая карточка")

    def test_cross_org_stock_ignored(self):
        p = Product.objects.get(organization=self.org, external_id="demo-001")
        obj = StoreStock(store=self.other_store, product=p, quantity=1, price=42, last_sync=timezone.now())
        with self.assertRaises(ValidationError):
            obj.full_clean()
        # Even if an invalid relation was inserted outside the service layer, it is not shown.
        with self.assertRaises(ValidationError):
            obj.save()
        StoreStock.objects.bulk_create([obj])
        self.assertNotContains(self.client.get(reverse("catalog")), "Чужой магазин")

    def test_login_required(self):
        self.assertEqual(self.client.get(reverse("staff")).status_code, 302)

    def test_seller_scope(self):
        self.client.force_login(self.seller)
        self.assertEqual(list(accessible_stores(self.seller)), [self.store])
        self.assertContains(self.client.get(reverse("staff")), self.store.name)
        self.assertNotContains(self.client.get(reverse("staff")), self.store2.name)
        self.assertNotContains(self.client.get(reverse("staff")), self.other_store.name)

    def test_owner_scope(self):
        self.client.force_login(self.owner)
        self.assertEqual(accessible_stores(self.owner).count(), 4)
        self.assertNotContains(self.client.get(reverse("staff")), self.other_store.name)

    def test_cross_org_membership_ignored(self):
        obj = Membership(user=self.seller, organization=self.org, store=self.other_store, role=Role.SENIOR)
        with self.assertRaises(ValidationError):
            obj.full_clean()
        with self.assertRaises(ValidationError):
            obj.save()
        Membership.objects.bulk_create([obj])
        self.assertEqual(list(accessible_stores(self.seller)), [self.store])

    def test_unassigned_denied(self):
        self.client.force_login(self.outside)
        self.assertEqual(self.client.get(reverse("staff")).status_code, 403)

    def test_seller_cannot_enter_system_admin(self):
        self.client.force_login(self.seller)
        self.assertEqual(self.client.get(reverse("local_admin:index")).status_code, 302)

    def test_admin_can_enter_system_admin(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("local_admin:index")).status_code, 200)

    def test_seed_idempotent_and_preserves_local_title(self):
        p = Product.objects.get(organization=self.org, external_id="demo-001")
        p.display_name = "Изменённая учебная карточка"
        p.save()
        before = (Store.objects.count(), Product.objects.count(), StoreStock.objects.count())
        call_command("seed_demo", stdout=StringIO())
        self.assertEqual(before, (Store.objects.count(), Product.objects.count(), StoreStock.objects.count()))
        p.refresh_from_db()
        self.assertEqual(p.display_name, "Изменённая учебная карточка")
        self.assertEqual(IntegrationEvent.objects.filter(kind="mock_sync_completed").count(), 2)
