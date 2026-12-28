
from django.urls import path
from .views import (
    # Pages communes
    home, login_view, register_view, logout_view, dashboard, impact, profil, change_status,
    mot_de_passe_oublie, reinitialiser_mot_de_passe,
    notifications_list, notifications_mark_all_read, notification_mark_read,
    notification_detail, notification_open, notifications_status,
    signalement_nouveau, scanner,
    # Donateur
    mes_dons, don_nouveau, don_modifier, reservations, donation_detail, don_qr,
    # Bénéficiaire
    mes_demandes, demande_nouvelle, demande_modifier, demande_detail,
    # Association
    donations_list, asso_demandes, asso_demande_dons, asso_beneficiaires, asso_beneficiaire_detail,
    asso_besoins, asso_besoin_nouveau,
    asso_besoin_detail, asso_besoin_modifier, asso_besoin_dons,
    asso_stock, asso_stock_mouvement, asso_stock_seuils, asso_distribution,
    # Logistique
    missions, mission_detail,
    # Admin
    admin_utilisateurs, admin_toggle_utilisateur, admin_changer_role,
    admin_associations, admin_verifier_association,
    admin_categories, admin_toggle_categorie,
    admin_signalements, admin_traiter_signalement,
    admin_livraisons, admin_stock, admin_parametres, admin_parametres_defaut,
)

urlpatterns = [

    # pages publiques, pas besoin d'être connecté
    path("", home, name="home"),
    path("connexion/", login_view, name="login"),
    path("inscription/", register_view, name="register"),
    path("deconnexion/", logout_view, name="logout"),
    path("mot-de-passe-oublie/", mot_de_passe_oublie, name="mot_de_passe_oublie"),
    path("reinitialisation-mot-de-passe/<str:uidb64>/<str:token>/", reinitialiser_mot_de_passe, name="reinitialiser_mot_de_passe"),

    # pages communes à tous les rôles connectés
    path("tableau-de-bord/", dashboard, name="dashboard"),
    path("impact/", impact, name="impact"),
    path("profil/", profil, name="profil"),
    path("action/", change_status, name="change_status"),
    path("notifications/", notifications_list, name="notifications_list"),
    path("notifications/lire-toutes/", notifications_mark_all_read, name="notifications_mark_all_read"),
    path("notifications/<int:pk>/lue/", notification_mark_read, name="notification_mark_read"),
    path("notifications/<int:pk>/ouvrir/", notification_open, name="notification_open"),
    path("notifications/<int:pk>/", notification_detail, name="notification_detail"),
    path("notifications/statut/", notifications_status, name="notifications_status"),
    path("signalements/nouveau/", signalement_nouveau, name="signalement_nouveau"),
    path("scanner/", scanner, name="scanner"),

    # dons (partagés entre plusieurs rôles)
    path("dons/", donations_list, name="dons_liste"),
    path("dons/nouveau/", don_nouveau, name="don_nouveau"),
    path("dons/<int:pk>/", donation_detail, name="don_detail"),
    path("dons/<int:pk>/qr/", don_qr, name="don_qr"),
    path("dons/<int:pk>/modifier/", don_modifier, name="don_modifier"),

    # pages du donateur
    path("mes-dons/", mes_dons, name="mes_dons"),
    path("reservations/", reservations, name="reservations"),

    # pages du bénéficiaire
    path("mes-demandes/", mes_demandes, name="mes_demandes"),
    path("demandes/nouvelle/", demande_nouvelle, name="demande_nouvelle"),
    path("demandes/<int:pk>/", demande_detail, name="demande_detail"),
    path("demandes/<int:pk>/modifier/", demande_modifier, name="demande_modifier"),

    # pages de l'association
    path("association/demandes/", asso_demandes, name="asso_demandes"),
    path("association/demandes/<int:pk>/trouver-un-don/", asso_demande_dons, name="asso_demande_dons"),
    path("association/beneficiaires/", asso_beneficiaires, name="asso_beneficiaires"),
    path("association/beneficiaires/<int:pk>/", asso_beneficiaire_detail, name="asso_beneficiaire_detail"),
    path("association/besoins/", asso_besoins, name="asso_besoins"),
    path("association/besoins/nouveau/", asso_besoin_nouveau, name="asso_besoin_nouveau"),
    path("association/besoins/<int:pk>/", asso_besoin_detail, name="asso_besoin_detail"),
    path("association/besoins/<int:pk>/modifier/", asso_besoin_modifier, name="asso_besoin_modifier"),
    path("association/besoins/<int:pk>/trouver-un-don/", asso_besoin_dons, name="asso_besoin_dons"),
    path("association/stock/", asso_stock, name="asso_stock"),
    path("association/stock/<int:pk>/mouvement/", asso_stock_mouvement, name="asso_stock_mouvement"),
    path("association/stock/<int:pk>/seuils/", asso_stock_seuils, name="asso_stock_seuils"),
    path("association/distribution/", asso_distribution, name="asso_distribution"),

    # pages du partenaire logistique
    path("livraisons/", missions, name="missions"),
    path("livraisons/<int:pk>/", mission_detail, name="mission_detail"),

    # pages de l'administrateur
    path("gestion/utilisateurs/", admin_utilisateurs, name="admin_utilisateurs"),
    path("gestion/utilisateurs/<int:pk>/statut/", admin_toggle_utilisateur, name="admin_toggle_utilisateur"),
    path("gestion/utilisateurs/<int:pk>/role/", admin_changer_role, name="admin_changer_role"),
    path("gestion/associations/", admin_associations, name="admin_associations"),
    path("gestion/associations/<int:pk>/verification/", admin_verifier_association, name="admin_verifier_association"),
    path("gestion/categories/", admin_categories, name="admin_categories"),
    path("gestion/categories/<int:pk>/statut/", admin_toggle_categorie, name="admin_toggle_categorie"),
    path("gestion/parametres/", admin_parametres, name="admin_parametres"),
    path("gestion/parametres/defaut/", admin_parametres_defaut, name="admin_parametres_defaut"),
    path("gestion/livraisons/", admin_livraisons, name="admin_livraisons"),
    path("gestion/stock/", admin_stock, name="admin_stock"),
    path("gestion/signalements/", admin_signalements, name="admin_signalements"),
    path("gestion/signalements/<int:pk>/traiter/", admin_traiter_signalement, name="admin_traiter_signalement"),
]
