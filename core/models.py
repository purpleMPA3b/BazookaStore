from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class Organization(models.Model):
    name = models.CharField(max_length=180)
    slug = models.SlugField(unique=True)

    def __str__(self):
        return self.name


class City(models.Model):
    name = models.CharField(max_length=100)
    slug = models.SlugField(unique=True)

    def __str__(self):
        return self.name


class Store(models.Model):
    organization = models.ForeignKey(Organization, related_name="stores", on_delete=models.PROTECT)
    city = models.ForeignKey(City, on_delete=models.PROTECT)
    name = models.CharField(max_length=150)
    external_id = models.CharField(max_length=80)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "external_id"], name="uniq_store_external_org"),
        ]
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.organization})"


class Role(models.TextChoices):
    OWNER = "owner", "Владелец"
    DEPUTY = "deputy", "Заместитель"
    MERCHANDISER = "merchandiser", "Товаровед"
    SENIOR = "senior", "Старший продавец"
    SELLER = "seller", "Продавец"


class RoleProfile(models.Model):
    """Editable template of implemented capabilities; no platform-admin grants."""
    code = models.SlugField("Код роли", max_length=20, primary_key=True)
    name = models.CharField("Название роли", max_length=100)
    active = models.BooleanField("Активна", default=True)
    can_view_stores = models.BooleanField("Просмотр рабочей панели", default=False)
    can_view_catalog = models.BooleanField("Просмотр учётного каталога", default=False)
    can_edit_cards = models.BooleanField("Редактирование карточек магазина", default=False)

    class Meta:
        verbose_name = "роль доступа"
        verbose_name_plural = "Роли доступа"
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(condition=Q(can_view_catalog=False) | Q(can_view_stores=True), name="role_catalog_needs_stores"),
            models.CheckConstraint(condition=Q(can_edit_cards=False) | Q(can_view_catalog=True), name="role_edit_needs_catalog"),
        ]

    def __str__(self):
        return self.name


class Membership(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    organization = models.ForeignKey(Organization, related_name="memberships", on_delete=models.CASCADE)
    store = models.ForeignKey(Store, null=True, blank=True, on_delete=models.CASCADE,
                              help_text="Пусто: все текущие и будущие магазины организации.")
    role = models.ForeignKey(RoleProfile, db_column="role", on_delete=models.PROTECT)

    class Meta:
        verbose_name = "назначение доступа"
        verbose_name_plural = "Назначения доступа"
        constraints = [
            models.UniqueConstraint(fields=["user", "organization", "role"],
                                    condition=Q(store__isnull=True), name="uniq_org_membership"),
            models.UniqueConstraint(fields=["user", "organization", "role", "store"],
                                    condition=Q(store__isnull=False), name="uniq_store_membership"),
        ]

    def clean(self):
        if self.store_id and self.organization_id and not Store.objects.filter(
                pk=self.store_id, organization_id=self.organization_id).exists():
            raise ValidationError({"store": "Магазин должен принадлежать указанной организации."})

    def save(self, *args, **kwargs):
        self.clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.user} — {self.role} / {self.store or self.organization}"


class Classification(models.TextChoices):
    UNKNOWN = "unknown", "Не проверен — закрыт"
    RESTRICTED = "restricted", "Ограничен — закрыт"
    DEMO_ORDINARY = "demo_ordinary", "Обычный синтетический товар (только демо)"


class Product(models.Model):
    organization = models.ForeignKey(Organization, related_name="products", on_delete=models.PROTECT)
    external_id = models.CharField(max_length=80)
    source_name = models.CharField(max_length=250)
    display_name = models.CharField(max_length=250, blank=True)
    source_search = models.CharField(max_length=500, default="", editable=False)
    display_search = models.CharField(max_length=500, default="", editable=False)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=100, blank=True)
    classification = models.CharField(max_length=20, choices=Classification.choices, default=Classification.UNKNOWN)
    is_public = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "external_id"], name="uniq_product_external_org"),
            models.CheckConstraint(condition=Q(is_public=False) | Q(classification=Classification.DEMO_ORDINARY),
                                   name="public_only_demo_ordinary"),
        ]
        indexes = [models.Index(fields=["is_public", "classification"])]
        ordering = ["source_name"]

    def save(self, *args, **kwargs):
        self.source_search = self.source_name.casefold()
        self.display_search = self.display_name.casefold()
        if kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"source_search", "display_search"}
        return super().save(*args, **kwargs)

    @property
    def title(self):
        return self.display_name or self.source_name

    def __str__(self):
        return self.title


class StoreStock(models.Model):
    store = models.ForeignKey(Store, related_name="stock_records", on_delete=models.CASCADE)
    product = models.ForeignKey(Product, related_name="stock_records", on_delete=models.CASCADE)
    quantity = models.PositiveIntegerField(default=0)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    last_sync = models.DateTimeField()
    local_title = models.CharField(max_length=250, blank=True)
    local_description = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["store", "product"], name="uniq_store_product"),
            models.CheckConstraint(condition=Q(price__gte=0), name="stock_price_nonnegative"),
        ]

    def clean(self):
        if self.product_id and self.store_id and self.product.organization_id != self.store.organization_id:
            raise ValidationError("Товар и магазин должны принадлежать одной организации.")

    def save(self, *args, **kwargs):
        self.clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.product} / {self.store}"


class IntegrationEvent(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT)
    kind = models.CharField(max_length=50)
    created_at = models.DateTimeField(auto_now_add=True)
    objects = models.Manager()

    def __str__(self):
        return self.kind
