"""Bénéficiaires accompagnés par une association (lecture seule).

Une association voit une personne, et ses coordonnées, seulement après avoir accepté une de ses
demandes. Elle ne voit jamais les demandes de cette personne suivies par une autre association.
"""

from django.db.models import Count, Max, Q

from ..models import DemandeAide, Utilisateur
from ._commun import _exiger_role, association_verifiee

R = Utilisateur.Role
S = DemandeAide.Statut

EN_COURS = (S.VALIDE, S.DON_TROUVE, S.EN_LIVRAISON)
SUIVIES = EN_COURS + (S.RECU,)


def _demandes_de(user):
    """Demandes traitées par cette association vérifiée (toutes pour l'administrateur)."""
    if user.is_admin:
        return DemandeAide.objects.all()
    if not association_verifiee(user):
        return DemandeAide.objects.none()
    return DemandeAide.objects.filter(association=user)


def beneficiaires_suivis(user, q=""):
    """
    Personnes dont l'association a accepté au moins une demande, par ordre alphabétique.

    Chacune reçoit `nb_demandes`, `nb_en_cours`, `nb_recues` et `derniere_demande`,
    calculés sur les seules demandes acceptées par cette association.
    """
    _exiger_role(user, R.ASSOCIATION)
    suivies = Q(demandes__in=_demandes_de(user).filter(statut__in=SUIVIES).order_by().values("pk"))
    qs = Utilisateur.objects.filter(suivies).annotate(
        nb_demandes=Count("demandes"),
        nb_en_cours=Count("demandes", filter=Q(demandes__statut__in=EN_COURS)),
        nb_recues=Count("demandes", filter=Q(demandes__statut=S.RECU)),
        derniere_demande=Max("demandes__date_creation"),
    ).select_related("profil_beneficiaire").order_by("nom", "pk")
    q = q.strip()
    if q:
        qs = qs.filter(Q(nom__icontains=q) | Q(ville__icontains=q) | Q(telephone__icontains=q))
    return qs


def demandes_du_beneficiaire(user, beneficiaire):
    """Historique : les demandes de cette personne traitées par l'association, refus compris."""
    _exiger_role(user, R.ASSOCIATION)
    return (
        _demandes_de(user).filter(beneficiaire=beneficiaire)
        .select_related("categorie", "beneficiaire", "association").order_by("-date_creation", "-pk")
    )
