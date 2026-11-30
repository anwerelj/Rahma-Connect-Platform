from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView, TokenVerifyView

from . import views, views_demandes, views_dons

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

    # Dons (BF2)
    path("dons/", views_dons.DonListCreateView.as_view(), name="dons"),
    path("dons/<int:pk>/", views_dons.DonDetailView.as_view(), name="don_detail"),
    path("dons/<int:pk>/statut/", views_dons.DonStatutView.as_view(), name="don_statut"),
    path("mes-dons/", views_dons.MesDonsView.as_view(), name="mes_dons"),

    # Demandes d'aide (BF3)
    path("demandes/", views_demandes.DemandeListCreateView.as_view(), name="demandes"),
    path("demandes/<int:pk>/", views_demandes.DemandeDetailView.as_view(), name="demande_detail"),
    path("demandes/<int:pk>/statut/", views_demandes.DemandeStatutView.as_view(), name="demande_statut"),
    path("demandes/<int:pk>/dons-compatibles/", views_demandes.DemandeDonsCompatiblesView.as_view(),
         name="demande_dons_compatibles"),
    path("demandes/<int:pk>/reserver/", views_demandes.DemandeReserverView.as_view(), name="demande_reserver"),

    # Notifications mobiles (consultation, suivi non lu, lecture)
    path("notifications/", views.NotificationListView.as_view(), name="notifications"),
    path("notifications/<int:pk>/lue/", views.NotificationReadView.as_view(), name="notification_read"),
    path("notifications/lire-toutes/", views.NotificationsReadAllView.as_view(), name="notifications_read_all"),
]
