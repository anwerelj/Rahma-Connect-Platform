"""/api/mobile/ : l'application Expo, sur la même base et les mêmes règles que le site."""

from django.urls import path, re_path
from rest_framework_simplejwt.views import TokenRefreshView

from core.api.views import LogoutView, PasswordResetRequestView

from . import vues_admin as admin
from . import vues_compte as compte
from . import vues_dons as dons
from . import vues_logistique as logistique


def actions(prefixe, noms, vue):
    return re_path(rf"^{prefixe}/(?P<pk>\d+)/(?P<action>{'|'.join(noms)})/$", vue.as_view())


urlpatterns = [
    path("auth/login/", compte.Connexion.as_view()),
    path("auth/register/", compte.InscriptionVue.as_view()),
    path("auth/refresh/", TokenRefreshView.as_view()),
    path("auth/logout/", LogoutView.as_view()),
    path("auth/me/", compte.Moi.as_view()),
    path("auth/change-password/", compte.ChangerMotDePasse.as_view()),
    path("auth/forgot-password/", PasswordResetRequestView.as_view()),

    path("notifications/", compte.Notifications.as_view()),
    path("notifications/unread-count/", compte.NotificationsNonLues.as_view()),
    path("notifications/read-all/", compte.NotificationsToutesLues.as_view()),
    path("notifications/<int:pk>/read/", compte.NotificationLue.as_view()),

    path("dashboard/", admin.TableauDeBord.as_view()),
    path("impact/", admin.Impact.as_view()),
    path("beneficiaries/", admin.Beneficiaires.as_view()),
    path("categories/", admin.Categories.as_view()),
    path("categories/<int:pk>/toggle/", admin.CategorieBasculer.as_view()),

    path("donations/", dons.Dons.as_view()),
    path("donations/<int:pk>/", dons.DonDetail.as_view()),
    path("donations/<int:pk>/history/", dons.DonHistorique.as_view()),
    path("donations/<int:pk>/payload/", dons.DonQr.as_view()),
    path("donations/<int:pk>/candidates/", dons.DonCandidats.as_view()),
    path("donations/<int:pk>/remove/", dons.DonRetirer.as_view()),

    path("requests/", dons.Demandes.as_view()),
    path("requests/<int:pk>/", dons.DemandeDetail.as_view()),
    path("requests/<int:pk>/history/", dons.DemandeHistorique.as_view()),
    path("requests/<int:pk>/matches/", dons.DemandeDons.as_view()),
    actions("requests", ["validate", "reject", "confirm-received"], dons.DemandeAction),

    path("needs/", dons.Besoins.as_view()),
    path("needs/<int:pk>/", dons.BesoinDetail.as_view()),
    path("needs/<int:pk>/matches/", dons.BesoinDons.as_view()),

    path("reservations/", logistique.Reservations.as_view()),
    actions("reservations", ["confirm", "refuse", "handover", "request-delivery", "receive", "distribute"],
            logistique.ReservationAction),

    path("deliveries/", logistique.Missions.as_view()),
    path("deliveries/<int:pk>/", logistique.MissionDetail.as_view()),
    path("deliveries/<int:pk>/accept/", logistique.MissionAccepter.as_view()),
    path("deliveries/<int:pk>/status/", logistique.MissionStatut.as_view()),
    path("deliveries/<int:pk>/history/", logistique.MissionHistorique.as_view()),

    path("inventory/", logistique.Stocks.as_view()),
    path("inventory/<int:pk>/", logistique.StockDetail.as_view()),

    path("reports/", admin.Signalements.as_view()),
    path("reports/<int:pk>/resolve/", admin.SignalementTraiter.as_view()),

    path("admin/stats/", admin.Statistiques.as_view()),
    path("admin/activity/", admin.Activite.as_view()),
    path("admin/users/", admin.Comptes.as_view()),
    path("admin/users/<int:pk>/", admin.CompteDetail.as_view()),
    actions("admin/users", ["verify", "unverify", "block", "unblock"], admin.CompteAction),
]
