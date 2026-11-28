"""
Couche « services » : toute la logique métier de Rahma Connect.

Les vues web (templates) ET les vues de l'API REST appellent ces fonctions,
pour ne jamais dupliquer les règles (cahier des charges, §5 « Cohérence web
et mobile »). Une vue ne doit pas modifier un statut directement.
"""

from .accounts import ROLES_INSCRIPTION, assurer_profil, inscrire_utilisateur
from .associations import creer_besoin
from .donations import (
    changer_statut_don,
    confirmer_reception_demande,
    publier_don,
    soumettre_demande,
    traiter_demande,
)
from .errors import ActionRefusee, Introuvable, PermissionRefusee
from .reservations import (
    ETAPE_SUIVANTE,
    avancer_mission,
    creer_mission,
    repondre_reservation,
    reserver_don,
)
from .tracking import historique, notifier

__all__ = [
    "ROLES_INSCRIPTION", "assurer_profil", "inscrire_utilisateur",
    "creer_besoin",
    "changer_statut_don", "confirmer_reception_demande", "publier_don",
    "soumettre_demande", "traiter_demande",
    "ActionRefusee", "Introuvable", "PermissionRefusee",
    "ETAPE_SUIVANTE", "avancer_mission", "creer_mission", "repondre_reservation", "reserver_don",
    "historique", "notifier",
]
