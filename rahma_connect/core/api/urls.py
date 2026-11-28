from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView, TokenVerifyView

from . import views

app_name = "api"

urlpatterns = [
    # Authentification JWT
    path("auth/login/", views.LoginView.as_view(), name="login"),
    path("auth/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path("auth/verify/", TokenVerifyView.as_view(), name="token_verify"),
    path("auth/logout/", views.LogoutView.as_view(), name="logout"),
    path("auth/me/", views.MeView.as_view(), name="me"),
    path("auth/register/", views.RegisterView.as_view(), name="register"),
    path("auth/password/change/", views.PasswordChangeView.as_view(), name="password_change"),
    path("auth/password/reset/", views.PasswordResetRequestView.as_view(), name="password_reset"),
    path("auth/password/reset/confirm/", views.PasswordResetConfirmView.as_view(), name="password_reset_confirm"),

    # Catalogue
    path("categories/", views.CategorieListView.as_view(), name="categories"),
]
