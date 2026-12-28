"""Couche services : toute la logique métier de Rahma Connect."""

from .accounts import (
    ROLES_INSCRIPTION,
    assurer_profil,
    changer_mot_de_passe,
    definir_langue,
    demander_reinitialisation,
    email_disponible,
    inscrire_utilisateur,
    mettre_a_jour_profil,
    reinitialiser_mot_de_passe,
    utilisateur_du_lien,
)
from .admin import (
    basculer_categorie,
    basculer_statut_utilisateur,
    changer_role,
    comptes_avec_activite,
    creer_categorie,
    creer_signalement,
    traiter_signalement,
)
from .associations import (
    creer_stock,
    enregistrer_mouvement_stock,
    modifier_seuils_stock,
    synchroniser_stock_don,
    verifier_association,
)
from .besoins import (
    CHAMPS_BESOIN_MODIFIABLES,
    besoins_visibles,
    changer_statut_besoin,
    creer_besoin,
    dons_pour_besoin,
    modifier_besoin,
)
from .beneficiaires import beneficiaires_suivis, demandes_du_beneficiaire
from .carte import carte_dons, carte_missions
from .donations import (
    CHAMPS_DON_MODIFIABLES,
    changer_statut_don,
    dons_disponibles,
    dons_visibles,
    modifier_don,
    publier_don,
)
from ._commun import association_verifiee
from .demandes import (
    CHAMPS_DEMANDE_MODIFIABLES,
    annuler_demande,
    confirmer_reception_demande,
    demandes_en_attente,
    demandes_visibles,
    dons_compatibles,
    modifier_demande,
    soumettre_demande,
    traiter_demande,
)
from .errors import ActionRefusee, Introuvable, PermissionRefusee
from .parametres import (
    CHAMPS_PARAMETRES,
    VALEURS_PAR_DEFAUT,
    lire_parametres,
    modifier_parametres,
    reinitialiser_parametres,
)
from .photos import preparer_photo
from .previsions import prevoir_besoins
from .qrcodes import confirmer_par_code, qr_code_don_svg
from .reservations import (
    ETAPE_SUIVANTE,
    avancer_mission,
    avec_distance_livreur,
    creer_mission,
    missions_libres,
    missions_visibles,
    repondre_reservation,
    reserver_don,
)
from .statistiques import (
    categories_plus_demandees,
    dons_redistribues,
    graphique_impact,
    impact,
    indicateurs_impact,
    tableau_de_bord,
)
from .supervision import ETATS_LIVRAISON, livraisons_supervisees, stocks_supervises
from .tracking import historique, notifier

__all__ = [
    "ROLES_INSCRIPTION", "assurer_profil", "changer_mot_de_passe", "demander_reinitialisation",
    "definir_langue", "email_disponible", "inscrire_utilisateur", "mettre_a_jour_profil",
    "reinitialiser_mot_de_passe", "utilisateur_du_lien",
    "CHAMPS_BESOIN_MODIFIABLES", "besoins_visibles", "changer_statut_besoin", "creer_besoin",
    "dons_pour_besoin", "modifier_besoin", "creer_stock", "enregistrer_mouvement_stock",
    "modifier_seuils_stock", "synchroniser_stock_don", "verifier_association",
    "basculer_categorie", "basculer_statut_utilisateur", "changer_role",
    "comptes_avec_activite", "creer_categorie",
    "creer_signalement", "traiter_signalement",
    "CHAMPS_DON_MODIFIABLES", "changer_statut_don",
    "dons_disponibles", "dons_visibles", "modifier_don", "publier_don",
    "association_verifiee", "carte_dons", "carte_missions",
    "beneficiaires_suivis", "demandes_du_beneficiaire",
    "CHAMPS_DEMANDE_MODIFIABLES", "annuler_demande", "confirmer_reception_demande",
    "demandes_en_attente", "demandes_visibles", "dons_compatibles", "modifier_demande",
    "soumettre_demande", "traiter_demande",
    "ActionRefusee", "Introuvable", "PermissionRefusee", "preparer_photo", "qr_code_don_svg", "confirmer_par_code",
    "ETAPE_SUIVANTE", "avancer_mission", "avec_distance_livreur", "creer_mission", "missions_libres",
    "missions_visibles", "repondre_reservation", "reserver_don",
    "categories_plus_demandees", "dons_redistribues", "graphique_impact", "impact",
    "indicateurs_impact", "tableau_de_bord",
    "CHAMPS_PARAMETRES", "VALEURS_PAR_DEFAUT", "lire_parametres", "modifier_parametres", "reinitialiser_parametres",
    "ETATS_LIVRAISON", "livraisons_supervisees", "stocks_supervises",
    "historique", "notifier", "prevoir_besoins",
]
