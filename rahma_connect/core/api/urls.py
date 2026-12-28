from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView, TokenVerifyView

from . import views, views_besoins, views_demandes, views_dons, views_gestion, views_logistique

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

    # Tableaux de bord (BF10) et impact social (BF13)
    path("tableau-de-bord/", views.TableauDeBordView.as_view(), name="tableau_de_bord"),
    path("impact/", views.ImpactView.as_view(), name="impact"),

    # Dons (BF2)
    path("dons/", views_dons.DonListCreateView.as_view(), name="dons"),
    path("dons/<int:pk>/", views_dons.DonDetailView.as_view(), name="don_detail"),
    path("dons/<int:pk>/statut/", views_dons.DonStatutView.as_view(), name="don_statut"),
    path("mes-dons/", views_dons.MesDonsView.as_view(), name="mes_dons"),
    path("dons/<int:pk>/qr/", views_gestion.DonQrCodeView.as_view(), name="don_qr"),

    # Demandes d'aide (BF3)
    path("demandes/", views_demandes.DemandeListCreateView.as_view(), name="demandes"),
    path("demandes/<int:pk>/", views_demandes.DemandeDetailView.as_view(), name="demande_detail"),
    path("demandes/<int:pk>/statut/", views_demandes.DemandeStatutView.as_view(), name="demande_statut"),
    path("demandes/<int:pk>/dons-compatibles/", views_demandes.DemandeDonsCompatiblesView.as_view(),
         name="demande_dons_compatibles"),
    path("demandes/<int:pk>/reserver/", views_demandes.DemandeReserverView.as_view(), name="demande_reserver"),

    # Bénéficiaires accompagnés par l'association
    path("beneficiaires/", views_demandes.BeneficiaireListView.as_view(), name="beneficiaires"),
    path("beneficiaires/<int:pk>/", views_demandes.BeneficiaireDetailView.as_view(), name="beneficiaire_detail"),

    # Besoins des associations (BF4)
    path("besoins/", views_besoins.BesoinListCreateView.as_view(), name="besoins"),
    path("besoins/<int:pk>/", views_besoins.BesoinDetailView.as_view(), name="besoin_detail"),
    path("besoins/<int:pk>/statut/", views_besoins.BesoinStatutView.as_view(), name="besoin_statut"),
    path("besoins/<int:pk>/dons-compatibles/", views_besoins.BesoinDonsCompatiblesView.as_view(),
         name="besoin_dons_compatibles"),
    path("besoins/<int:pk>/reserver/", views_besoins.BesoinReserverView.as_view(), name="besoin_reserver"),

    # Réservations (BF4)
    path("reservations/", views_logistique.ReservationListView.as_view(), name="reservations"),
    path("reservations/<int:pk>/", views_logistique.ReservationDetailView.as_view(), name="reservation_detail"),
    path("reservations/<int:pk>/reponse/", views_logistique.ReservationReponseView.as_view(),
         name="reservation_reponse"),

    # Missions de livraison (BF6)
    path("missions/", views_logistique.MissionListCreateView.as_view(), name="missions"),
    path("missions/<int:pk>/", views_logistique.MissionDetailView.as_view(), name="mission_detail"),
    path("missions/<int:pk>/avancer/", views_logistique.MissionAvancerView.as_view(), name="mission_avancer"),

    # Confirmation par QR code ou référence (BF11)
    path("scan/", views_logistique.ScanView.as_view(), name="scan"),

    # Notifications mobiles (consultation, suivi non lu, lecture)
    path("notifications/", views.NotificationListView.as_view(), name="notifications"),
    path("notifications/<int:pk>/lue/", views.NotificationReadView.as_view(), name="notification_read"),
    path("notifications/lire-toutes/", views.NotificationsReadAllView.as_view(), name="notifications_read_all"),

    # Stock des associations (BF5)
    path("stock/", views_gestion.StockListCreateView.as_view(), name="stock"),
    path("stock/mouvements/", views_gestion.MouvementsStockView.as_view(), name="stock_mouvements"),
    path("stock/<int:pk>/", views_gestion.StockDetailView.as_view(), name="stock_detail"),
    path("stock/<int:pk>/mouvement/", views_gestion.StockMouvementView.as_view(), name="stock_mouvement"),

    # Signalements (BF8)
    path("signalements/", views_gestion.SignalementListCreateView.as_view(), name="signalements"),
    path("signalements/<int:pk>/traiter/", views_gestion.SignalementTraiterView.as_view(), name="signalement_traiter"),

    # Administration (BF8)
    path("admin/utilisateurs/<int:pk>/statut/", views_gestion.AdminUtilisateurStatutView.as_view(), name="admin_utilisateur_statut"),
    path("admin/utilisateurs/<int:pk>/role/", views_gestion.AdminUtilisateurRoleView.as_view(), name="admin_utilisateur_role"),
    path("admin/categories/", views_gestion.AdminCategorieCreateView.as_view(), name="admin_categories"),
    path("admin/categories/<int:pk>/statut/", views_gestion.AdminCategorieStatutView.as_view(), name="admin_categorie_statut"),
    path("admin/associations/<int:pk>/verification/", views_gestion.AdminVerificationAssociationView.as_view(), name="admin_association_verification"),
]
