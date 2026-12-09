from django.contrib.auth import views as auth_views
from django.urls import path
from core import views
from core.admin import local_admin

urlpatterns = [
    path("", views.catalog, name="catalog"),
    path("staff/", views.staff, name="staff"),
    path("login/", auth_views.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("admin/", local_admin.urls),
]
