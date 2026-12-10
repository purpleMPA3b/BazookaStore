from django import forms
from django.contrib.auth import get_user_model
from .models import StoreStock, Organization, Store, RoleProfile


class StoreCardForm(forms.ModelForm):
    local_description = forms.CharField(label="Локальное описание", required=False, max_length=4000,
                                        widget=forms.Textarea(attrs={"rows": 5}))

    class Meta:
        model = StoreStock
        fields = ("local_title", "local_description")
        labels = {"local_title": "Локальное название"}


class MembershipBatchForm(forms.Form):
    user = forms.ModelChoiceField(label="Сотрудник", queryset=get_user_model().objects.none())
    role = forms.ModelChoiceField(label="Роль", queryset=RoleProfile.objects.none())
    organizations = forms.ModelMultipleChoiceField(
        label="Организации", queryset=Organization.objects.none(), widget=forms.CheckboxSelectMultiple,
        help_text="Выберите одну или несколько организаций.")
    scope = forms.ChoiceField(label="Область доступа", choices=(
        ("stores", "Только отмеченные магазины"),
        ("organizations", "Все текущие и будущие магазины отмеченных организаций"),
    ), widget=forms.RadioSelect, initial="stores")
    stores = forms.ModelMultipleChoiceField(
        label="Магазины", queryset=Store.objects.none(), widget=forms.CheckboxSelectMultiple,
        required=False, help_text="В режиме отдельных магазинов отметьте хотя бы один магазин каждой выбранной организации.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["user"].queryset = get_user_model().objects.filter(is_superuser=False).order_by("username")
        self.fields["role"].queryset = RoleProfile.objects.all()
        self.fields["organizations"].queryset = Organization.objects.order_by("name")
        self.fields["stores"].queryset = Store.objects.select_related("organization").order_by("organization__name", "name")

    def clean(self):
        data = super().clean()
        organizations = data.get("organizations")
        stores = data.get("stores")
        scope = data.get("scope")
        if organizations is None or stores is None or not scope:
            return data
        org_ids = {org.pk for org in organizations}
        store_org_ids = {store.organization_id for store in stores}
        if scope == "organizations":
            if stores:
                self.add_error("stores", "Снимите отметки магазинов при выборе доступа ко всей организации.")
        elif not stores:
            self.add_error("stores", "Выберите хотя бы один магазин. Пустой список не предоставляет доступ.")
        elif store_org_ids - org_ids:
            self.add_error("stores", "Все выбранные магазины должны принадлежать выбранным организациям.")
        elif org_ids - store_org_ids:
            self.add_error("stores", "Выберите хотя бы один магазин каждой отмеченной организации или снимите отметку организации.")
        return data

    def grant_keys(self):
        data = self.cleaned_data
        if data["scope"] == "organizations":
            return [(org.pk, None) for org in data["organizations"]]
        return [(store.organization_id, store.pk) for store in data["stores"]]
