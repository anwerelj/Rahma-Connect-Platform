"""
Vue organisées par rôle.
Chaque acteur a son propre fichier.
"""

from .common import (
    home, login_view, register_view, logout_view, dashboard, impact, profil, change_status,
    mot_de_passe_oublie, reinitialiser_mot_de_passe,
    notifications_list, notifications_mark_all_read, notification_mark_read,
    notification_detail, notification_open, notifications_status,
    signalement_nouveau, scanner,
)
from .donateur import mes_dons, don_nouveau, don_modifier, reservations, donation_detail, don_qr
from .beneficiaire import mes_demandes, demande_nouvelle, demande_modifier, demande_detail
from .association import (
    donations_list, asso_demandes, asso_demande_dons, asso_beneficiaires, asso_beneficiaire_detail,
    asso_besoins, asso_besoin_nouveau,
    asso_besoin_detail, asso_besoin_modifier, asso_besoin_dons,
    asso_stock, asso_stock_mouvement, asso_stock_seuils, asso_distribution,
)
from .logistique import missions, mission_detail
from .admin import (
    admin_utilisateurs, admin_toggle_utilisateur, admin_changer_role,
    admin_associations, admin_verifier_association,
    admin_categories, admin_toggle_categorie,
    admin_signalements, admin_traiter_signalement,
    admin_livraisons, admin_stock, admin_parametres, admin_parametres_defaut,
)

__all__ = [
    # common
    'home', 'login_view', 'register_view', 'logout_view', 'dashboard', 'impact', 'profil', 'change_status',
    'mot_de_passe_oublie', 'reinitialiser_mot_de_passe',
    'notifications_list', 'notifications_mark_all_read', 'notification_mark_read',
    'notification_detail', 'notification_open', 'notifications_status',
    'signalement_nouveau', 'scanner',
    # donateur
    'mes_dons', 'don_nouveau', 'don_modifier', 'reservations', 'donation_detail', 'don_qr',
    # beneficiaire
    'mes_demandes', 'demande_nouvelle', 'demande_modifier', 'demande_detail',
    # association
    'donations_list', 'asso_demandes', 'asso_demande_dons', 'asso_beneficiaires', 'asso_beneficiaire_detail',
    'asso_besoins', 'asso_besoin_nouveau',
    'asso_besoin_detail', 'asso_besoin_modifier', 'asso_besoin_dons',
    'asso_stock', 'asso_stock_mouvement', 'asso_stock_seuils', 'asso_distribution',
    # logistique
    'missions', 'mission_detail',
    # admin
    'admin_utilisateurs', 'admin_toggle_utilisateur', 'admin_changer_role',
    'admin_associations', 'admin_verifier_association',
    'admin_categories', 'admin_toggle_categorie',
    'admin_signalements', 'admin_traiter_signalement',
    'admin_livraisons', 'admin_stock', 'admin_parametres', 'admin_parametres_defaut',
]
