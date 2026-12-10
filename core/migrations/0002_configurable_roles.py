from django.db import migrations, models
import django.db.models.deletion


def seed_roles(apps, schema_editor):
    Role = apps.get_model("core", "RoleProfile")
    roles = [
        ("owner", "Владелец", True),
        ("deputy", "Заместитель", True),
        ("merchandiser", "Товаровед", True),
        ("senior", "Старший продавец", True),
        ("seller", "Продавец", False),
    ]
    for code, name, edit in roles:
        Role.objects.using(schema_editor.connection.alias).create(
            code=code, name=name, can_view_stores=True,
            can_view_catalog=True, can_edit_cards=edit,
        )


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]
    operations = [
        migrations.CreateModel(
            name="RoleProfile",
            fields=[
                ("code", models.SlugField("Код роли", max_length=20, primary_key=True, serialize=False)),
                ("name", models.CharField("Название роли", max_length=100)),
                ("active", models.BooleanField("Активна", default=True)),
                ("can_view_stores", models.BooleanField("Просмотр рабочей панели", default=False)),
                ("can_view_catalog", models.BooleanField("Просмотр учётного каталога", default=False)),
                ("can_edit_cards", models.BooleanField("Редактирование карточек магазина", default=False)),
            ],
            options={
                "verbose_name": "роль доступа", "verbose_name_plural": "Роли доступа", "ordering": ["name"],
                "constraints": [
                    models.CheckConstraint(condition=models.Q(can_view_catalog=False) | models.Q(can_view_stores=True), name="role_catalog_needs_stores"),
                    models.CheckConstraint(condition=models.Q(can_edit_cards=False) | models.Q(can_view_catalog=True), name="role_edit_needs_catalog"),
                ],
            },
        ),
        # Preserve the old codes in the existing membership.role column. The
        # old check allowed only these five values; create their FK targets first.
        # Deliberately irreversible: arbitrary future roles cannot be converted
        # back to the old fixed-role model without a business decision.
        migrations.RunPython(seed_roles),
        migrations.RemoveConstraint(model_name="membership", name="membership_scope_by_role"),
        migrations.AlterField(model_name="membership", name="role", field=models.ForeignKey(
            db_column="role", on_delete=django.db.models.deletion.PROTECT, to="core.roleprofile")),
        migrations.AlterField(model_name="membership", name="store", field=models.ForeignKey(
            blank=True, null=True, help_text="Пусто: все текущие и будущие магазины организации.",
            on_delete=django.db.models.deletion.CASCADE, to="core.store")),
        migrations.AlterModelOptions(name="membership", options={
            "verbose_name": "назначение доступа", "verbose_name_plural": "Назначения доступа"}),
    ]
