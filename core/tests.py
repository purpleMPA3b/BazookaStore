from datetime import timedelta
from io import StringIO
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from .access import accessible_stores, VIEW_CATALOG, EDIT_CARDS
from .models import City, Classification, IntegrationEvent, Membership, Organization, Product, Role, RoleProfile, Store, StoreStock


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
        Membership.objects.create(user=cls.seller, organization=cls.org, store=cls.store, role_id=Role.SELLER)
        Membership.objects.create(user=cls.owner, organization=cls.org, role_id=Role.OWNER)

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
        obj = Membership(user=self.seller, organization=self.org, store=self.other_store, role_id=Role.SENIOR)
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

    def test_custom_role_default_denies(self):
        role = RoleProfile.objects.create(code="custom", name="Учебная роль")
        Membership.objects.create(user=self.outside, organization=self.org, store=self.store, role=role)
        self.assertFalse(accessible_stores(self.outside).exists())
        self.assertFalse(accessible_stores(self.admin, "unknown_capability").exists())

    def test_custom_role_store_scope_and_immediate_change(self):
        role = RoleProfile.objects.create(code="custom", name="Наблюдатель", can_view_stores=True)
        Membership.objects.create(user=self.outside, organization=self.org, store=self.store, role=role)
        self.client.force_login(self.outside)
        url = reverse("staff_catalog", args=[self.store.pk])
        self.assertEqual(self.client.get(reverse("staff")).status_code, 200)
        self.assertEqual(self.client.get(url).status_code, 404)
        role.can_view_catalog = True
        role.save()
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(reverse("staff_catalog", args=[self.store2.pk])).status_code, 404)
        role.active = False
        role.save()
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_multiple_store_roles_do_not_leak_edit_permissions(self):
        Membership.objects.create(user=self.seller, organization=self.org, store=self.store2, role_id=Role.SENIOR)
        self.assertEqual(set(accessible_stores(self.seller, VIEW_CATALOG)), {self.store, self.store2})
        self.assertEqual(list(accessible_stores(self.seller, EDIT_CARDS)), [self.store2])

    def test_seller_cannot_edit_by_direct_post(self):
        stock = self.store.stock_records.first()
        self.client.force_login(self.seller)
        url = reverse("edit_store_card", args=[self.store.pk, stock.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {"local_title": "Подмена"}).status_code, 404)
        stock.refresh_from_db()
        self.assertEqual(stock.local_title, "")

    def test_edit_is_scoped_and_preserves_source_fields(self):
        from django.contrib.admin.models import LogEntry, CHANGE
        stock = self.store.stock_records.first()
        sibling = self.store2.stock_records.get(product=stock.product)
        before = (stock.quantity, stock.price, stock.last_sync, stock.product.source_name)
        self.client.force_login(self.owner)
        url = reverse("edit_store_card", args=[self.store.pk, stock.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.post(url, {"local_title": "Локальная карточка", "local_description": "Описание", "price": "1", "quantity": "9999"}).status_code, 302)
        stock.refresh_from_db()
        sibling.refresh_from_db()
        self.assertEqual(stock.local_title, "Локальная карточка")
        self.assertEqual(sibling.local_title, "")
        self.assertEqual(before, (stock.quantity, stock.price, stock.last_sync, stock.product.source_name))
        self.assertTrue(LogEntry.objects.filter(user=self.owner, object_id=str(stock.pk), action_flag=CHANGE).exists())
        self.assertEqual(self.client.post(reverse("edit_store_card", args=[self.store.pk, sibling.pk]), {"local_title": "Подмена"}).status_code, 404)
        self.assertEqual(self.client.get(reverse("staff_catalog", args=[self.other_store.pk])).status_code, 404)

    def test_staff_catalog_hides_invalid_cross_org_stock(self):
        other = Product.objects.create(organization=self.other_org, external_id="foreign", source_name="Чужая секретная позиция")
        Stock = StoreStock.objects.bulk_create([StoreStock(store=self.store, product=other, quantity=1, price=1, last_sync=timezone.now())])[0]
        self.client.force_login(self.owner)
        self.assertNotContains(self.client.get(reverse("staff_catalog", args=[self.store.pk])), other.source_name)
        self.assertEqual(self.client.get(reverse("edit_store_card", args=[self.store.pk, Stock.pk])).status_code, 404)

    def test_admin_role_can_be_changed_in_ui(self):
        self.client.force_login(self.admin)
        url = reverse("local_admin:core_roleprofile_change", args=[Role.SELLER])
        self.assertEqual(self.client.get(url).status_code, 200)
        response = self.client.post(url, {"name": "Продавец расширенный", "active": "on", "can_view_stores": "on", "can_view_catalog": "on", "can_edit_cards": "on", "_save": "Save"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(accessible_stores(self.seller, EDIT_CARDS).filter(pk=self.store.pk).exists())

    def test_role_prerequisites_enforced_at_db(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            RoleProfile.objects.create(code="invalid", name="Invalid", can_edit_cards=True)

    def test_inactive_employee_and_store_are_denied(self):
        self.seller.is_active = False
        self.seller.save()
        self.assertFalse(accessible_stores(self.seller).exists())
        self.store.active = False
        self.store.save()
        self.assertFalse(accessible_stores(self.owner).filter(pk=self.store.pk).exists())

    def test_staff_flag_alone_never_allows_technical_admin(self):
        self.seller.is_staff = True
        self.seller.save()
        self.client.force_login(self.seller)
        self.assertEqual(self.client.get(reverse("local_admin:index")).status_code, 302)

    def test_admin_employee_form_does_not_expose_platform_permissions(self):
        self.client.force_login(self.admin)
        url = reverse("local_admin:auth_user_change", args=[self.seller.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        for field in ("is_superuser", "is_staff", "user_permissions", "groups"):
            self.assertNotIn(field, response.context["adminform"].form.fields)
        self.assertEqual(self.client.get(reverse("local_admin:auth_user_change", args=[self.admin.pk])).status_code, 302)

    def test_edit_requires_csrf(self):
        from django.test import Client
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        stock = self.store.stock_records.first()
        url = reverse("edit_store_card", args=[self.store.pk, stock.pk])
        self.assertEqual(client.post(url, {"local_title": "Подмена"}).status_code, 403)

    def _batch_data(self, **overrides):
        data = {"user": self.outside.pk, "role": Role.SENIOR,
                "organizations": [self.org.pk, self.other_org.pk],
                "stores": [self.store.pk, self.other_store.pk], "scope": "stores"}
        data.update(overrides)
        return data

    def test_batch_assign_multiple_organizations_and_stores(self):
        from django.contrib.admin.models import LogEntry, ADDITION
        self.client.force_login(self.admin)
        url = reverse("local_admin:core_membership_add")
        self.assertEqual(self.client.get(url).status_code, 200)
        for _ in range(2):
            self.assertEqual(self.client.post(url, self._batch_data()).status_code, 302)
        self.assertEqual(Membership.objects.filter(user=self.outside).count(), 2)
        self.assertEqual(set(accessible_stores(self.outside, EDIT_CARDS)), {self.store, self.other_store})
        self.assertEqual(LogEntry.objects.filter(user=self.admin, action_flag=ADDITION,
                                                content_type__model="membership").count(), 2)

    def test_batch_assign_rejects_empty_or_inconsistent_stores(self):
        self.client.force_login(self.admin)
        url = reverse("local_admin:core_membership_add")
        for data in (self._batch_data(stores=[]),
                     self._batch_data(organizations=[self.org.pk]),
                     self._batch_data(stores=[self.store.pk]),
                     self._batch_data(scope="organizations"),
                     self._batch_data(user=self.admin.pk),
                     self._batch_data(scope="")):
            response = self.client.post(url, data)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context["form"].errors)
        self.assertFalse(Membership.objects.filter(user=self.outside).exists())

    def test_batch_organization_scope_explicit(self):
        self.client.force_login(self.admin)
        url = reverse("local_admin:core_membership_add")
        self.assertEqual(self.client.post(url, self._batch_data(scope="organizations", stores=[])).status_code, 302)
        self.assertEqual(Membership.objects.filter(user=self.outside, store__isnull=True).count(), 2)
        self.assertEqual(accessible_stores(self.outside).count(), 5)
        future = Store.objects.create(organization=self.other_org, city=self.city,
                                      name="Новый учебный магазин", external_id="future")
        self.assertIn(future, accessible_stores(self.outside))

    def test_batch_edit_replaces_only_opened_grant(self):
        from django.contrib.admin.models import LogEntry, DELETION
        self.client.force_login(self.admin)
        old = Membership.objects.get(user=self.seller)
        unrelated = Membership.objects.create(user=self.seller, organization=self.org,
                                              store=self.store2, role_id=Role.SELLER)
        url = reverse("local_admin:core_membership_change", args=[old.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["form"].initial["stores"], [self.store.pk])
        data = self._batch_data(user=self.seller.pk, organizations=[self.other_org.pk], stores=[self.other_store.pk])
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertFalse(Membership.objects.filter(pk=old.pk).exists())
        self.assertTrue(Membership.objects.filter(pk=unrelated.pk).exists())
        self.assertEqual(set(accessible_stores(self.seller)), {self.store2, self.other_store})
        self.assertEqual(list(accessible_stores(self.seller, EDIT_CARDS)), [self.other_store])
        self.assertTrue(LogEntry.objects.filter(user=self.admin, action_flag=DELETION,
                                                content_type__model="membership", object_id=str(old.pk)).exists())

    def test_batch_unauthorized_and_csrf(self):
        from django.test import Client
        url = reverse("local_admin:core_membership_add")
        self.client.force_login(self.seller)
        self.assertEqual(self.client.post(url, self._batch_data()).status_code, 302)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(client.post(url, self._batch_data()).status_code, 403)
        self.assertFalse(Membership.objects.filter(user=self.outside).exists())

    def test_admin_delete_grant_and_unused_role(self):
        self.client.force_login(self.admin)
        grant = Membership.objects.get(user=self.seller)
        url = reverse("local_admin:core_membership_delete", args=[grant.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertTrue(Membership.objects.filter(pk=grant.pk).exists())
        self.assertEqual(self.client.post(url, {"post": "yes"}).status_code, 302)
        self.assertFalse(accessible_stores(self.seller).exists())
        role = RoleProfile.objects.create(code="delete-me", name="Неиспользуемая роль")
        url = reverse("local_admin:core_roleprofile_delete", args=[role.pk])
        self.assertEqual(self.client.post(url, {"post": "yes"}).status_code, 302)
        self.assertFalse(RoleProfile.objects.filter(pk=role.pk).exists())

    def test_admin_protected_dependencies(self):
        self.client.force_login(self.admin)
        for name, pk, model in (("core_roleprofile", Role.SELLER, RoleProfile),
                                ("core_organization", self.org.pk, Organization),
                                ("core_city", self.city.pk, City)):
            url = reverse(f"local_admin:{name}_delete", args=[pk])
            self.assertEqual(self.client.post(url, {"post": "yes"}).status_code, 200)
            self.assertTrue(model.objects.filter(pk=pk).exists())

    def test_admin_delete_employee_and_store(self):
        self.client.force_login(self.admin)
        url = reverse("local_admin:auth_user_delete", args=[self.seller.pk])
        self.assertEqual(self.client.post(url, {"post": "yes"}).status_code, 302)
        self.assertFalse(get_user_model().objects.filter(pk=self.seller.pk).exists())
        self.assertFalse(Membership.objects.filter(user_id=self.seller.pk).exists())
        stock_ids = list(self.store.stock_records.values_list("pk", flat=True))
        url = reverse("local_admin:core_store_delete", args=[self.store.pk])
        self.assertEqual(self.client.post(url, {"post": "yes"}).status_code, 302)
        self.assertFalse(Store.objects.filter(pk=self.store.pk).exists())
        self.assertFalse(StoreStock.objects.filter(pk__in=stock_ids).exists())
        self.assertTrue(Store.objects.filter(pk=self.store2.pk).exists())

    def test_admin_can_edit_demo_stock_without_changing_sync_timestamp(self):
        self.client.force_login(self.admin)
        stock = self.store.stock_records.first()
        original = stock.last_sync
        url = reverse("local_admin:core_storestock_change", args=[stock.pk])
        self.assertEqual(self.client.post(url, {"quantity": "9", "price": "123.45", "local_title": "Учебная правка", "_save": "Save"}).status_code, 302)
        stock.refresh_from_db()
        self.assertEqual(stock.quantity, 9)
        self.assertEqual(str(stock.price), "123.45")
        self.assertEqual(stock.last_sync, original)
        self.assertEqual(stock.local_title, "Учебная правка")

    def test_audit_and_source_identity_protected(self):
        from django.contrib.admin.models import LogEntry, CHANGE
        from django.contrib.contenttypes.models import ContentType
        self.client.force_login(self.admin)
        log = LogEntry.objects.create(user=self.seller, content_type=ContentType.objects.get_for_model(Store),
                                      object_id=str(self.store.pk), object_repr="Учебный магазин", action_flag=CHANGE)
        self.assertEqual(self.client.post(reverse("local_admin:admin_logentry_delete", args=[log.pk]), {"post": "yes"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("local_admin:auth_user_delete", args=[self.seller.pk]), {"post": "yes"}).status_code, 403)
        self.assertTrue(LogEntry.objects.filter(pk=log.pk).exists())
        product = self.store.stock_records.first().product
        response = self.client.get(reverse("local_admin:core_product_change", args=[product.pk]))
        for field in ("organization", "external_id", "source_name", "classification", "is_public"):
            self.assertNotIn(field, response.context["adminform"].form.fields)
