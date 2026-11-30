"""Besoins et stock des associations (BF4, BF5)."""

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from ..models import Besoin, ProfilAssociation, Utilisateur
from ._commun import _exiger_role, _verrouiller
from .errors import ActionRefusee
from .tracking import notifier


def creer_besoin(association, *, categorie, description, quantite, priorite, localisation, demande=None):
    _exiger_role(association, Utilisateur.Role.ASSOCIATION)
    return Besoin.objects.create(
        association=association, categorie=categorie, description=description,
        quantite=quantite, priorite=priorite, localisation=localisation, demande=demande,
    )


@transaction.atomic
def verifier_association(profil_id, acteur, statut):
    """Un administrateur vérifie ou refuse le profil d'une association."""
    _exiger_role(acteur, Utilisateur.Role.ADMIN)
    if statut not in (ProfilAssociation.Verification.VERIFIEE, ProfilAssociation.Verification.REFUSEE):
        raise ActionRefusee("Statut de vérification invalide.")

    profil = _verrouiller(ProfilAssociation, profil_id)
    if profil.statut_verification == statut:
        return profil

    profil.statut_verification = statut
    profil.verifiee_par = acteur
    profil.date_verification = timezone.now()
    profil.save(update_fields=("statut_verification", "verifiee_par", "date_verification"))

    if statut == ProfilAssociation.Verification.VERIFIEE:
        notifier(
            profil.utilisateur,
            "Association vérifiée",
            "Votre association est vérifiée. Vous pouvez maintenant examiner les demandes d'aide.",
            reverse("asso_demandes"),
        )
    else:
        notifier(
            profil.utilisateur,
            "Vérification de l'association refusée",
            "La vérification de votre association a été refusée. Contactez l'administration pour plus d'informations.",
            reverse("profil"),
        )
    return profil
